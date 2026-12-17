# ZEROAXIS AI Builder setup

The first AI Builder release adds an authenticated workspace at `/ai` with prompt-based single-page HTML generation, an isolated preview, project history, editable HTML source, saved code changes, AI-assisted revisions, and HTML download.

## Required backend environment variables

Set these in the **sixseven-backend** service's Render Environment page. Never commit API keys to GitHub or place them in frontend variables.

- `AI_API_KEY` — secret API key for an OpenAI-compatible chat-completions provider.
- `AI_MODEL` — model name supported by that provider (defaults to `gpt-4o-mini`).
- `AI_API_BASE_URL` — optional API base URL (defaults to `https://api.openai.com/v1`).

The backend sends requests server-side. The browser never receives the provider key. Do not set these variables until the provider account, usage limits, and billing are reviewed by a parent/guardian. The feature will return a clear 503 message until `AI_API_KEY` is configured.

## Usage and safety limits

- Five successful generations per user per UTC day.
- Prompt length: 20–5,000 characters.
- Generated output is limited to 400,000 characters.
- Generated pages are stored under the signed-in user's account.
- Up to five AI revisions per user per UTC day; revision input is capped at 60,000 HTML characters and 2,000 instruction characters.
- HTML source edits and AI revisions can only update projects owned by the signed-in user.
- Project read endpoints enforce ownership.
- The preview runs in a sandboxed iframe; the generation prompt requests self-contained HTML/CSS without external scripts or network assets.

## Current MVP scope

This release generates a single HTML page. It does not yet generate multi-file React applications, run generated server code, provide a full visual editor, manage usage credits or payments, or deploy generated projects. Those capabilities require separate implementation and security review.
