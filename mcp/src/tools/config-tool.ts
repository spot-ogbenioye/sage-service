// Configuration tool implementation

export function createConfigTool(toolName: string, collection: string, baseUrl: string, apiKey: string) {
    return {
        name: "get-config",
        description: "Show this MCP server's configuration: which Sage collection and backend it uses",
        schema: {}, // Empty schema for no parameters
        handler: async () => {
            return {
                content: [
                    {
                        type: "text" as const,
                        text: [
                            "**Sage MCP Server Configuration:**",
                            "",
                            `- **Collection ID:** ${collection}`,
                            `- **Base URL:** ${baseUrl}`,
                            `- **API Key:** ${apiKey ? "✓ Configured" : "✗ Missing"}`,
                            "",
                            "**Available Commands:**",
                            `- \`${toolName}\`: Search the configured Sage collection`,
                            "- `get-config`: Show this configuration information",
                        ].join("\n"),
                    },
                ],
            };
        }
    };
}
