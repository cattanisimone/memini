# Project references

The optional project reader lets the Dreamer and MCP clients cite an exact Git revision. Use a separate GitHub App with read-only Contents and Metadata permissions. Select individual projects. Never include your data repositories or select every future repository.

Set `BRAIN_PROJECT_OWNER` to the allowed owner in both processes. Set `BRAIN_STORE_IDS` to a comma-separated list of the numeric GitHub IDs of private stores so exclusions survive renames. Add any additional archives to `BRAIN_PROJECT_EXCLUDE_REPOS`. The [MCP settings](../mcp/README.md#external-git-projects) describe the separate App credentials. The Python worker expects `BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE` with a private file path.

Leave the reader disabled unless every authorized reader may see these projects.
