"""Mongo-backed background worker for structured AI planning jobs."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pymongo import ReturnDocument

from database import get_db
from routes.ai_credits import refund_credits
from services.agent_planner import create_agent_plan

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
STALE_AFTER = timedelta(minutes=10)


def _now():
    return datetime.now(timezone.utc)


async def process_claimed_plan_job(db, job):
    """Process one claimed plan job; the provider call never runs in an HTTP request."""
    job_id = job["_id"]
    try:
        await db.ai_plan_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {
                "stage": "planning",
                "message": "The AI is preparing your implementation plan.",
                "updated_at": _now().isoformat(),
            }},
        )
        heartbeat_stopped = asyncio.Event()

        async def heartbeat():
            while not heartbeat_stopped.is_set():
                try:
                    await asyncio.wait_for(heartbeat_stopped.wait(), timeout=60)
                except asyncio.TimeoutError:
                    result = await db.ai_plan_jobs.update_one(
                        {"_id": job_id, "status": "running"},
                        {"$set": {"updated_at": _now().isoformat(), "worker_heartbeat_at": _now().isoformat()}},
                    )
                    if not result.matched_count:
                        logger.warning("Planning job lease was lost: job_id=%s", str(job_id))
                        return

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            plan = await asyncio.to_thread(create_agent_plan, job["prompt"])
        finally:
            heartbeat_stopped.set()
            await heartbeat_task
        await db.ai_plan_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {
                "status": "completed",
                "stage": "completed",
                "message": "Your implementation plan is ready.",
                "plan": plan,
                "updated_at": _now().isoformat(),
                "finished_at": _now().isoformat(),
            }},
        )
        try:
            from security import audit_log
            await audit_log(
                "ai_agent_project_planned", job["user_id"], job.get("user_email"),
                "ai_project", "planning_only",
            )
        except Exception:
            logger.exception("Could not write AI planning audit event: job_id=%s", str(job_id))
        logger.info("AI planning job completed: job_id=%s", str(job_id))
        return "completed"
    except Exception as exc:
        detail = getattr(exc, "detail", None) or "The AI could not prepare this plan. Please try again."
        status_code = getattr(exc, "status_code", None)
        error_code = "planning_timeout" if status_code == 504 else "planning_provider_error"
        message = str(detail)[:420]
        logger.exception(
            "AI planning job failed: job_id=%s error_code=%s exception_type=%s",
            str(job_id), error_code, type(exc).__name__,
        )
        if job.get("credit_operation_id") and job.get("credit_cost_milli"):
            try:
                await refund_credits(
                    job["user_id"], int(job["credit_cost_milli"]),
                    job["credit_operation_id"], "AI project planning failed",
                )
            except Exception:
                logger.exception("Could not refund failed planning credits: job_id=%s", str(job_id))
        await db.ai_plan_jobs.update_one(
            {"_id": job_id},
            {"$set": {
                "status": "failed",
                "stage": "failed",
                "message": message,
                "error_code": error_code,
                "updated_at": _now().isoformat(),
                "finished_at": _now().isoformat(),
            }},
        )
        return "failed"


async def run_agent_plan_worker(stop_event=None):
    """Claim planning jobs atomically and finish active work before graceful shutdown."""
    db = get_db()
    while stop_event is None or not stop_event.is_set():
        now = _now()
        stale_before = (now - STALE_AFTER).isoformat()
        try:
            stale_job = await db.ai_plan_jobs.find_one_and_update(
                {"status": "running", "updated_at": {"$lt": stale_before}},
                {"$set": {
                    "status": "failed",
                    "stage": "failed",
                    "message": "The planning worker stopped before finishing. Your planning credits have been refunded.",
                    "error_code": "planning_worker_interrupted",
                    "updated_at": now.isoformat(),
                    "finished_at": now.isoformat(),
                }},
                return_document=ReturnDocument.AFTER,
            )
            if stale_job and stale_job.get("credit_operation_id") and stale_job.get("credit_cost_milli"):
                await refund_credits(
                    stale_job["user_id"], int(stale_job["credit_cost_milli"]),
                    stale_job["credit_operation_id"], "AI planning worker interrupted",
                )
            job = await db.ai_plan_jobs.find_one_and_update(
                {"status": "queued"},
                {"$set": {
                    "status": "running",
                    "stage": "starting",
                    "message": "The planning worker has started your request.",
                    "started_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                }},
                sort=[("created_at", 1)],
                return_document=ReturnDocument.AFTER,
            )
        except Exception:
            logger.exception("Could not claim an AI planning job")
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
        await process_claimed_plan_job(db, job)
