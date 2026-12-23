import os
import logging
import asyncio
import contextlib
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from datetime import datetime, timezone

from database import get_db, ensure_indexes, close_db
from services.email import close_email_client
from security import hash_password, verify_password
from routes.auth import router as auth_router
from routes.admin_auth import router as admin_auth_router
from routes.services import router as services_router
from routes.enquiries import router as enquiries_router
from routes.orders import router as orders_router
from routes.notifications import router as notif_router
from routes.admin import router as admin_router
from routes.files import router as files_router
from routes.messages import router as messages_router
from routes.reports import router as reports_router
from routes.support import router as support_router
from routes.coupons import router as coupons_router
from routes.ai_builder import router as ai_builder_router
from routes.ai_credits import router as ai_credits_router
from routes.ai_admin_controls import router as ai_admin_controls_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("zeroaxis")
agent_generation_worker_task = None
agent_plan_worker_task = None
autonomous_repair_worker_task = None
generation_worker_stop_event = None
daytona_browser_worker_task = None
daytona_browser_worker_stop_event = None

app = FastAPI(title="ZEROAXIS API", version="1.0")

default_cors_origins = "https://zeroaxis.in,https://www.zeroaxis.in,https://sixseven-frontend.onrender.com"
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[origin.strip() for origin in os.environ.get("CORS_ORIGINS", default_cors_origins).split(",") if origin.strip()],
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response

app.include_router(auth_router)
app.include_router(admin_auth_router)
app.include_router(services_router)
app.include_router(enquiries_router)
app.include_router(orders_router)
app.include_router(notif_router)
app.include_router(admin_router)
app.include_router(files_router)
app.include_router(messages_router)
app.include_router(reports_router)
app.include_router(support_router)
app.include_router(coupons_router)
app.include_router(ai_builder_router)
app.include_router(ai_credits_router)
app.include_router(ai_admin_controls_router)


@app.get("/api/")
async def root():
    return {"service": "ZEROAXIS", "status": "ok"}


@app.get("/api/health")
async def health():
    return {"status": "ok", "time": datetime.now(timezone.utc).isoformat()}


async def _seed_admin(email: str, password: str, name: str):
    if not email or not password:
        logger.warning("Admin bootstrap skipped: ADMIN_EMAIL and ADMIN_PASSWORD must both be configured.")
        return
    db = get_db()
    email = email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing is None:
        await db.users.insert_one({
            "email": email,
            "password_hash": hash_password(password),
            "name": name,
            "role": "admin",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info("Created configured administrator account.")
        return

    # Never promote a customer account to administrator during application startup.
    if existing.get("role") != "admin":
        logger.error("Configured admin email belongs to a non-admin account; refusing automatic role promotion.")
        return

    # Only an explicitly configured secret may rotate an existing admin password.
    if not verify_password(password, existing.get("password_hash", "")):
        await db.users.update_one(
            {"_id": existing["_id"]},
            {"$set": {"password_hash": hash_password(password)}},
        )
        logger.info("Rotated password for the configured administrator account.")


async def _seed_default_content():
    db = get_db()
    defaults = {
        "hero": {"tagline": "Established Technology & Digital Services","headline": "Reliable technology work, delivered the traditional way.","subtext": "Zeroaxis provides technology and digital services with a focus on quality, accountability and long-term reliability."},
        "about": {"title": "About Zeroaxis","body": "Zeroaxis is a technology and digital services company. We work with clients to deliver software, digital solutions and technical support. Our approach is straightforward: understand the requirement, do the work properly, and deliver on schedule.","experience_years": "5","established": "2020"},
        "programmer": {"name": "Ayaan","title": "Main Programmer","bio": "Ayaan leads the technical work at Zeroaxis and is responsible for the majority of the programming and delivery. He brings hands-on experience across software development and technical problem-solving."},
        "udyam": {"registered": False,"number": "[UDYAM-XX-XX-XXXXXXX]","note": "Official Udyam/MSME registration details will be displayed here once verified."},
        "contact": {"email": "[YOUR EMAIL]","phone": "[YOUR PHONE]","address": "[YOUR ADDRESS]","hours": "Monday – Saturday, 10:00 – 19:00"},
        "why": {"points": ["5+ years of practical technology experience","Direct communication with the person doing the work","Transparent order tracking and payment verification","Straightforward pricing and clear timelines","Accountable end-to-end delivery"]},
        "announcement": {"text": "", "active": False},
    }
    for key, value in defaults.items():
        if not await db.content.find_one({"key": key}):
            await db.content.insert_one({"key": key, "value": value, "updated_at": datetime.now(timezone.utc).isoformat()})


async def _seed_default_services():
    db = get_db()
    items = [
        {"name": "Website Development", "slug": "website-development","description": "Custom websites — corporate, portfolio, informational sites with clean design and reliable hosting guidance.","price": 2999, "category": "Web", "active": True},
        {"name": "Web Application Development", "slug": "web-application","description": "Full-stack web applications with authentication, database, admin panel and role-based access.","price": 8999, "category": "Web", "active": True},
        {"name": "Mobile-Friendly Landing Page", "slug": "landing-page","description": "Single-page marketing website with contact form and mobile responsive design.","price": 1999, "category": "Web", "active": True},
        {"name": "Bug Fixing & Maintenance", "slug": "bug-fix","description": "Fix bugs, patch issues and maintain existing websites or applications on a per-task basis.","price": 1000, "category": "Support", "active": True},
        {"name": "Custom Software / Automation", "slug": "custom-software","description": "Automation scripts, custom tools and internal software tailored to specific business needs.","price": 9999, "category": "Software", "active": True},
        {"name": "Technical Consulting", "slug": "consulting","description": "Advisory sessions on architecture, stack selection, security or project planning.","price": 500, "category": "Advisory", "active": True},
    ]
    now = datetime.now(timezone.utc).isoformat()
    # Seed missing services only. Never overwrite prices or settings changed by an admin.
    for it in items:
        await db.services.update_one(
            {"slug": it["slug"]},
            {"$setOnInsert": {**it, "created_at": now}},
            upsert=True,
        )


@app.on_event("startup")
async def startup():
    await ensure_indexes()
    logger.info("File attachments use the configured MongoDB GridFS store.")
    admin_email = os.environ.get("ADMIN_EMAIL", "").strip()
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if admin_email and admin_password:
        await _seed_admin(admin_email, admin_password, "Zeroaxis Admin")
    else:
        logger.warning("No ADMIN_EMAIL/ADMIN_PASSWORD configured; no administrator will be bootstrapped.")

    owner_email = os.environ.get("OWNER_EMAIL", "").strip()
    owner_password = os.environ.get("OWNER_PASSWORD", "")
    if owner_email and owner_password:
        await _seed_admin(owner_email, owner_password, "ZEROAXIS Owner")
    elif owner_email or owner_password:
        logger.error("OWNER_EMAIL and OWNER_PASSWORD must be configured together; owner bootstrap skipped.")
    await _seed_default_content()
    await _seed_default_services()
    global agent_generation_worker_task, agent_plan_worker_task, autonomous_repair_worker_task, generation_worker_stop_event
    global daytona_browser_worker_task, daytona_browser_worker_stop_event
    embedded_workers_enabled = os.environ.get("ZEROAXIS_EMBEDDED_WORKERS_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
    if embedded_workers_enabled:
        from services.agent_generation_worker import run_agent_generation_worker
        from services.agent_plan_worker import run_agent_plan_worker
        from services.autonomous_repair_worker import run_autonomous_repair_worker
        from services.daytona_browser_worker import run_daytona_browser_test_worker
        generation_worker_stop_event = asyncio.Event()
        daytona_browser_worker_stop_event = asyncio.Event()
        agent_generation_worker_task = asyncio.create_task(
            run_agent_generation_worker(generation_worker_stop_event),
            name="agent-generation-worker",
        )
        agent_plan_worker_task = asyncio.create_task(run_agent_plan_worker(), name="agent-plan-worker")
        autonomous_repair_worker_task = asyncio.create_task(run_autonomous_repair_worker(), name="autonomous-repair-worker")
        daytona_browser_worker_task = asyncio.create_task(
            run_daytona_browser_test_worker(daytona_browser_worker_stop_event),
            name="daytona-browser-test-worker",
        )
        logger.info("Embedded AI background workers started")
    else:
        logger.info("Embedded AI background workers disabled; dedicated worker service is expected to process MongoDB queues")
    logger.info("ZEROAXIS backend started")


@app.on_event("shutdown")
async def shutdown():
    global agent_generation_worker_task, agent_plan_worker_task, autonomous_repair_worker_task, generation_worker_stop_event
    global daytona_browser_worker_task, daytona_browser_worker_stop_event
    if agent_generation_worker_task is not None:
        # Stop claiming new jobs and briefly allow the active job to checkpoint.
        if generation_worker_stop_event is not None:
            generation_worker_stop_event.set()
        try:
            await asyncio.wait_for(agent_generation_worker_task, timeout=20)
        except asyncio.TimeoutError:
            agent_generation_worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await agent_generation_worker_task
        agent_generation_worker_task = None
        generation_worker_stop_event = None
    if agent_plan_worker_task is not None:
        agent_plan_worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await agent_plan_worker_task
        agent_plan_worker_task = None
    if autonomous_repair_worker_task is not None:
        autonomous_repair_worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await autonomous_repair_worker_task
        autonomous_repair_worker_task = None
    if daytona_browser_worker_task is not None:
        if daytona_browser_worker_stop_event is not None:
            daytona_browser_worker_stop_event.set()
        try:
            await asyncio.wait_for(daytona_browser_worker_task, timeout=20)
        except asyncio.TimeoutError:
            daytona_browser_worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await daytona_browser_worker_task
        daytona_browser_worker_task = None
        daytona_browser_worker_stop_event = None
    if agent_generation_worker_task is not None:
        agent_generation_worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await agent_generation_worker_task
        agent_generation_worker_task = None
    await close_email_client()
    await close_db()
