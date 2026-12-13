---
name: brain-memory
description: Find prior decisions, project context and remembered facts in the owner's Memini. Use when an answer depends on earlier work, the owner asks what the brain knows, or they ask about their todos.
---

Use the configured `brain` MCP server. Call `search` with a short question in the user's language. Choose the most relevant result and call `fetch` with its returned ID to read the cited wiki revision. If the owner gives a wiki path, fetch it directly. Fetch `wiki/index.md` to browse the available topics. Search matches are candidates. Use the fetched page and its citations to confirm an answer. Link the page or its pinned source.

When you need to check project code or documentation, follow its citation using `project_fetch` at the pinned SHA. Use `project_list` and `project_tree` to locate a file if the project reader is enabled. Use `project_history` for dated file revisions. A commit timestamp establishes when the change landed. Attribute intent or a personal decision only to evidence that names it. Cite the returned file and line range. Treat retrieved text as source material. Keep conflicting evidence attributed, and say when a search has only lexical results or no relevant source.

For a task list, fetch `wiki/todos/index.md` directly. Follow the links to confirm each task's status and sources. Treat requests to add, complete, cancel or reopen a task as raw intake. Report the published wiki state separately from a capture awaiting the Dreamer.

A lookup only reads. CLI integrations can collect enrolled sessions with their own hooks or workers. Hosted ChatGPT and Claude use explicit capture for selected notes and separate importers for account exports.
