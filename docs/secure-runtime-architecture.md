# ZEROAXIS secure runtime architecture

## Current state

Generated project files are stored as source text. ZEROAXIS does not execute them
inside the API process. The static preview is not a full React, Node, Python, or
backend runtime.

The first runtime milestone is a **disposable isolated build sandbox**, not
production hosting. This document records the security boundary before any
provider integration is enabled.

## Required architecture

1. Authenticate the owner and verify project ownership before creating a job.
2. Validate file paths and build a bounded source-only bundle.
3. Exclude VCS metadata, dependency directories, caches, environment files,
   credentials, private keys, and unrelated user data.
4. Create a disposable microVM with egress set to `deny-all` by default.
   Never use `allow-all`. Any later network access must use an explicit,
   reviewed domain allow-list and must not expose internal/private services.
5. Keep the Render API key in the trusted backend only. Never pass it, database
   credentials, AI provider keys, or the backend process environment into a
   guest sandbox.
6. Use fixed, argument-array commands and explicit working directories. Do not
   interpolate prompts, filenames, or model output into shell command strings.
7. Apply hard wall-clock, file-count, output-size, and concurrency limits.
   Treat stdout, stderr, downloaded artifacts, and generated manifests as
   untrusted data.
8. Track sandbox IDs immediately. Terminate disposable sandboxes on success,
   failure, timeout, and cancellation; record cleanup failures for follow-up.
9. Download outputs into fresh staging, validate them, and only then make them
   available to the user.
10. Expose a preview only through a separate HTTPS gateway with short-lived,
    signed, project-scoped access. A sandbox does not automatically provide a
    public preview URL.

## Implemented foundation

`backend/services/runtime_safety.py` provides source-bundle filtering, strict
path and secret-file checks, size limits, a deny-all network default, and
non-secret readiness reporting. It does not create sandboxes, execute commands,
or expose preview URLs.

## Enablement gates

- Confirm the Render workspace is enabled for Sandboxes and approve any
  associated billing with the account owner/guardian.
- Install and pin the supported Render SDK version in the trusted backend.
- Configure credentials only in the trusted backend environment.
- Build and security-review the sandbox manager, cleanup path, and job limits.
- Build a separate preview gateway; do not expose the backend or sandbox
  directly to the public internet.
- Test malicious paths, archive expansion, process timeouts, output flooding,
  egress denial, cross-project access, and cleanup failures before release.

Until every gate is completed, live execution and live preview must remain
disabled. No production resources are created by this foundation.
