"""Mongo-backed background worker for ZEROAXIS multi-file AI generation."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from database import get_db
from fastapi import HTTPException

from services.ai_agent import generate_project_files, get_max_output_tokens, _generation_error_code, _is_retryable_generation_error
from routes.ai_credits import refund_credits

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
HEARTBEAT_SECONDS = 60
STALE_AFTER = timedelta(minutes=3)
MAX_AUTOMATIC_RETRIES = 1


def _now():
    return datetime.now(timezone.utc)


async def process_claimed_generation_job(db, job):
    """Process one already-claimed job; kept separate for deterministic reliability tests."""
    job_id = job["_id"]
    try:
        existing_project = await db.ai_projects.find_one({
            "generation_job_id": job_id, "user_id": job["user_id"],
        })
        if existing_project:
            await db.ai_generation_jobs.update_one(
                {"_id": job_id},
                {"$set": {
                    "status": "completed", "stage": "completed",
                    "message": f"Your project is ready ({len(existing_project.get('files', {}))} files).",
                    "project_id": existing_project["_id"],
                    "file_count": len(existing_project.get("files", {})),
                    "updated_at": _now().isoformat(),
                }},
            )
            return "completed"

        loop = asyncio.get_running_loop()
        checkpoint_files = dict(job.get("checkpoint_files") or {})
        def persist_checkpoint(path, content, all_files):
            # Motor operations return awaitables/Futures, not coroutine objects.
            # run_coroutine_threadsafe requires a coroutine, so wrap the database
            # operation in an async function before submitting it to the event loop.
            job["checkpoint_files"] = dict(all_files)

            async def write_checkpoint():
                await db.ai_generation_jobs.update_one(
                    {"_id": job_id, "status": "running"},
                    {"$set": {
                        "checkpoint_files": dict(all_files),
                        "completed_files": len(all_files),
                        "stage": "generating",
                        "message": f"Generated {len(all_files)} files; continuing with the remaining files.",
                        "updated_at": _now().isoformat(),
                    }},
                )

            future = asyncio.run_coroutine_threadsafe(write_checkpoint(), loop)
            future.result(timeout=20)
        # Keep the lease fresh while the synchronous provider call runs in a thread.
        # Without this heartbeat, another Render instance can reclaim a healthy job
        # after STALE_AFTER and leave the UI appearing stuck or cause duplicate work.
        heartbeat_stopped = asyncio.Event()

        async def heartbeat():
            while not heartbeat_stopped.is_set():
                try:
                    await asyncio.wait_for(heartbeat_stopped.wait(), timeout=HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    result = await db.ai_generation_jobs.update_one(
                        {"_id": job_id, "status": "running"},
                        {"$set": {
                            "updated_at": _now().isoformat(),
                            "worker_heartbeat_at": _now().isoformat(),
                        }},
                    )
                    if not result.matched_count:
                        logger.warning("Generation job lease was lost: job_id=%s", str(job_id))
                        return

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            files, usage, provider_name, model_name = await asyncio.to_thread(
                generate_project_files, job["prompt"],
                max(8192, int(job.get("max_output_tokens") or get_max_output_tokens())), True,
                checkpoint_files, persist_checkpoint,
            )
        finally:
            heartbeat_stopped.set()
            await heartbeat_task
        from routes.ai_credits import record_ai_usage
        await record_ai_usage(
            user_id=job["user_id"], operation_id="generation:" + str(job_id),
            operation="multi_file_generation", provider=provider_name,
            model=model_name, usage=usage,
        )
        await db.ai_generation_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {
                "stage": "saving",
                "message": "The files are ready. Saving your project.",
                "updated_at": _now().isoformat(),
            }},
        )
        project = {
            "user_id": job["user_id"], "title": job.get("title") or "Untitled project",
            "prompt": job["prompt"], "files": files, "project_type": "multi_file",
            "generation_job_id": job_id, "created_at": _now().isoformat(),
        }
        result = await db.ai_projects.insert_one(project)
        await db.ai_generation_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {
                "status": "completed", "stage": "completed",
                "message": f"Your project is ready ({len(files)} files).",
                "project_id": result.inserted_id, "file_count": len(files),
                "checkpoint_files": {}, "completed_files": len(files),
                "updated_at": _now().isoformat(),
            }},
        )
        logger.info("Agent generation job completed: job_id=%s files=%s", str(job_id), len(files))
        return "completed"
    except Exception as exc:
        message = getattr(exc, "detail", None) or "The AI could not finish this project. Please try again."
        checkpoint_count = len(job.get("checkpoint_files") or {})
        message = str(message)[:420]
        if checkpoint_count:
            message += f" {checkpoint_count} completed files were checkpointed and can be reused on retry."
        error_code = (
            _generation_error_code(exc.status_code, message)
            if isinstance(exc, HTTPException)
            else "generation_internal_error"
        )
        logger.exception(
            "Agent generation job failed: job_id=%s error_code=%s exception_type=%s",
            str(job_id), error_code, type(exc).__name__,
        )
        retry_count = int(job.get("automatic_retry_count") or 0)
        retryable = isinstance(exc, HTTPException) and _is_retryable_generation_error(exc)
        if retryable and retry_count < MAX_AUTOMATIC_RETRIES:
            # Keep the original credit reservation and saved file checkpoints.
            # Re-queue the same Mongo job so polling and restart recovery continue.
            await db.ai_generation_jobs.update_one(
                {"_id": job_id, "status": "running"},
                {"$set": {
                    "status": "queued", "stage": "retrying",
                    "automatic_retry_count": retry_count + 1,
                    "message": (
                        "An AI provider returned incomplete output. Retrying once "
                        f"using {checkpoint_count} saved files."
                    ),
                    "error_code": error_code,
                    "updated_at": _now().isoformat(),
                }},
            )
            logger.warning(
                "Re-queued generation job for one bounded recovery attempt: job_id=%s checkpoint_files=%s",
                str(job_id), checkpoint_count,
            )
            return "queued"
        if job.get("credit_operation_id") and job.get("credit_cost_milli"):
            try:
                await refund_credits(
                    job["user_id"], int(job["credit_cost_milli"]),
                    job["credit_operation_id"], "Multi-file generation failed",
                )
            except Exception:
                logger.exception("Could not refund failed generation credits: job_id=%s", str(job_id))
        await db.ai_generation_jobs.update_one(
            {"_id": job_id},
            {"$set": {
                "status": "failed", "stage": "failed", "message": message,
                "error_code": error_code,
                "updated_at": _now().isoformat(),
            }},
        )
        return "failed"


async def run_agent_generation_worker(stop_event=None):
    """Claim jobs atomically; stop only after the active job reaches a safe boundary."""
    db = get_db()
    while stop_event is None or not stop_event.is_set():
        now = _now()
        stale_before = (now - STALE_AFTER).isoformat()
        try:
            job = await db.ai_generation_jobs.find_one_and_update(
                {"$or": [
                    {"status": "queued"},
                    {"status": "running", "updated_at": {"$lt": stale_before}},
                ]},
                {"$set": {
                    "status": "running", "stage": "generating",
                    "message": "The AI is creating your project files.",
                    "updated_at": now.isoformat(),
                }},
                sort=[("created_at", 1)], return_document=ReturnDocument.AFTER,
            )
        except Exception:
            logger.exception("Could not claim an agent generation job")
            if stop_event is not None:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=POLL_SECONDS)
                except asyncio.TimeoutError:
                    pass
            else:
                await asyncio.sleep(POLL_SECONDS)
            continue
        if not job:
            if stop_event is not None:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=POLL_SECONDS)
                except asyncio.TimeoutError:
                    pass
            else:
                await asyncio.sleep(POLL_SECONDS)
            continue
        await process_claimed_generation_job(db, job)
