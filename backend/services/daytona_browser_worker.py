"""Mongo-backed worker for Playwright checks inside existing Daytona previews."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from database import get_db
from routes.ai_credits import refund_credits
from security import audit_log
from services.daytona_preview import DaytonaNotConfigured, DaytonaPreviewError
from services.daytona_browser import run_daytona_browser_tests

logger = logging.getLogger(__name__)
POLL_SECONDS = 2
HEARTBEAT_SECONDS = 60
STALE_AFTER = timedelta(minutes=15)


def _now():
    return datetime.now(timezone.utc)


async def process_claimed_browser_test(db, job):
    job_id = job["_id"]
    project_id = job["project_id"]
    test_completed = False
    try:
        await db.ai_daytona_browser_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {"stage": "starting", "updated_at": _now().isoformat()}},
        )
        heartbeat_stopped = asyncio.Event()

        async def heartbeat():
            while not heartbeat_stopped.is_set():
                try:
                    await asyncio.wait_for(heartbeat_stopped.wait(), timeout=HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    result = await db.ai_daytona_browser_jobs.update_one(
                        {"_id": job_id, "status": "running"},
                        {"$set": {
                            "updated_at": _now().isoformat(),
                            "worker_heartbeat_at": _now().isoformat(),
                        }},
                    )
                    if not result.matched_count:
                        logger.warning("Browser-test job lease was lost: job_id=%s", str(job_id))
                        return

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            result = await asyncio.to_thread(run_daytona_browser_tests, job["sandbox_id"])
            test_completed = True
        finally:
            heartbeat_stopped.set()
            await heartbeat_task

        created_at = _now().isoformat()
        try:
            await db.ai_daytona_browser_runs.insert_one({
                "user_id": job["user_id"], "project_id": project_id, "created_at": created_at,
                "status": result.get("status"), "page_error_count": len(result.get("page_errors", [])),
            })
        except Exception:
            logger.exception("Could not save Daytona browser-test quota record: job_id=%s", str(job_id))

        await db.ai_daytona_browser_jobs.update_one(
            {"_id": job_id, "status": "running"},
            {"$set": {
                "status": "completed", "stage": "completed",
                "report": {"project_id": project_id, "title": job.get("title", "Untitled project"), **result},
                "updated_at": created_at, "finished_at": created_at,
            }},
        )
        try:
            await audit_log(
                "ai_agent_browser_test", job["user_id"], job.get("user_email"),
                "ai_project", project_id,
            )
        except Exception:
            logger.exception("Could not audit Daytona browser test: job_id=%s", str(job_id))
        return "completed"
    except DaytonaNotConfigured as exc:
        failure_reason = str(exc)
    except DaytonaPreviewError as exc:
        failure_reason = str(exc)
        logger.warning(
            "Daytona browser test failed: job_id=%s reason=%s",
            str(job_id), failure_reason[:200],
        )
    except Exception:
        failure_reason = (
            "The browser test ran, but its report could not be saved. Please run it again."
            if test_completed else "Browser test failed unexpectedly. Please retry."
        )
        logger.exception("Unexpected Daytona browser-test failure: job_id=%s", str(job_id))

    await _fail_browser_test_job(db, job, failure_reason, refund=not test_completed)
    return "failed"


async def _fail_browser_test_job(db, job, failure_reason, refund=True):
    if refund and job.get("credit_operation_id") and job.get("credit_cost_milli"):
        try:
            await refund_credits(
                job["user_id"], int(job["credit_cost_milli"]),
                job["credit_operation_id"], "Browser test failed",
            )
        except Exception:
            logger.exception("Could not refund failed browser-test credits: job_id=%s", str(job["_id"]))
    finished_at = _now().isoformat()
    await db.ai_daytona_browser_jobs.update_one(
        {"_id": job["_id"]},
        {"$set": {
            "status": "failed", "stage": "failed", "failure_reason": failure_reason,
            "updated_at": finished_at, "finished_at": finished_at,
        }},
    )


async def run_daytona_browser_test_worker(stop_event=None):
    """Claim queued tests atomically, recover stale jobs, and process reports."""
    db = get_db()
    while stop_event is None or not stop_event.is_set():
        now = _now()
        stale_before = (now - STALE_AFTER).isoformat()
        try:
            stale_job = await db.ai_daytona_browser_jobs.find_one_and_update(
                {"status": "running", "updated_at": {"$lt": stale_before}},
                {"$set": {
                    "status": "failed", "stage": "failed",
                    "failure_reason": "The browser-test worker stopped before finishing. Credits were refunded.",
                    "updated_at": now.isoformat(), "finished_at": now.isoformat(),
                }},
                return_document=ReturnDocument.AFTER,
            )
            if stale_job:
                await _fail_browser_test_job(
                    db, stale_job,
                    "The browser-test worker stopped before finishing. Credits were refunded.",
                )
            job = await db.ai_daytona_browser_jobs.find_one_and_update(
                {"status": "queued"},
                {"$set": {
                    "status": "running", "stage": "starting",
                    "updated_at": now.isoformat(), "started_at": now.isoformat(),
                }},
                sort=[("created_at", 1)],
                return_document=ReturnDocument.AFTER,
            )
        except Exception:
            logger.exception("Could not claim a Daytona browser-test job")
            job = None

        if job:
            await process_claimed_browser_test(db, job)
            continue
        if stop_event is not None:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                pass
        else:
            await asyncio.sleep(POLL_SECONDS)
