# AI provider setup

ZEROAXIS uses the provider selected by `AI_PROVIDER` as its primary generation and planning provider. Velona is supported as an OpenAI-compatible secondary fallback.

## Velona fallback

Set these environment variables on the backend service:

- `VELONA_API_KEY`: secret API key created in the Velona dashboard.
- `VELONA_BASE_URL`: `https://velona.in/v1` (OpenAI-compatible API base URL).
- `VELONA_MODEL`: model ID enabled for the key, for example `deepseek/deepseek-v4-flash`.
- `AI_ALLOW_VELONA_FALLBACK`: `true` to enable fallback (default is enabled when the key exists).

The configured `AI_PROVIDER` remains primary. ZEROAXIS uses Velona when the primary provider returns an HTTP error or when a generation response is truncated. Planning also uses Velona for provider-error and invalid-plan recovery.

Velona usage is billed to the Velona account/key. Set a spending limit on the key and monitor its balance. Never put the key in frontend code or commit it to Git.

## Remove the old provider

The Sarvam SDK integration has been removed from the backend code and Python dependencies. After this change is approved and deployed, remove `SARVAM_API_KEY`, `SARVAM_MODEL`, and `AI_ALLOW_SARVAM_FALLBACK` from the backend service's environment settings.
