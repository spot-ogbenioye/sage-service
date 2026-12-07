// Response formatting and error handling utilities

import { SearchV2Response, SearchResult, SearchSuggestion } from "../api/types.js";

function formatDate(value: unknown): string | undefined {
    if (!value) return undefined;
    const date = new Date(String(value));
    return Number.isNaN(date.getTime()) ? undefined : date.toISOString().slice(0, 10);
}

/** One result as plain text an agent can read and act on. */
function formatResult(result: SearchResult, index: number): string {
    const meta = result.airweave_system_metadata;
    // original_entity_id is the item itself; entity_id may point at one chunk of it.
    const id = meta?.original_entity_id || result.entity_id;
    const lines = [`### ${index + 1}. ${result.name}`];

    lines.push(`- id: ${id}`);
    if (meta?.entity_type) lines.push(`- type: ${meta.entity_type}`);
    if (meta?.source_name) lines.push(`- source: ${meta.source_name}`);
    if (result.breadcrumbs?.length > 0) {
        lines.push(`- location: ${result.breadcrumbs.map(b => b.name).join(" > ")}`);
    }
    const created = formatDate(result.created_at);
    const updated = formatDate(result.updated_at);
    if (created) lines.push(`- created: ${created}`);
    if (updated) lines.push(`- updated: ${updated}`);
    if (result.web_url) lines.push(`- link: ${result.web_url}`);
    lines.push(`- score: ${result.relevance_score.toFixed(3)}`);

    if (result.textual_representation) {
        lines.push("", result.textual_representation);
    }
    return lines.join("\n");
}

/** One "did you mean" line: what wasn't found, and what to search instead. */
function formatSuggestion(suggestion: SearchSuggestion): string {
    if (suggestion.kind === "spelling") {
        return `- No match for "${suggestion.not_found}". Did you mean: ${suggestion.suggestion}`;
    }
    const details = [suggestion.name, suggestion.entity_type].filter(Boolean).join(", ");
    return `- ${suggestion.not_found} was not found. Did you mean: ${suggestion.suggestion}` +
        (details ? ` (${details})` : "");
}

export function formatSearchResponse(searchResponse: SearchV2Response, collection: string) {
    const results = searchResponse.results ?? [];
    const suggestions = searchResponse.suggestions ?? [];
    const formattedResults = results.map(formatResult).join("\n\n---\n\n");

    const lines = [`Collection: ${collection} | Results: ${results.length}`, ""];
    if (suggestions.length > 0) {
        // Shown first: the agent should know an ID or word found nothing before reading on.
        lines.push("**Did you mean:**", ...suggestions.map(formatSuggestion), "");
    }
    lines.push(formattedResults || "No results found.");
    const summaryText = lines.join("\n");

    return {
        content: [
            {
                type: "text" as const,
                text: summaryText,
            },
        ],
    };
}

export function formatErrorResponse(
    error: Error,
    searchRequest: any,
    collection: string,
    baseUrl: string,
) {
    return {
        content: [
            {
                type: "text" as const,
                text: `**Error:** Failed to search collection.\n\n**Details:** ${error.message}\n\n**Debugging Info:**\n- Collection: ${collection}\n- Base URL: ${baseUrl}\n- Parameters: ${JSON.stringify(searchRequest, null, 2)}`,
            },
        ],
    };
}
