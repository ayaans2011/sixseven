# Dedicated ZEROAXIS background worker (Render)

ZEROAXIS stores asynchronous generation, planning, and autonomous-repair jobs in MongoDB. The dedicated worker polls those existing collections; no Redis, new database, or queue migration is required.

## Create the worker service

Create a **Background Worker** in the same Render workspace and region as the existing `sixseven-backend` service.

- Repository: `ayaans2011/sixseven`
- Branch: `main` after this change is merged
- Root directory: `backend`
- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `python -m services.background_worker`
- Instance count: start with one instance

Copy the backend service's required environment variables to the worker using Render's secure environment-variable UI or a shared environment group. At minimum this includes `MONGO_URL` and `DB_NAME`, plus the same AI provider/fallback, Daytona, and other secrets needed by the job types you want processed. Do not put secret values in this repository or in support messages.

The worker runs three independent queue consumers:
- `ai_generation_jobs` — multi-file project generation
- `ai_plan_jobs` — AI implementation planning
- `ai_autonomous_repair_jobs` — isolated build/test/repair

## Safe cutover

1. Deploy the worker and confirm its logs say that the dedicated MongoDB worker has started.
2. Keep the existing backend's embedded workers enabled during this initial check. Atomic MongoDB job claims prevent two workers from claiming the same queued job.
3. Submit a small test generation and confirm the worker logs a claim/completion and the project appears in the account.
4. Only after the worker is verified, set `ZEROAXIS_EMBEDDED_WORKERS_ENABLED=false` on the **web backend** service and deploy/restart it. Do not set this to false before the dedicated worker is healthy.
5. Confirm the backend logs say embedded workers are disabled and the dedicated worker continues processing jobs.

## Shutdown and recovery

The worker handles SIGTERM/SIGINT by stopping new claims and allowing already-claimed work to finish before closing MongoDB. Generation and planning provider calls update heartbeat timestamps so another worker does not mistake a healthy long request for abandoned work. If a process is forcibly terminated, existing job checkpoints/stale-job recovery remain the recovery path.

Start with one worker instance. Additional instances can be added later because job claims use atomic MongoDB updates, but validate provider rate limits and duplicate/lease behavior before scaling.

## Cost and deployment boundary

This repository change only adds worker code and instructions. It does not create a Render service, select a paid compute plan, change billing, copy secrets, or deploy anything. Render worker availability and pricing depend on the workspace's current plan; review the price in Render before creating the service.
