"""Account-scoped AI credit wallet and verified ZapUPI top-ups.

Customer payment endpoints are disabled by default. Enable AI_CREDIT_PAYMENTS_ENABLED
only after the account owner/guardian has approved the merchant account, pricing and live
payment terms. Credits are integer milli-credits to avoid floating-point rounding.
"""
import logging
import os
import secrets
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from database import get_client, get_db
from security import get_current_user, audit_log

router = APIRouter(prefix="/api/ai/credits", tags=["ai-credits"])
logger = logging.getLogger("zeroaxis.ai_credits")

WELCOME_MILLI = 50_000
TOPUP_AMOUNT = 119.00
TOPUP_MILLI = 84_500
ZAPUPI_API_BASE = "https://pay.zapupi.com/api"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _admin(user):
    return isinstance(user, dict) and user.get("role") == "admin"


async def ensure_wallet(user_id: str):
    db = get_db()
    try:
        created = await db.ai_credit_wallets.update_one(
            {"user_id": user_id},
            {"$setOnInsert": {
                "user_id": user_id,
                "balance_milli": WELCOME_MILLI,
                "welcome_granted": True,
                "created_at": _now(),
                "updated_at": _now(),
            }},
            upsert=True,
        )
    except DuplicateKeyError:
        created = None
    if created and created.upserted_id:
        await db.ai_credit_ledger.update_one(
            {"operation_id": "welcome:" + user_id},
            {"$setOnInsert": {
                "operation_id": "welcome:" + user_id, "user_id": user_id,
                "delta_milli": WELCOME_MILLI, "status": "welcome",
                "description": "One-time new customer welcome credits", "created_at": _now(),
            }},
            upsert=True,
        )
    return await db.ai_credit_wallets.find_one({"user_id": user_id})


async def get_balance_milli(user_id: str) -> int:
    wallet = await ensure_wallet(user_id)
    return int(wallet.get("balance_milli", 0))


async def charge_credits(user_id: str, milli: int, operation_id: str, description: str):
    """Atomically debit one user's wallet and write its ledger entry."""
    if milli <= 0:
        return
    db = get_db()
    await ensure_wallet(user_id)
    client = get_client()
    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                existing = await db.ai_credit_ledger.find_one(
                    {"operation_id": operation_id}, session=session
                )
                if existing:
                    if existing.get("user_id") != user_id:
                        raise HTTPException(status_code=409, detail="Credit operation reference conflict.")
                    if existing.get("status") == "charged":
                        return
                    raise HTTPException(status_code=409, detail="This credit operation is already being processed.")
                changed = await db.ai_credit_wallets.update_one(
                    {"user_id": user_id, "balance_milli": {"$gte": milli}},
                    {"$inc": {"balance_milli": -milli}, "$set": {"updated_at": _now()}},
                    session=session,
                )
                if not changed.modified_count:
                    raise HTTPException(status_code=402, detail="You have run out of AI credits. Top up your wallet to continue.")
                await db.ai_credit_ledger.insert_one({
                    "operation_id": operation_id, "user_id": user_id, "delta_milli": -milli,
                    "status": "charged", "description": description, "created_at": _now(),
                }, session=session)
    except DuplicateKeyError:
        existing = await db.ai_credit_ledger.find_one({"operation_id": operation_id})
        if existing and existing.get("user_id") == user_id and existing.get("status") == "charged":
            return
        raise HTTPException(status_code=409, detail="This credit operation was already submitted.")


async def refund_credits(user_id: str, milli: int, operation_id: str, reason: str):
    """Refund a failed AI operation exactly once."""
    if milli <= 0:
        return
    db = get_db()
    client = get_client()
    async with await client.start_session() as session:
        async with session.start_transaction():
            reservation = await db.ai_credit_ledger.find_one_and_update(
                {"operation_id": operation_id, "user_id": user_id, "status": "charged"},
                {"$set": {"status": "refunded", "refund_reason": reason[:180], "refunded_at": _now()}},
                return_document=ReturnDocument.BEFORE, session=session,
            )
            if reservation:
                await db.ai_credit_wallets.update_one(
                    {"user_id": user_id},
                    {"$inc": {"balance_milli": milli}, "$set": {"updated_at": _now()}},
                    session=session,
                )
                await db.ai_credit_ledger.insert_one({
                    "operation_id": "refund:" + operation_id, "user_id": user_id,
                    "delta_milli": milli, "status": "refunded", "description": reason[:180],
                    "created_at": _now(),
                }, session=session)


def _zap_key():
    key = os.environ.get("ZAPUPI_API_KEY", "").strip()
    if not key:
        raise HTTPException(status_code=503, detail="The payment provider is not configured.")
    return key


async def _zap_post(path: str, payload: dict):
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
            response = await client.post(
                ZAPUPI_API_BASE + path, json=payload,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
            )
            data = response.json() if response.content else {}
            if response.status_code >= 400 or not isinstance(data, dict):
                raise HTTPException(status_code=502, detail="The payment provider could not process this request.")
            nested = data.get("data")
            return {**data, **nested} if isinstance(nested, dict) else data
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError):
        logger.warning("AI credit payment provider request failed")
        raise HTTPException(status_code=502, detail="Could not contact the payment provider.")


def _payments_enabled():
    return os.environ.get("AI_CREDIT_PAYMENTS_ENABLED", "").strip().lower() in {"1", "true", "yes"}


@router.get("/wallet")
async def wallet(user: dict = Depends(get_current_user)):
    if _admin(user):
        return {"is_admin": True, "unlimited": True, "balance": None, "welcome_credits": 0}
    balance = await get_balance_milli(user["id"])
    return {"is_admin": False, "unlimited": False, "balance": round(balance / 1000, 3),
            "welcome_credits": 50, "topup_amount_inr": TOPUP_AMOUNT, "topup_credits": TOPUP_MILLI / 1000,
            "payments_enabled": _payments_enabled()}


@router.get("/ledger")
async def ledger(user: dict = Depends(get_current_user)):
    if _admin(user):
        return []
    db = get_db()
    rows = await db.ai_credit_ledger.find(
        {"user_id": user["id"], "status": {"$in": ["welcome", "charged", "refunded", "topup"]}},
        {"_id": 0, "operation_id": 0, "user_id": 0},
    ).sort("created_at", -1).limit(50).to_list(50)
    return [{"delta": round(row.get("delta_milli", 0) / 1000, 3),
             "description": row.get("description", ""), "status": row.get("status"),
             "created_at": row.get("created_at")} for row in rows]


@router.post("/topup/create")
async def create_topup(user: dict = Depends(get_current_user)):
    if _admin(user):
        raise HTTPException(status_code=400, detail="Admin testing accounts do not need customer credit top-ups.")
    if not _payments_enabled():
        raise HTTPException(status_code=503, detail="Credit purchases are not enabled yet. The account owner must complete payment setup and approval.")
    db = get_db()
    await ensure_wallet(user["id"])
    pending = await db.ai_credit_topups.find_one({
        "user_id": user["id"], "status": "pending", "payment_url": {"$exists": True, "$ne": ""},
    }, sort=[("created_at", -1)])
    if pending:
        return {"order_id": pending["provider_order_id"], "amount": TOPUP_AMOUNT, "payment_url": pending["payment_url"]}
    provider_order_id = "ZXC" + secrets.token_hex(12).upper()
    webhook_url = os.environ.get("ZAPUPI_WEBHOOK_URL", "").strip()
    payload = {"zap_key": _zap_key(), "order_id": provider_order_id, "amount": f"{TOPUP_AMOUNT:.2f}",
               "remark": "ZEROAXIS AI credit top-up"}
    if webhook_url.startswith("https://"):
        payload["webhook_url"] = webhook_url
    provider = await _zap_post("/create-order", payload)
    payment_url = str(provider.get("payment_url") or "").strip()
    if str(provider.get("status") or "").strip().lower() not in {"success", "ok"} or str(provider.get("order_id") or provider_order_id) != provider_order_id or not payment_url.startswith("https://"):
        raise HTTPException(status_code=502, detail="The payment provider returned invalid checkout details.")
    await db.ai_credit_topups.insert_one({
        "user_id": user["id"], "provider": "zapupi", "provider_order_id": provider_order_id,
        "amount": TOPUP_AMOUNT, "credits_milli": TOPUP_MILLI, "status": "pending",
        "payment_url": payment_url, "created_at": _now(),
    })
    await audit_log("ai_credit_topup_created", user["id"], user.get("email"), "ai_credit_topup", provider_order_id)
    return {"order_id": provider_order_id, "amount": TOPUP_AMOUNT, "credits": TOPUP_MILLI / 1000, "payment_url": payment_url}


@router.get("/topup/{provider_order_id}/status")
async def topup_status(provider_order_id: str, user: dict = Depends(get_current_user)):
    db = get_db()
    topup = await db.ai_credit_topups.find_one({"provider_order_id": provider_order_id, "user_id": user["id"]})
    if not topup:
        raise HTTPException(status_code=404, detail="Top-up not found.")
    if topup.get("status") == "credited":
        return {"status": "success", "credits_added": TOPUP_MILLI / 1000}
    if not _payments_enabled():
        raise HTTPException(status_code=503, detail="Payment verification is currently disabled.")
    provider = await _zap_post("/order-status", {"zap_key": _zap_key(), "order_id": provider_order_id})
    if str(provider.get("status") or "").strip().lower() != "success":
        state = str(provider.get("status") or "pending").strip().lower()
        if state == "failed":
            await db.ai_credit_topups.update_one(
                {"_id": topup["_id"], "user_id": user["id"], "status": "pending"},
                {"$set": {"status": "failed", "updated_at": _now()}},
            )
            return {"status": "failed"}
        return {"status": "pending"}
    if str(provider.get("order_id") or "").strip() != provider_order_id:
        raise HTTPException(status_code=409, detail="Payment reference mismatch.")
    try:
        amount = round(float(provider.get("amount")), 2)
    except (TypeError, ValueError):
        raise HTTPException(status_code=409, detail="Payment amount could not be verified.")
    if amount != TOPUP_AMOUNT or str(provider.get("environment") or "").strip().lower() not in {"cashier", "zappay"}:
        raise HTTPException(status_code=409, detail="Payment amount or live payment environment does not match.")
    txn_id = str(provider.get("txn_id") or "").strip()
    if not txn_id or txn_id.upper().startswith("DUMMY"):
        raise HTTPException(status_code=409, detail="The provider did not return a valid transaction reference.")
    # Credit the wallet and mark the top-up in one MongoDB transaction. This prevents
    # duplicate callbacks or concurrent status checks from adding the same purchase twice.
    await ensure_wallet(user["id"])
    client = get_client()
    async with await client.start_session() as session:
        async with session.start_transaction():
            claimed = await db.ai_credit_topups.find_one_and_update(
                {"_id": topup["_id"], "user_id": user["id"], "status": "pending"},
                {"$set": {"status": "crediting", "txn_id": txn_id, "verified_at": _now()}},
                return_document=ReturnDocument.AFTER, session=session,
            )
            if claimed:
                duplicate = await db.ai_credit_topups.find_one(
                    {"txn_id": txn_id, "_id": {"$ne": topup["_id"]}}, session=session
                )
                service_payment_duplicate = await db.payments.find_one({"txn_id": txn_id}, session=session)
                if duplicate or service_payment_duplicate:
                    raise HTTPException(status_code=409, detail="This payment transaction was already used.")
                await db.ai_credit_wallets.update_one(
                    {"user_id": user["id"]},
                    {"$inc": {"balance_milli": TOPUP_MILLI}, "$set": {"updated_at": _now()}},
                    session=session,
                )
                await db.ai_credit_ledger.insert_one({
                    "operation_id": "topup:" + txn_id, "user_id": user["id"],
                    "delta_milli": TOPUP_MILLI, "status": "topup",
                    "description": "AI credit top-up (₹119)", "created_at": _now(),
                }, session=session)
                await db.ai_credit_topups.update_one(
                    {"_id": topup["_id"], "user_id": user["id"], "status": "crediting"},
                    {"$set": {"status": "credited", "credited_at": _now()}}, session=session,
                )
    latest = await db.ai_credit_topups.find_one({"_id": topup["_id"], "user_id": user["id"]})
    return {"status": "success" if latest.get("status") == "credited" else "pending",
            "credits_added": TOPUP_MILLI / 1000 if latest.get("status") == "credited" else 0}


@router.get("/config")
async def credit_config(user: dict = Depends(get_current_user)):
    if _admin(user):
        return {"is_admin": True, "unlimited": True}
    balance = await get_balance_milli(user["id"])
    return {"is_admin": False, "unlimited": False, "balance": round(balance / 1000, 3),
            "payments_enabled": _payments_enabled()}
