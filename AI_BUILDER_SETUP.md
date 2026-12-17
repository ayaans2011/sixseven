# ZEROAXIS AI Builder setup

The first AI Builder release adds an authenticated workspace at `/ai` with prompt-based single-page HTML generation, an isolated preview, project history, editable HTML source, saved code changes, AI-assisted revisions, and HTML download.

## Required backend environment variables

Set these in the **sixseven-backend** service's Render Environment page. Never commit API keys to GitHub or place them in frontend variables.

- `AI_API_KEY` — secret API key for the selected provider. Keep it server-side only.
- `AI_PROVIDER` — optional provider selector: `gemini` (default) or `openai`.
- `AI_MODEL` — optional model name. Defaults to `gemini-2.5-flash` for Gemini or `gpt-4o-mini` for OpenAI-compatible providers.
- `AI_API_BASE_URL` — used only when `AI_PROVIDER=openai`; defaults to `https://api.openai.com/v1`.

For a Google AI Studio Gemini key, set `AI_PROVIDER=gemini` (or leave it unset), put the key in `AI_API_KEY`, and optionally set `AI_MODEL=gemini-2.5-flash`. The backend calls Gemini's native `generateContent` endpoint with the `x-goog-api-key` header. Do not use an OpenAI Bearer header for a native Gemini API key.

For an OpenAI-compatible provider, set `AI_PROVIDER=openai`, the provider's model in `AI_MODEL`, and its compatible API base in `AI_API_BASE_URL`.

The backend sends requests server-side. The browser never receives the provider key. Do not commit API keys or paste them into chat, source files, or logs. Review provider usage limits and billing with a parent/guardian before enabling paid usage. The feature returns a clear 503 message until `AI_API_KEY` is configured.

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
