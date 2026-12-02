import { Registry, collectDefaultMetrics, Histogram, Counter } from 'prom-client';

export const register = new Registry();

collectDefaultMetrics({ register });

// ── HTTP ────────────────────────────────────────────────────────────────

export const httpRequestDuration = new Histogram({
    name: 'mcp_http_request_duration_seconds',
    help: 'Duration of HTTP requests in seconds',
    labelNames: ['method', 'route', 'status_code', 'auth_type'] as const,
    buckets: [0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
    registers: [register],
});

export const httpRequestsTotal = new Counter({
    name: 'mcp_http_requests_total',
    help: 'Total number of HTTP requests',
    labelNames: ['method', 'route', 'status_code', 'auth_type'] as const,
    registers: [register],
});

// ── Search ──────────────────────────────────────────────────────────────

export const searchDuration = new Histogram({
    name: 'mcp_search_duration_seconds',
    help: 'End-to-end time for a search request through the Sage API',
    labelNames: ['status'] as const,
    buckets: [0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
    registers: [register],
});

export const searchTotal = new Counter({
    name: 'mcp_search_requests_total',
    help: 'Total search requests through the MCP server',
    labelNames: ['status'] as const,
    registers: [register],
});
