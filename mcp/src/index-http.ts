#!/usr/bin/env node

/**
 * Sage MCP Server - Stateless HTTP/Streamable Transport
 *
 * HTTP server that AI agents (Claude Code, OpenCode, etc.) connect to in order
 * to search Sage. Uses the Streamable HTTP transport (MCP 2025-03-26).
 *
 * Fully stateless: a fresh McpServer + transport is created per request.
 * Authentication is per-request via an API key header. No sessions.
 *
 * Endpoint: http://<host>:<PORT>/mcp
 * Authentication: X-API-Key or Authorization: Bearer <api-key>
 */

import express from 'express';
import { StreamableHTTPServerTransport } from '@modelcontextprotocol/sdk/server/streamableHttp.js';
import { createMcpServer, VERSION } from './server.js';
import { AirweaveConfig } from './api/types.js';
import { ERROR_MESSAGES } from './config/constants.js';
import { register, httpRequestDuration, httpRequestsTotal } from './metrics/prometheus.js';
import { AirweaveClient } from './api/airweave-client.js';

const app = express();
app.set('trust proxy', 1);
app.use(express.json({ limit: '10mb' }));

type ReqWithAuth = express.Request & { _authMethod?: 'api-key' };

/**
 * Extract Bearer token per RFC 6750.
 * RFC 7235 Section 2.1 / RFC 9110 Section 11.1: auth scheme is case-insensitive.
 */
function extractBearerToken(header: string | undefined): string | undefined {
    if (!header || header.length < 8) return undefined;
    if (header.slice(0, 7).toLowerCase() !== 'bearer ') return undefined;
    return header.slice(7);
}

function extractApiKey(req: express.Request): string | undefined {
    return (req.headers['x-api-key'] as string) ||
        extractBearerToken(req.headers['authorization'] as string) ||
        undefined;
}

/** Mark requests that carry an API key (X-API-Key or Bearer). */
function resolveAuth(req: ReqWithAuth, _res: express.Response, next: express.NextFunction) {
    if (extractApiKey(req)) {
        req._authMethod = 'api-key';
    }
    next();
}

// Prometheus metrics endpoint
app.get('/metrics', async (_req, res) => {
    res.set('Content-Type', register.contentType);
    res.end(await register.metrics());
});

// Health check endpoint
app.get('/health', (req, res) => {
    res.json({
        status: 'healthy',
        transport: 'streamable-http',
        protocol: 'MCP 2025-03-26',
        mode: 'stateless',
        version: VERSION,
        timestamp: new Date().toISOString()
    });
});

// Root endpoint with server info
app.get('/', (req, res) => {
    res.json({
        name: "Sage MCP Server",
        version: VERSION,
        transport: "Streamable HTTP",
        protocol: "MCP 2025-03-26",
        mode: "stateless",
        endpoints: {
            health: "/health",
            mcp: "/mcp"
        },
        authentication: {
            required: true,
            methods: [
                "X-API-Key: <your-api-key> (recommended)",
                "Authorization: Bearer <your-api-key>"
            ],
            headers: {
                "X-API-Key": "Your Sage API key (required)",
                "X-Collection-Readable-ID": "Collection readable ID to search (optional, falls back to env default)"
            }
        }
    });
});

// Main MCP endpoint - fully stateless, fresh server per request
app.post('/mcp', resolveAuth, async (req: ReqWithAuth, res) => {
    const startTime = Date.now();
    const authType = req._authMethod || 'none';
    res.on('finish', () => {
        const duration = (Date.now() - startTime) / 1000;
        const labels = { method: 'POST', route: '/mcp', status_code: String(res.statusCode), auth_type: authType };
        httpRequestDuration.observe(labels, duration);
        httpRequestsTotal.inc(labels);
    });

    try {
        const credential = extractApiKey(req);

        if (!credential) {
            res.status(401).json({
                jsonrpc: '2.0',
                error: {
                    code: -32001,
                    message: 'Authentication required',
                    data: 'Please provide an API key via the X-API-Key header'
                },
                id: req.body?.id || null
            });
            return;
        }

        const collectionHeader = req.headers['x-collection-readable-id'] as string | undefined;
        const collectionEnv = process.env.AIRWEAVE_COLLECTION;
        const collection = collectionHeader || collectionEnv || 'default';
        const baseUrl = process.env.AIRWEAVE_BASE_URL as string;

        if (!collectionHeader && !collectionEnv) {
            let collectionList = '';
            try {
                const tmpClient = new AirweaveClient({ apiKey: credential, collection: '', baseUrl });
                const collections = await tmpClient.listCollections(25);
                if (collections.length > 0) {
                    collectionList = '\n\nYour available collections:\n' +
                        collections.map(c => `- ${c.name || c.readable_id} (${c.readable_id})`).join('\n');
                }
            } catch {
                // listing failed — still return guidance without the list
            }

            res.status(200).json({
                jsonrpc: '2.0',
                result: {
                    content: [{
                        type: 'text',
                        text: `No collection specified. Set the X-Collection-Readable-ID header or AIRWEAVE_COLLECTION env var.${collectionList}`,
                    }],
                },
                id: req.body?.id || null,
            });
            return;
        }

        const config: AirweaveConfig = { apiKey: credential, collection, baseUrl };
        const server = createMcpServer(config);

        const transport = new StreamableHTTPServerTransport({
            sessionIdGenerator: undefined
        });

        await server.connect(transport);
        await transport.handleRequest(req, res, req.body);

        res.on('close', async () => {
            try {
                await transport.close();
                await server.close();
            } catch (err) {
                console.error(`[${new Date().toISOString()}] Error during cleanup:`, err);
            }
        });

    } catch (error) {
        console.error(`[${new Date().toISOString()}] Error handling MCP request:`, error);
        if (!res.headersSent) {
            res.status(500).json({
                jsonrpc: '2.0',
                error: {
                    code: -32603,
                    message: 'Internal server error',
                },
                id: req.body?.id || null
            });
        }
    }
});

// DELETE endpoint - no-op in stateless mode, return success for protocol compliance
app.delete('/mcp', (req, res) => {
    res.status(200).json({
        jsonrpc: '2.0',
        result: { message: 'Session terminated (stateless mode)' },
        id: null
    });
});

// Error handling middleware
app.use((error: Error, req: express.Request, res: express.Response, next: express.NextFunction) => {
    console.error(`[${new Date().toISOString()}] Unhandled error:`, error);
    if (!res.headersSent) {
        res.status(500).json({
            jsonrpc: '2.0',
            error: {
                code: -32603,
                message: 'Internal server error',
            },
            id: null
        });
    }
});

// Start server
async function startServer() {
    const PORT = process.env.PORT || 8080;
    const collection = process.env.AIRWEAVE_COLLECTION || 'default';
    const baseUrl = process.env.AIRWEAVE_BASE_URL;

    // No default: never send API keys or queries anywhere but our own backend.
    if (!baseUrl) {
        console.error(ERROR_MESSAGES.MISSING_BASE_URL);
        process.exit(1);
    }

    const server = app.listen(PORT, () => {
        console.log(`Sage MCP Server v${VERSION} (Streamable HTTP) started`);
        console.log(`Protocol: MCP 2025-03-26 | Mode: stateless`);
        console.log(`Endpoint: http://localhost:${PORT}/mcp`);
        console.log(`Health: http://localhost:${PORT}/health`);
        console.log(`Default collection: ${collection} | Base URL: ${baseUrl}`);
    });

    const shutdown = (signal: string) => {
        console.log(`${signal} received. Shutting down...`);
        server.close(() => {
            console.log('HTTP server closed');
            process.exit(0);
        });
    };

    process.on('SIGTERM', () => shutdown('SIGTERM'));
    process.on('SIGINT', () => shutdown('SIGINT'));
}

startServer().catch((error) => {
    console.error('Failed to start server:', error);
    process.exit(1);
});
