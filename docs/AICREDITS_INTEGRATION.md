# AICredits integration setup for ZEROAXIS

This integration uses the AICredits features shown in its API Keys dashboard:
- Alert webhook: low-balance, zero-balance and API-key-budget alerts.
- OpenTelemetry export: request-level model, token, latency, cost and request-ID metadata.

## Backend environment variables

Set these on the ZEROAXIS backend service in Render. Generate two different long random secrets and keep them in Render; do not commit them to Git.

- `AICREDITS_OTEL_INGEST_TOKEN`: bearer token used by the OpenTelemetry exporter.
- `AICREDITS_ALERT_WEBHOOK_SECRET`: secret path segment used by the alert webhook URL.

No secret values are included in this repository.

## AICredits OpenTelemetry export

Collector endpoint:

`https://zeroaxis.in/api/ai/admin/integrations/aicredits/otel/v1/traces`

Request header:

`Authorization: Bearer <AICREDITS_OTEL_INGEST_TOKEN>`

Select HTTP JSON / OTLP export and keep **Include prompt and reply text OFF**. ZEROAXIS only retains whitelisted billing/performance attributes (cost, token counts, model, provider, request ID, status, latency and duration). It does not store prompt/reply attributes.

## AICredits alert webhook

Webhook URL:

`https://zeroaxis.in/api/ai/admin/integrations/aicredits/alerts/<AICREDITS_ALERT_WEBHOOK_SECRET>`

The endpoint accepts JSON notifications and stores a restricted set of alert metadata. AICredits' dashboard controls which alert events it sends.

## Admin controls

The Admin → AI Finance & Controls page provides:
- Customer wallet lookup and audited add/deduct adjustments.
- Customer payment and wallet-ledger history.
- Verified AI top-up records with provider order and transaction references.
- Editable recharge bonus threshold, percentage, minimum and maximum top-up amounts.
- Official model input/output INR rates from `https://api.aicredits.in/api/models`.
- Received alert notifications and recent OpenTelemetry spans.

## Cost-accounting interpretation

For new AI operations, ZEROAXIS prefers the official AICredits model catalogue's separate input/output INR per-token rates. If the catalogue is unavailable or a model is missing, it falls back to the configured blended estimate and labels the record accordingly. OpenTelemetry-reported INR cost attributes are shown separately as provider-reported telemetry.

The model catalogue is dynamic; historical request calculations are stored at the time the operation is recorded and are not silently repriced when catalogue rates change. Provider invoices and AICredits wallet transaction history remain the reconciliation sources. Revenue less recorded costs is only an estimate and does not include every business expense, payment fee, tax or accounting adjustment.

## Safety

- Payment success remains determined by the existing ZapUPI server-side verification flow. Admin controls cannot mark a pending payment as paid.
- Wallet changes require administrator authentication and a reason, and create ledger/audit records.
- Prompt/reply telemetry is deliberately excluded.
- The integration endpoints are disabled until their respective secrets are configured.
