// Search tool implementation — V2 instant search.
//
// Sage makes no AI (LLM) calls during search: the calling agent does
// the reasoning. Only the instant tier is used; classic/agentic are not available.

import { z } from "zod";
import { AirweaveClient } from "../api/airweave-client.js";
import { FilterGroup } from "../api/types.js";
import { formatSearchResponse, formatErrorResponse } from "../utils/error-handling.js";
import { searchDuration, searchTotal } from "../metrics/prometheus.js";

// ── Filter sub-schemas ──────────────────────────────────────────────────────

const filterConditionSchema = z.object({
    field: z.string().describe(
        "Field to filter on. Options: entity_id, name, created_at, updated_at, " +
        "breadcrumbs.entity_id, breadcrumbs.name, breadcrumbs.entity_type, " +
        "airweave_system_metadata.source_name, airweave_system_metadata.entity_type, " +
        "airweave_system_metadata.original_entity_id, airweave_system_metadata.chunk_index, " +
        "airweave_system_metadata.sync_id, airweave_system_metadata.sync_job_id"
    ),
    operator: z.enum([
        "equals", "not_equals", "contains",
        "greater_than", "less_than", "greater_than_or_equal", "less_than_or_equal",
        "in", "not_in"
    ]).describe("Comparison operator"),
    value: z.union([
        z.string(), z.number(), z.boolean(),
        z.array(z.string()), z.array(z.number())
    ]).describe("Value to compare against. Use a list for 'in'/'not_in'"),
});

const filterGroupSchema = z.object({
    conditions: z.array(filterConditionSchema).min(1)
        .describe("Conditions within this group (combined with AND)"),
});

// ── Main tool ───────────────────────────────────────────────────────────────

export function createSearchTool(
    toolName: string,
    collection: string,
    airweaveClient: AirweaveClient
) {
    const searchSchema = {
        query: z.string().min(1).max(1000)
            .describe("What to look for: a question, topic, file name, function name or ticket ID"),
        retrieval_strategy: z.enum(["hybrid", "semantic", "keyword"]).optional()
            .describe("'hybrid' (default, semantic + keyword), 'semantic' (meaning only), 'keyword' (exact words, best for IDs like SPOT-481)"),
        limit: z.number().min(1).max(100).optional().default(10)
            .describe("Maximum number of results to return (default 10, max 100)"),
        offset: z.number().min(0).optional().default(0)
            .describe("Number of results to skip, for pagination"),
        filter: z.array(filterGroupSchema).optional()
            .describe("Optional filter groups (combined with OR). Each group's conditions are combined with AND"),
    };

    const fullSchema = z.object(searchSchema);

    const description = [
        `Search the company's engineering context (collection '${collection}'): ` +
            "GitHub code, pull requests and review comments, and Jira tickets. " +
            "Use it to find where something is implemented, why a change was made, " +
            "or what a ticket is about. Fast (sub-second); run several searches with " +
            "different wording to dig deeper.\n",
        "**Tips:**",
        "- Use `retrieval_strategy: keyword` for exact terms like ticket IDs (SPOT-481), function or file names",
        "- Use the default `hybrid` for questions in plain language",
        "- Each result has an `id` that identifies the item, plus its source, type, dates and link",
        "- If an ID or word in the query matches nothing, the response starts with " +
            "**Did you mean** suggestions; search again with the suggestion",
        "- Narrow by source with a filter, for example:",
        '```json',
        '{"filter": [{"conditions": [',
        '  {"field": "airweave_system_metadata.source_name", "operator": "equals", "value": "github"}',
        ']}]}',
        '```',
    ].join("\n");

    return {
        name: toolName,
        description,
        schema: searchSchema,
        handler: async (params: Record<string, unknown>) => {
            const end = searchDuration.startTimer();
            try {
                const validated = fullSchema.parse(params);
                const filter = validated.filter as FilterGroup[] | undefined;

                const response = await airweaveClient.searchInstant({
                    query: validated.query,
                    retrieval_strategy: validated.retrieval_strategy,
                    filter,
                    limit: validated.limit,
                    offset: validated.offset,
                });

                end({ status: 'success' });
                searchTotal.inc({ status: 'success' });
                return formatSearchResponse(response, collection);
            } catch (error) {
                end({ status: 'error' });
                searchTotal.inc({ status: 'error' });

                if (error instanceof z.ZodError) {
                    const errorMessages = error.errors.map(e => `${e.path.join('.')}: ${e.message}`);
                    return {
                        content: [
                            {
                                type: "text" as const,
                                text: `**Parameter Validation Errors:**\n${errorMessages.join("\n")}`,
                            },
                        ],
                    };
                }

                console.error("Error in search tool:", error);
                return formatErrorResponse(
                    error as Error,
                    params,
                    collection,
                    airweaveClient['config'].baseUrl
                );
            }
        }
    };
}
