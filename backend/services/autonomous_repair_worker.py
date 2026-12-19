"""Mongo-backed worker for durable autonomous repair jobs."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument
from database import get_db
from routes.ai_builder import _execute_autonomous_repair

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
MAX_JOB_AGE = timedelta(hours=2)


def _now():
    return datetime.now(timezone.utc)


async def run_autonomous_repair_worker(stop_event=None):
    db = get_db()
    # Do not silently replay a possibly partially executed AI repair after a process crash.
    stale = (_now() - MAX_JOB_AGE).isoformat()
    await db.ai_autonomous_repair_jobs.update_many(
        {"status": "running", "updated_at": {"$lt": stale}},
        {"$set": {"status": "failed", "stage": "failed",
                  "message": "Worker stopped before this job finished. Original project files were preserved.",
                  "finished_at": _now().isoformat(), "updated_at": _now().isoformat()}},
    )
    while stop_event is None or not stop_event.is_set():
        now = _now().isoformat()
        try:
            job = await db.ai_autonomous_repair_jobs.find_one_and_update(
                {"status": "queued"},
                {"$set": {"status": "running", "stage": "starting",
                          "message": "Worker claimed the repair job. Preparing isolated validation.",
                          "started_at": now, "updated_at": now}},
                sort=[("created_at", 1)],
                return_document=ReturnDocument.AFTER,
            )
        except Exception:
            logger.exception("Could not claim autonomous repair job")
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
        job_id = job["_id"]
        try:
            await db.ai_autonomous_repair_jobs.update_one(
                {"_id": job_id, "status": "running"},
                {"$set": {"stage": "building_testing_repairing",
                          "message": "Building, testing and repairing in the isolated preview. This may take several minutes.",
                          "updated_at": _now().isoformat()}},
            )
            result = await _execute_autonomous_repair(
                job["project_id"], job.get("user_snapshot") or {"id": job["user_id"]}, job_id=job_id
            )
            status = result.get("status", "needs_manual_review")
            await db.ai_autonomous_repair_jobs.update_one(
                {"_id": job_id, "status": "running"},
                {"$set": {"status": "completed" if status == "passed" else ("cancelled" if status == "cancelled" else "needs_manual_review"),
                          "stage": "completed" if status == "passed" else ("cancelled" if status == "cancelled" else "manual_review"),
                          "message": "Autonomous repair passed validation." if status == "passed" else result.get("message", "Manual review is required."),
                          "repair_attempts": result.get("repair_attempts", 0),
                          "validation_history": result.get("validation_history", []),
                          "result": result, "updated_at": _now().isoformat(),
                          "finished_at": _now().isoformat()}},
            )
        except Exception as exc:
            logger.exception("Autonomous repair job failed: job_id=%s", job_id)
            detail = getattr(exc, "detail", None) or "The autonomous repair worker could not finish this job."
            await db.ai_autonomous_repair_jobs.update_one(
                {"_id": job_id},
                {"$set": {"status": "failed", "stage": "failed", "message": str(detail)[:500],
                          "updated_at": _now().isoformat(), "finished_at": _now().isoformat()}},
            )
