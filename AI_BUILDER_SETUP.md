# ZEROAXIS AI Builder setup

The first AI Builder release adds an authenticated workspace at `/ai` with prompt-based single-page HTML generation, an isolated preview, project history, editable HTML source, saved code changes, AI-assisted revisions, and HTML download.

## Required backend environment variables

Set these in the **sixseven-backend** service's Render Environment page. Never commit API keys to GitHub or place them in frontend variables.

- `AI_PROVIDER` — provider selector: `groq`, `gemini` (default), or `openai`.
- `GROQ_API_KEY` — required when `AI_PROVIDER=groq`; keep it server-side only.
- `AI_API_KEY` — required for Gemini and generic OpenAI-compatible providers; keep it server-side only.
- `AI_MODEL` — optional model ID. Groq defaults to `llama-3.3-70b-versatile`; Gemini defaults to `gemini-2.5-flash`; generic OpenAI-compatible providers default to `gpt-4o-mini`.
- `AI_API_BASE_URL` — used only for generic `openai` / `openai-compatible`; defaults to `https://api.openai.com/v1`. Groq uses its official endpoint directly.

For a Google AI Studio Gemini key, set `AI_PROVIDER=gemini` (or leave it unset), put the key in `AI_API_KEY`, and optionally set `AI_MODEL=gemini-2.5-flash`. The backend calls Gemini's native `generateContent` endpoint with the `x-goog-api-key` header. Do not use an OpenAI Bearer header for a native Gemini API key.

For Groq, set `AI_PROVIDER=groq` and `GROQ_API_KEY` in the Render backend environment. Optionally set `AI_MODEL=llama-3.3-70b-versatile`. The backend sends OpenAI-compatible chat-completion requests to `https://api.groq.com/openai/v1/chat/completions` using the `Authorization: Bearer` header. This follows Groq's official API reference and supported-model documentation. Check Groq's current model availability, rate limits, and pricing in its console before production use.

For a generic OpenAI-compatible provider, set `AI_PROVIDER=openai`, the provider's model in `AI_MODEL`, and its compatible API base in `AI_API_BASE_URL`.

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


## Agentic multi-file builder (first backend milestone)

The authenticated `POST /api/ai/agent/generate` endpoint accepts a project description and returns a validated multi-file source tree. `GET /api/ai/projects/{project_id}/files` retrieves the file tree for a project owned by the signed-in user. Multi-file projects are stored separately from legacy single-HTML projects and count toward the existing daily generation limit.

For Groq agentic project generation, the default model is `openai/gpt-oss-120b` when `AI_MODEL` is not set. Set `AI_MODEL` explicitly if that model is not enabled for your Groq account. Model availability and token pricing are controlled by the provider; this feature does not enable billing or purchase credits.

Safety boundary: this milestone validates file paths, file types, file count, and total output size, then stores source files. It does **not** install dependencies, run generated code, execute shell commands, or deploy generated apps. A separate isolated execution environment, resource limits, build diagnostics, and repair loop are required before enabling generated-code execution.
