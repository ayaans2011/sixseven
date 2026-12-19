"""Mongo-backed background worker for ZEROAXIS multi-file AI generation."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from database import get_db
from services.ai_agent import generate_project_files, get_max_output_tokens
from routes.ai_credits import refund_credits

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
STALE_AFTER = timedelta(minutes=10)


def _now():
    return datetime.now(timezone.utc)


async def run_agent_generation_worker():
    """Claim jobs atomically so multiple backend instances do not process one job twice."""
    db = get_db()
    while True:
        now = _now()
        stale_before = (now - STALE_AFTER).isoformat()
        try:
            job = await db.ai_generation_jobs.find_one_and_update(
                {
                    "$or": [
                        {"status": "queued"},
                        {"status": "running", "updated_at": {"$lt": stale_before}},
                    ]
                },
                {"$set": {
                    "status": "running",
                    "stage": "generating",
                    "message": "The AI is creating your project files.",
                    "updated_at": now.isoformat(),
                }},
                sort=[("created_at", 1)],
                return_document=ReturnDocument.AFTER,
            )
        except Exception:
            logger.exception("Could not claim an agent generation job")
            await asyncio.sleep(POLL_SECONDS)
            continue
        if not job:
            await asyncio.sleep(POLL_SECONDS)
            continue

        job_id = job["_id"]
        try:
            existing_project = await db.ai_projects.find_one({
                "generation_job_id": job_id, "user_id": job["user_id"],
            })
            if existing_project:
                await db.ai_generation_jobs.update_one(
                    {"_id": job_id},
                    {"$set": {
                        "status": "completed",
                        "stage": "completed",
                        "message": f"Your project is ready ({len(existing_project.get('files', {}))} files).",
                        "project_id": existing_project["_id"],
                        "file_count": len(existing_project.get("files", {})),
                        "updated_at": _now().isoformat(),
                    }},
                )
                continue
            files, usage, provider_name, model_name = await asyncio.to_thread(
                generate_project_files, job["prompt"], max(8192, int(job.get("max_output_tokens") or get_max_output_tokens())), True
            )
            from routes.ai_credits import record_ai_usage
            await record_ai_usage(
                user_id=job["user_id"], operation_id="generation:" + str(job_id),
                operation="multi_file_generation", provider=provider_name, model=model_name,
                usage=usage,
            )
            await db.ai_generation_jobs.update_one(
                {"_id": job_id, "status": "running"},
                {"$set": {
                    "stage": "saving",
                    "message": "The files are ready. Saving your project.",
                    "updated_at": _now().isoformat(),
                }},
            )
            created_at = _now().isoformat()
            project = {
                "user_id": job["user_id"],
                "title": job.get("title") or "Untitled project",
                "prompt": job["prompt"],
                "files": files,
                "project_type": "multi_file",
                "generation_job_id": job_id,
                "created_at": created_at,
            }
            result = await db.ai_projects.insert_one(project)
            await db.ai_generation_jobs.update_one(
                {"_id": job_id, "status": "running"},
                {"$set": {
                    "status": "completed",
                    "stage": "completed",
                    "message": f"Your project is ready ({len(files)} files).",
                    "project_id": result.inserted_id,
                    "file_count": len(files),
                    "updated_at": _now().isoformat(),
                }},
            )
            logger.info("Agent generation job completed: job_id=%s files=%s", str(job_id), len(files))
        except Exception as exc:
            # Keep provider details bounded and never log prompts or credentials.
            message = getattr(exc, "detail", None) or "The AI could not finish this project. Please try again."
            message = str(message)[:500]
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
                    "status": "failed",
                    "stage": "failed",
                    "message": message,
                    "updated_at": _now().isoformat(),
                }},
            )
            logger.exception("Agent generation job failed: job_id=%s", str(job_id))
