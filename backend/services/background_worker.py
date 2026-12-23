"""Dedicated Render worker entrypoint for ZEROAXIS Mongo-backed job queues.

Run with: python -m services.background_worker
"""
import asyncio
import logging
import signal

from database import close_db, ensure_indexes
from services.agent_generation_worker import run_agent_generation_worker
from services.agent_plan_worker import run_agent_plan_worker
from services.autonomous_repair_worker import run_autonomous_repair_worker
from services.daytona_browser_worker import run_daytona_browser_test_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("zeroaxis.worker")


async def main():
    await ensure_indexes()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop_event.set))

    tasks = [
        asyncio.create_task(run_agent_generation_worker(stop_event), name="agent-generation-worker"),
        asyncio.create_task(run_agent_plan_worker(stop_event), name="agent-plan-worker"),
        asyncio.create_task(run_autonomous_repair_worker(stop_event), name="autonomous-repair-worker"),
        asyncio.create_task(run_daytona_browser_test_worker(stop_event), name="daytona-browser-test-worker"),
    ]
    logger.info("Dedicated MongoDB worker started; generation, planning, repair and browser-test queues are active")
    try:
        await stop_event.wait()
        logger.info("Shutdown requested; stopping new claims and draining active jobs")
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await close_db()
        logger.info("Dedicated worker shut down cleanly")


if __name__ == "__main__":
    asyncio.run(main())
