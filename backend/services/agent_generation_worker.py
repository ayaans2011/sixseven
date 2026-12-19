"""Mongo-backed background worker for ZEROAXIS multi-file AI generation."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from database import get_db
from fastapi import HTTPException

from services.ai_agent import generate_project_files, get_max_output_tokens, _generation_error_code
from routes.ai_credits import refund_credits

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
HEARTBEAT_SECONDS = 60
STALE_AFTER = timedelta(minutes=10)


def _now():
    return datetime.now(timezone.utc)


async def _heartbeat_generation_job(db, job_id, stop_event):
    """Keep a live generation lease fresh while a provider call is running."""
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=HEARTBEAT_SECONDS)
            break
        except asyncio.TimeoutError:
            try:
                await db.ai_generation_jobs.update_one(
                    {"_id": job_id, "status": "running"},
                    {"$set": {
                        "updated_at": _now().isoformat(),
                        "worker_heartbeat_at": _now().isoformat(),
                    }},
                )
            except Exception:
                logger.exception("Could not refresh generation worker lease: job_id=%s", str(job_id))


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
        # The browser is not involved in this worker. Refresh the Mongo lease
        # while the provider call runs so a slow generation is not mistaken for
        # a dead worker and claimed a second time by another instance.
        heartbeat_stop = asyncio.Event()
        heartbeat_task = asyncio.create_task(
            _heartbeat_generation_job(db, job_id, heartbeat_stop),
            name=f"generation-heartbeat-{job_id}",
        )
        try:
            files, usage, provider_name, model_name = await asyncio.to_thread(
                generate_project_files, job["prompt"],
                max(8192, int(job.get("max_output_tokens") or get_max_output_tokens())), True,
                checkpoint_files, persist_checkpoint,
            )
        finally:
            heartbeat_stop.set()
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


async def run_agent_generation_worker():
    """Claim jobs atomically so multiple backend instances do not process one job twice."""
    db = get_db()
    while True:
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
            await asyncio.sleep(POLL_SECONDS)
            continue
        if not job:
            await asyncio.sleep(POLL_SECONDS)
            continue
        await process_claimed_generation_job(db, job)
