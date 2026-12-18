# ZEROAXIS quality assurance

## Automated checks

Every pull request targeting `main` and every push to `main` runs two independent gates:

1. **Backend project validation tests** cover accepted nested React + FastAPI layouts, unsafe paths, secret-file rejection, unsupported file types, missing entry points, malformed model output, and project size limits.
2. **Frontend production build** installs the locked Yarn dependencies and runs the production build.

These tests use deterministic local fixtures. They do not call an AI provider, consume AI credits, create Daytona sandboxes, or change production data.

## Manual end-to-end smoke test

Run this only when an existing multi-file project and an authorized Daytona preview are available:

1. Generate a small React/Vite project with a clear landing page and one navigation interaction.
2. Confirm the generation job reaches a terminal success state and the saved project contains the expected files.
3. Reopen the project and confirm the saved files are unchanged.
4. Ask the agent to make one small change; verify unrelated files remain intact.
5. Start a live preview and check the reported build status and preview URL.
6. Run **Check runtime & logs**, then **Run browser test**.
7. Review HTTP status, page errors, console errors, failed requests, and the screenshot.
8. Confirm a deliberately broken local fixture is reported as a failure before relying on any repair proposal.

## Cost and safety boundaries

- Do not run live Daytona tests in CI. They may consume sandbox usage and install browser dependencies.
- Do not run generated application code in the backend process.
- Preview code runs in a separate sandbox. Its outbound network policy still needs review before broad public rollout.
- A browser smoke test checks page loading and basic page signals; it does not prove that every button, form, route, accessibility requirement, or backend workflow works.
- Passing CI is not proof that the live provider key, MongoDB account, Daytona account, or production generation path works. Those require separate authorized runtime checks.
