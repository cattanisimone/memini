# Repository instructions

## Keep Architecture in sync

Before editing, list the affected workflow, callers, tools, jobs, stores, deployment hosts and read/write boundaries. Include changes inside an existing service. A new review action, ranking path, model fallback, scheduled benchmark, quota collector or external adapter can change the diagram even when no new process starts.

**Architecture has three views.** Memory follows evidence and retrieval. Ideas follows proposal generation and review. Deployment groups services and stores by host. Render one connected diagram at a time. Add a capability to the existing diagrams when it is operational. Keep planned, paused and experimental integrations out until they are running. Never add a separate diagram, filter, tab or preview for a feature.

Ship the following together in the same change.

1. Edit `src/secondbrain/ui/index.html`. Maintain the shared catalog in `ARCH_NODES` and direct connections in `ARCH_LINKS`. In `ARCH_LAYOUTS`, place each component once per relevant view. Group internal steps under their service in Deployment. Keep secondary operations reachable through the inspector.
2. Keep storage outside the logical layers of **Memory** and **Ideas**. Reuse coordinates and reading direction for shared components. Label directed connections, especially writes and their conditions. In **Deployment**, show reference hosts, shared processes, independent services and external data transfers. Show status only for observed signals. Never infer successful retrieval from reachability.
3. Keep labels short and readable. Put secondary connections, run details and operational links in the component inspector. Preserve keyboard focus, both reading directions and the phone list from the same model.
4. Update `tests/control_ui_browser.py`. In `check_architecture_map`, verify the three view controls, shared positions, type highlighting without hiding nodes, one connected graph on screen, unique nodes, labels, meaningful edges, host placement and inspector links. Exercise both directions. Keep `ARCH_GEOMETRY` checks for clipped text, edges through labels or cards and desktop overflow. Use synthetic responses. Recheck light and dark themes and narrow screens.
5. Update the affected overview, setup, permissions and operational docs. For MCP changes, compare actual discovery and behavior against the documented tools and permissions. Include fallback modes and any new quota impact.

## Credit design influences

When an external project, provider or person informs a design, credit them in the README's **Design influences** section and in the relevant evaluation or release notes. Link the original source, preferably at the revision studied. Name the specific idea and explain how this project adapted it. Distinguish inspiration from a runtime dependency or reused code. A similar feature alone does not establish influence.

## Before reporting completion

Run `python tests/control_ui_browser.py` with the test dependencies and Chromium installed. Record the affected flow, changed edges, host mapping and test results in the pull request. If the behavior and topology are unchanged, give a short reason instead of editing the diagram for appearance alone.

## Publishing Memini

Use fictional examples for tests, screenshots and public documentation. Mark illustrative collectors and reference schedules as examples. Keep private repository names, credentials, operator notes, local paths, model binaries and deployment automation out of this checkout. Review the rendered diagrams, stage the intended files and run `python3 scripts/check_public.py --history` from a full clone. See [development checks](docs/development.md).

## Maintainer review across deployments

For every change, maintainers who also manage another deployment should check both directions. When work starts here, adapt applicable changes in the other checkout during the same task. When it starts downstream, bring back the reusable part with fictional fixtures. Keep deployment-specific work separate. Check compatibility, test each affected checkout and verify each authorized release independently. Record the revisions, test results and any exclusions in the operator's private handoff.

Contributors only need access to this repository. Never put private deployment details in public issues, commit messages, pull requests or logs.
