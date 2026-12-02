// Sage API client — uses the Airweave SDK for collections, direct HTTP for search

import { AirweaveSDKClient } from '@airweave/sdk';
import type {
    AirweaveConfig,
    SearchV2Response,
    SearchTier,
    InstantSearchRequestBody,
} from './types.js';
import { VERSION } from '../config/constants.js';

export class AirweaveClient {
    private client: AirweaveSDKClient;

    constructor(private config: AirweaveConfig) {
        const headers: Record<string, string> = {
            'Authorization': `Bearer ${config.apiKey}`,
            'X-Client-Name': 'sage-mcp',
            'X-Client-Version': VERSION,
        };
        this.client = new AirweaveSDKClient({
            apiKey: config.apiKey,
            baseUrl: config.baseUrl,
            headers,
        });
    }

    async listCollections(limit = 25): Promise<{ readable_id: string; name?: string }[]> {
        try {
            const response = await this.client.collections.list({ limit });
            return (response as any[]).map((c: any) => ({
                readable_id: c.readable_id ?? c.readableId ?? c.id,
                name: c.name,
            }));
        } catch (error: unknown) {
            const err = error as { statusCode?: number; message?: string };
            throw new Error(`Failed to list collections: ${err.message || 'Unknown error'}`);
        }
    }

    // ── V2 search (direct HTTP). Instant only: no AI calls during search ────

    async searchInstant(body: InstantSearchRequestBody): Promise<SearchV2Response> {
        return this.searchV2('instant', body as unknown as Record<string, unknown>);
    }

    /**
     * Call a V2 search endpoint directly via fetch.
     *
     * The @airweave/sdk doesn't expose the new tiered endpoints yet, so we
     * make raw HTTP calls.  Once the SDK is regenerated (same CI job) callers
     * can switch to SDK methods with no behavioural change.
     */
    private async searchV2(
        tier: SearchTier,
        body: Record<string, unknown>,
    ): Promise<SearchV2Response> {
        const url = `${this.config.baseUrl}/collections/${this.config.collection}/search/${tier}`;
        // stderr, not stdout: in stdio mode stdout carries the MCP protocol itself.
        console.error(`[search/${tier}] collection=${this.config.collection} baseUrl=${this.config.baseUrl}`);

        const headers: Record<string, string> = {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${this.config.apiKey}`,
            'X-Client-Name': 'sage-mcp',
            'X-Client-Version': VERSION,
        };

        const response = await fetch(url, {
            method: 'POST',
            headers,
            body: JSON.stringify(body),
        });

        if (!response.ok) {
            const text = await response.text();
            throw new Error(
                `Sage API error (${response.status}): ${response.statusText}\nBody: ${text}`,
            );
        }

        return (await response.json()) as SearchV2Response;
    }
}
