// Type definitions for the Sage MCP server
//
// Response and filter types are re-exported from the SDK.
// Only MCP-specific types (AirweaveConfig, SearchTier, SearchSuggestion) are defined here.

import { AirweaveSDK } from '@airweave/sdk';

// ── MCP-specific types ──────────────────────────────────────────────────────

export interface AirweaveConfig {
    apiKey: string;
    collection: string;
    baseUrl: string;
}

// Sage only exposes the instant tier: it makes no AI (LLM) calls
// during search. The upstream classic/agentic tiers are not available.
export type SearchTier = "instant";

/** A "did you mean" suggestion for part of a query that matched nothing. */
export interface SearchSuggestion {
    kind: "identifier" | "spelling";
    not_found: string;
    suggestion: string;
    name?: string | null;
    entity_type?: string | null;
    web_url?: string | null;
}

// ── Re-exports from SDK ─────────────────────────────────────────────────────

export type FilterCondition = AirweaveSDK.FilterCondition;
export type FilterGroup = AirweaveSDK.FilterGroup;
export type SearchResult = AirweaveSDK.SearchResult;
// Sage adds "did you mean" suggestions, which the upstream SDK doesn't know about.
export type SearchV2Response = AirweaveSDK.SearchV2Response & {
    suggestions?: SearchSuggestion[];
};
export type SearchBreadcrumb = AirweaveSDK.SearchBreadcrumb;
export type SearchSystemMetadata = AirweaveSDK.SearchSystemMetadata;
export type SearchAccessControl = AirweaveSDK.SearchAccessControl;

// Request body types — re-exported from SDK
export type InstantSearchRequestBody = AirweaveSDK.InstantSearchRequest;
