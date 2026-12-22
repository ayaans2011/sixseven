"""Account-scoped AI credit wallet and verified ZapUPI top-ups.

Customer payment endpoints are disabled by default. Enable AI_CREDIT_PAYMENTS_ENABLED
only after the account owner/guardian has approved the merchant account, pricing and live
payment terms. Credits are integer milli-credits to avoid floating-point rounding.
"""
import logging
import os
import secrets
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from database import get_client, get_db
from security import get_current_user, audit_log

router = APIRouter(prefix="/api/ai/credits", tags=["ai-credits"])
logger = logging.getLogger("zeroaxis.ai_credits")

WELCOME_MILLI = 5_000
TOKEN_EQUIVALENTS_PER_RUPEE = 1
CREDIT_SCHEMA_VERSION = 2
LEGACY_CREDITS_PER_RUPEE = 8_000
BONUS_THRESHOLD_INR = Decimal('500')
BONUS_RATE = Decimal('0.10')
MIN_TOPUP_INR = Decimal('10')
MAX_TOPUP_INR = Decimal('50000')
ZAPUPI_API_BASE = "https://pay.zapupi.com/api"


class TopupRequest(BaseModel):
    amount_inr: Decimal = Field(ge=10, le=50000, max_digits=7, decimal_places=2)


def _topup_credits_milli(amount: Decimal, offer: dict | None = None) -> int:
    settings = offer or {}
    threshold = Decimal(str(settings.get("threshold_inr", BONUS_THRESHOLD_INR)))
    rate = Decimal(str(settings.get("bonus_percent", BONUS_RATE * 100))) / Decimal(100)
    enabled = settings.get("enabled", True)
    base = amount * TOKEN_EQUIVALENTS_PER_RUPEE * 1000
    bonus = (base * rate) if enabled and amount > threshold else Decimal(0)
    return int((base + bonus).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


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
                "credit_schema_version": CREDIT_SCHEMA_VERSION,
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
    wallet = await db.ai_credit_wallets.find_one({"user_id": user_id})
    if wallet and int(wallet.get("credit_schema_version", 1)) < CREDIT_SCHEMA_VERSION:
        # Convert legacy balances (8,000 old credits = ₹1) without losing
        # stored value. Replace the old welcome grant with the new ₹5 grant.
        client = get_client()
        async with await client.start_session() as session:
            async with session.start_transaction():
                current = await db.ai_credit_wallets.find_one({"user_id": user_id}, session=session)
                if current and int(current.get("credit_schema_version", 1)) < CREDIT_SCHEMA_VERSION:
                    old_balance = int(current.get("balance_milli", 0) or 0)
                    welcome_delta = WELCOME_MILLI if current.get("welcome_granted") else 0
                    converted = int((Decimal(old_balance) / Decimal(LEGACY_CREDITS_PER_RUPEE)
                                     + Decimal(welcome_delta)
                                     - (Decimal(50_000) / Decimal(LEGACY_CREDITS_PER_RUPEE)
                                        if welcome_delta else Decimal(0))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                    legacy_rows = await db.ai_credit_ledger.find(
                        {"user_id": user_id}, {"_id": 1, "delta_milli": 1, "status": 1}, session=session
                    ).to_list(length=None)
                    for row in legacy_rows:
                        if row.get("status") == "welcome":
                            new_delta = WELCOME_MILLI
                        else:
                            new_delta = int((Decimal(int(row.get("delta_milli", 0) or 0))
                                             / Decimal(LEGACY_CREDITS_PER_RUPEE)).quantize(
                                                 Decimal("1"), rounding=ROUND_HALF_UP))
                        await db.ai_credit_ledger.update_one(
                            {"_id": row["_id"]}, {"$set": {"delta_milli": new_delta}}, session=session
                        )
                    pending_rows = await db.ai_credit_topups.find(
                        {"user_id": user_id, "status": "pending"}, {"_id": 1, "credits_milli": 1}, session=session
                    ).to_list(length=None)
                    for row in pending_rows:
                        converted_topup = int((Decimal(int(row.get("credits_milli", 0) or 0))
                                               / Decimal(LEGACY_CREDITS_PER_RUPEE)).quantize(
                                                   Decimal("1"), rounding=ROUND_HALF_UP))
                        await db.ai_credit_topups.update_one(
                            {"_id": row["_id"]}, {"$set": {"credits_milli": converted_topup}}, session=session
                        )
                    await db.ai_credit_wallets.update_one(
                        {"user_id": user_id, "$or": [{"credit_schema_version": {"$lt": CREDIT_SCHEMA_VERSION}}, {"credit_schema_version": {"$exists": False} }]},
                        {"$set": {"balance_milli": max(0, converted),
                                  "credit_schema_version": CREDIT_SCHEMA_VERSION,
                                  "updated_at": _now()}}, session=session
                    )
        wallet = await db.ai_credit_wallets.find_one({"user_id": user_id})
    return wallet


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
                    latest_wallet = await db.ai_credit_wallets.find_one({"user_id": user_id}, {"balance_milli": 1}, session=session)
                    available_milli = int((latest_wallet or {}).get("balance_milli", 0) or 0)
                    required = milli / 1000
                    available = available_milli / 1000
                    raise HTTPException(
                        status_code=402,
                        detail=(f"This task needs ₹{required:.2f}, but your wallet has ₹{available:.2f}. "
                                "Your remaining credits are safe. Choose a smaller task or top up your wallet."),
                    )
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


async def record_ai_usage(user_id: str, operation_id: str, operation: str, provider: str, model: str, usage: dict, project_id: str | None = None):
    """Persist provider-reported token usage and a configurable estimated provider cost."""
    db = get_db()
    input_tokens = max(0, int(usage.get("input_tokens", 0) or 0))
    output_tokens = max(0, int(usage.get("output_tokens", 0) or 0))
    total_tokens = max(0, int(usage.get("total_tokens", 0) or 0)) or input_tokens + output_tokens
    if total_tokens <= 0:
        await db.ai_provider_usage.update_one(
            {"operation_id": operation_id},
            {"$setOnInsert": {"operation_id": operation_id, "user_id": user_id,
             "operation": operation, "provider": provider, "model": model,
             "input_tokens": input_tokens, "output_tokens": output_tokens,
             "total_tokens": 0, "cost_status": "usage_metadata_missing", "created_at": _now()}},
            upsert=True,
        )
        return
    # Prefer AICredits' official live model catalogue: input and output INR rates differ.
    catalog_row = await db.ai_credit_model_catalog.find_one({"key": "latest"}, {"_id": 0})
    if not catalog_row:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                catalog_response = await client.get("https://api.aicredits.in/api/models")
                catalog_response.raise_for_status()
                catalog_payload = catalog_response.json()
            catalog_models_fresh = []
            for item in catalog_payload.get("data", []) if isinstance(catalog_payload, dict) else []:
                if not isinstance(item, dict):
                    continue
                catalog_models_fresh.append({
                    "id": item.get("id"),
                    "input_cost_per_token_inr": item.get("input_cost_per_token_inr"),
                    "output_cost_per_token_inr": item.get("output_cost_per_token_inr"),
                })
            if catalog_models_fresh:
                catalog_row = {"models": catalog_models_fresh}
                await db.ai_credit_model_catalog.update_one(
                    {"key": "latest"}, {"$set": {"key": "latest", **catalog_row, "fetched_at": _now()}}, upsert=True
                )
        except Exception:
            logger.warning("AICredits model catalogue refresh failed; using configured fallback rate")
    catalog_models = catalog_row.get("models", []) if catalog_row else []
    model_row = next((item for item in catalog_models if item.get("id") == model), None)
    cost_ex = Decimal("0")
    gst = Decimal("0")
    cost_status = "official_catalog_rate_estimate"
    if model_row and model_row.get("input_cost_per_token_inr") is not None and model_row.get("output_cost_per_token_inr") is not None:
        input_rate = Decimal(str(model_row["input_cost_per_token_inr"]))
        output_rate = Decimal(str(model_row["output_cost_per_token_inr"]))
        cost_ex = (Decimal(input_tokens) * input_rate + Decimal(output_tokens) * output_rate).quantize(Decimal("0.000001"))
        # AICredits catalog rates are already expressed as the INR request charge; do not add GST again.
    else:
        # Backward-compatible fallback is clearly marked as a blended estimate.
        rate = Decimal(os.environ.get("AI_PROVIDER_COST_PER_MILLION_INR", "80.05"))
        gst_rate = Decimal(os.environ.get("AI_PROVIDER_GST_RATE", "18"))
        cost_ex = (Decimal(total_tokens) * rate / Decimal(1_000_000)).quantize(Decimal("0.000001"))
        gst = (cost_ex * gst_rate / Decimal(100)).quantize(Decimal("0.000001"))
        cost_status = "estimated_from_configured_blended_rate_catalog_unavailable"
    await db.ai_provider_usage.update_one(
        {"operation_id": operation_id},
        {"$setOnInsert": {
            "operation_id": operation_id, "user_id": user_id, "project_id": project_id,
            "operation": operation, "provider": provider, "model": model,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "total_tokens": total_tokens, "cost_ex_gst_inr": float(cost_ex),
            "gst_inr": float(gst), "cost_inc_gst_inr": float(cost_ex + gst),
            "cost_status": cost_status, "created_at": _now(),
        }},
        upsert=True,
    )


def _payments_enabled():
    return os.environ.get("AI_CREDIT_PAYMENTS_ENABLED", "").strip().lower() in {"1", "true", "yes"}


@router.get("/wallet")
async def wallet(user: dict = Depends(get_current_user)):
    if _admin(user):
        return {"is_admin": True, "unlimited": True, "balance": None, "welcome_credits": 0}
    balance = await get_balance_milli(user["id"])
    offer_row = await get_db().ai_credit_settings.find_one({"key": "topup_offer"}, {"_id": 0})
    offer = offer_row.get("value", {}) if offer_row else {}
    return {"is_admin": False, "unlimited": False, "balance": round(balance / 1000, 3),
            "welcome_credits": 5, "token_equivalents_per_rupee": TOKEN_EQUIVALENTS_PER_RUPEE,
            "bonus_threshold_inr": float(offer.get("threshold_inr", BONUS_THRESHOLD_INR)),
            "bonus_rate_percent": float(offer.get("bonus_percent", 10)),
            "bonus_enabled": bool(offer.get("enabled", True)),
            "minimum_topup_inr": float(offer.get("minimum_topup_inr", MIN_TOPUP_INR)),
            "maximum_topup_inr": float(offer.get("maximum_topup_inr", MAX_TOPUP_INR)),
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
async def create_topup(data: TopupRequest, user: dict = Depends(get_current_user)):
    if _admin(user):
        raise HTTPException(status_code=400, detail="Admin testing accounts do not need customer credit top-ups.")
    if not _payments_enabled():
        raise HTTPException(status_code=503, detail="Credit purchases are not enabled yet. The account owner must complete payment setup and approval.")
    amount = data.amount_inr.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    offer_row = await db.ai_credit_settings.find_one({"key": "topup_offer"}, {"_id": 0})
    offer = offer_row.get("value", {}) if offer_row else {}
    min_amount = Decimal(str(offer.get("minimum_topup_inr", MIN_TOPUP_INR)))
    max_amount = Decimal(str(offer.get("maximum_topup_inr", MAX_TOPUP_INR)))
    if amount < min_amount or amount > max_amount:
        raise HTTPException(status_code=400, detail=f"Top-up amount must be between ₹{min_amount} and ₹{max_amount}.")
    credits_milli = _topup_credits_milli(amount, offer)
    db = get_db()
    await ensure_wallet(user["id"])
    # Reuse only a checkout for the exact same amount. A pending ₹100 order
    # must never be returned after the customer changes the form to ₹500.
    pending = await db.ai_credit_topups.find_one({
        "user_id": user["id"], "status": "pending",
        "amount": float(amount), "payment_url": {"$exists": True, "$ne": ""},
    }, sort=[("created_at", -1)])
    if pending:
        return {"order_id": pending["provider_order_id"], "amount": pending["amount"],
                "credits": pending["credits_milli"] / 1000, "payment_url": pending["payment_url"]}
    provider_order_id = "ZXC" + secrets.token_hex(12).upper()
    webhook_url = os.environ.get("ZAPUPI_WEBHOOK_URL", "").strip()
    payload = {"zap_key": _zap_key(), "order_id": provider_order_id, "amount": f"{amount:.2f}",
               "remark": "ZEROAXIS AI credit top-up"}
    if webhook_url.startswith("https://"):
        payload["webhook_url"] = webhook_url
    provider = await _zap_post("/create-order", payload)
    payment_url = str(provider.get("payment_url") or "").strip()
    if str(provider.get("order_id") or provider_order_id) != provider_order_id or not payment_url.startswith("https://"):
        raise HTTPException(status_code=502, detail="The payment provider returned invalid checkout details.")
    await db.ai_credit_topups.insert_one({
        "user_id": user["id"], "provider": "zapupi", "provider_order_id": provider_order_id,
        "amount": float(amount), "credits_milli": credits_milli, "status": "pending",
        "payment_url": payment_url, "created_at": _now(),
    })
    await audit_log("ai_credit_topup_created", user["id"], user.get("email"), "ai_credit_topup", provider_order_id)
    return {"order_id": provider_order_id, "amount": float(amount), "credits": credits_milli / 1000, "payment_url": payment_url}


async def verify_and_credit_topup(provider_order_id: str):
    """Verify a ZapUPI payment and credit its AI wallet once; shared by status and webhook."""
    db = get_db()
    topup = await db.ai_credit_topups.find_one({
        "provider": "zapupi", "provider_order_id": provider_order_id
    })
    if not topup:
        return {"status": "unknown"}
    if topup.get("status") == "credited":
        return {"status": "success", "credits_added": int(topup["credits_milli"]) / 1000}

    provider = await _zap_post("/order-status", {
        "zap_key": _zap_key(), "order_id": provider_order_id
    })
    state = str(provider.get("status") or "").strip().lower()
    if state != "success":
        if state == "failed":
            await db.ai_credit_topups.update_one(
                {"_id": topup["_id"], "status": "pending"},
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
    if amount != round(float(topup["amount"]), 2):
        raise HTTPException(status_code=409, detail="Payment amount does not match the top-up.")
    if str(provider.get("environment") or "").strip().lower() not in {"cashier", "zappay"}:
        raise HTTPException(status_code=409, detail="Only verified live payments can receive credits.")
    txn_id = str(provider.get("txn_id") or "").strip()
    if not txn_id or txn_id.upper().startswith("DUMMY"):
        raise HTTPException(status_code=409, detail="The provider did not return a valid transaction reference.")

    await ensure_wallet(topup["user_id"])
    client = get_client()
    async with await client.start_session() as session:
        async with session.start_transaction():
            claimed = await db.ai_credit_topups.find_one_and_update(
                {"_id": topup["_id"], "status": "pending"},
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
                    {"user_id": topup["user_id"]},
                    {"$inc": {"balance_milli": int(topup["credits_milli"])}, "$set": {"updated_at": _now()}},
                    session=session,
                )
                await db.ai_credit_ledger.insert_one({
                    "operation_id": "topup:" + txn_id, "user_id": topup["user_id"],
                    "delta_milli": int(topup["credits_milli"]), "status": "topup",
                    "description": f"AI credit top-up (₹{topup['amount']:.2f})", "created_at": _now(),
                }, session=session)
                await db.ai_credit_topups.update_one(
                    {"_id": topup["_id"], "status": "crediting"},
                    {"$set": {"status": "credited", "credited_at": _now()}}, session=session,
                )

    latest = await db.ai_credit_topups.find_one({"_id": topup["_id"]})
    if latest and latest.get("status") == "credited":
        return {"status": "success", "credits_added": int(topup["credits_milli"]) / 1000}
    return {"status": "pending", "credits_added": 0}


@router.get("/topup/{provider_order_id}/status")
async def topup_status(provider_order_id: str, user: dict = Depends(get_current_user)):
    db = get_db()
    topup = await db.ai_credit_topups.find_one({
        "provider_order_id": provider_order_id, "user_id": user["id"]
    })
    if not topup:
        raise HTTPException(status_code=404, detail="Top-up not found.")
    if topup.get("status") == "credited":
        return {"status": "success", "credits_added": topup["credits_milli"] / 1000}
    if not _payments_enabled():
        raise HTTPException(status_code=503, detail="Payment verification is currently disabled.")
    return await verify_and_credit_topup(provider_order_id)




@router.get("/admin/overview")
async def admin_ai_overview(user: dict = Depends(get_current_user)):
    """Restricted AI billing, usage and generated-project overview for admins."""
    if not _admin(user):
        raise HTTPException(status_code=403, detail="Administrator access required.")

    db = get_db()
    topups = await db.ai_credit_topups.find(
        {}, {"_id": 0, "user_id": 1, "provider_order_id": 1, "amount": 1,
             "status": 1, "created_at": 1, "credited_at": 1, "txn_id": 1}
    ).sort("created_at", -1).limit(500).to_list(500)
    ledger = await db.ai_credit_ledger.find(
        {"status": {"$in": ["charged", "refunded", "topup"]}},
        {"_id": 0, "user_id": 1, "delta_milli": 1, "status": 1,
         "description": 1, "created_at": 1}
    ).sort("created_at", -1).limit(1000).to_list(1000)
    projects = await db.ai_projects.find(
        {}, {"_id": 1, "user_id": 1, "title": 1, "prompt": 1,
             "project_type": 1, "files": 1, "html": 1, "created_at": 1,
             "updated_at": 1}
    ).sort("created_at", -1).limit(200).to_list(200)
    usage_rows = await db.ai_provider_usage.find(
        {}, {"_id": 0, "user_id": 1, "project_id": 1, "operation": 1,
             "provider": 1, "model": 1, "input_tokens": 1, "output_tokens": 1,
             "total_tokens": 1, "cost_ex_gst_inr": 1, "gst_inr": 1,
             "cost_inc_gst_inr": 1, "cost_status": 1, "created_at": 1}
    ).sort("created_at", -1).limit(1000).to_list(1000)
    preview_rows = await db.ai_daytona_preview_runs.find(
        {}, {"_id": 0, "user_id": 1, "project_id": 1, "sandbox_id": 1,
             "created_at": 1, "lifetime_seconds": 1, "estimated_cost_inr": 1,
             "cost_status": 1, "preview_credit_charge_milli": 1}
    ).sort("created_at", -1).limit(1000).to_list(1000)
    wallets = await db.ai_credit_wallets.find(
        {}, {"_id": 0, "balance_milli": 1}
    ).to_list(10000)

    credited = [item for item in topups if item.get("status") == "credited"]
    revenue_inr = round(sum(float(item.get("amount", 0) or 0) for item in credited), 2)
    charged_milli = sum(abs(int(item.get("delta_milli", 0) or 0))
                        for item in ledger if item.get("status") == "charged")
    refunded_milli = sum(int(item.get("delta_milli", 0) or 0)
                         for item in ledger if item.get("status") == "refunded")
    metered = [item for item in usage_rows if item.get("total_tokens", 0) > 0]
    usage_missing = sum(1 for item in usage_rows if not item.get("total_tokens"))
    total_tokens = sum(int(item.get("total_tokens", 0) or 0) for item in metered)
    provider_cost = round(sum(float(item.get("cost_inc_gst_inr", 0) or 0) for item in metered), 4)
    metered_previews = [item for item in preview_rows if item.get("estimated_cost_inr") is not None]
    preview_cost = round(sum(float(item.get("estimated_cost_inr", 0) or 0) for item in metered_previews), 4)
    preview_cost_missing = sum(1 for item in preview_rows if item.get("estimated_cost_inr") is None)
    try:
        fixed_monthly_cost = max(0.0, float(os.environ.get("ZEROAXIS_FIXED_MONTHLY_COST_INR", "0") or 0))
    except (TypeError, ValueError):
        fixed_monthly_cost = 0.0
    known_costs = round(provider_cost + preview_cost, 4)
    gross_margin_estimate = round(revenue_inr - known_costs, 2) if metered and usage_missing == 0 and preview_cost_missing == 0 else None
    outstanding_credits = sum(max(0, int(item.get("balance_milli", 0) or 0)) for item in wallets)
    outstanding_credit_face_value = round((outstanding_credits / 1000) / TOKEN_EQUIVALENTS_PER_RUPEE, 2)
    project_rows = []
    for project in projects:
        files = project.get("files") if isinstance(project.get("files"), dict) else {}
        prompt = str(project.get("prompt") or "")
        project_rows.append({
            "id": str(project["_id"]),
            "user_id": project.get("user_id"),
            "title": str(project.get("title") or "Untitled project")[:120],
            "project_type": project.get("project_type", "html"),
            "prompt_summary": prompt[:240],
            "file_count": len(files) if files else (1 if project.get("html") else 0),
            "created_at": project.get("created_at"),
            "updated_at": project.get("updated_at"),
        })

    return {
        "financials": {
            "verified_topup_revenue_inr": revenue_inr,
            "verified_topup_count": len(credited),
            "pending_topup_count": sum(1 for item in topups if item.get("status") == "pending"),
            "failed_topup_count": sum(1 for item in topups if item.get("status") == "failed"),
            "credits_charged": round(charged_milli / 1000, 3),
            "credits_refunded": round(refunded_milli / 1000, 3),
            "provider_cost_estimate_inr": provider_cost if metered else None,
            "preview_cost_estimate_inr": preview_cost if metered_previews else None,
            "preview_cost_missing_rate_count": preview_cost_missing,
            "known_variable_costs_inr": known_costs if metered or metered_previews else None,
            "configured_fixed_monthly_overhead_inr": fixed_monthly_cost,
            "outstanding_customer_credits": round(outstanding_credits / 1000, 3),
            "outstanding_credit_face_value_estimate_inr": outstanding_credit_face_value,
            "gross_margin_estimate_inr": gross_margin_estimate,
            "profit_status": "partial_estimate_excludes_unconfigured_or_unmetered_costs" if gross_margin_estimate is not None else "unavailable_until_all_recorded_usage_has_cost_data",
        },
        "usage": {
            "recorded_operations": len(usage_rows),
            "metered_operations": len(metered),
            "usage_metadata_missing": usage_missing,
            "input_tokens": sum(int(item.get("input_tokens", 0) or 0) for item in metered),
            "output_tokens": sum(int(item.get("output_tokens", 0) or 0) for item in metered),
            "total_tokens": total_tokens,
            "provider_cost_estimate_inr": provider_cost if metered else None,
            "cost_method": "Configured blended per-million-token rate plus configured GST; not provider invoice reconciliation.",
            "preview_operations": len(preview_rows),
            "preview_cost_estimated_operations": len(metered_previews),
            "preview_cost_missing_rate_operations": preview_cost_missing,
            "preview_cost_method": "Configured AI_PREVIEW_COST_PER_HOUR_INR multiplied by the sandbox lifetime reserved at creation; not a Daytona invoice.",
        },
        "provider_usage": usage_rows,
        "preview_usage": preview_rows,
        "payments": [{
            "customer_id": item.get("user_id"),
            "order_id": item.get("provider_order_id"),
            "amount_inr": item.get("amount"),
            "status": item.get("status"),
            "transaction_reference": item.get("txn_id"),
            "created_at": item.get("created_at"),
            "credited_at": item.get("credited_at"),
        } for item in topups],
        "generated_projects": project_rows,
        "recent_credit_activity": ledger,
    }


@router.get("/config")
async def credit_config(user: dict = Depends(get_current_user)):
    if _admin(user):
        return {"is_admin": True, "unlimited": True}
    balance = await get_balance_milli(user["id"])
    return {"is_admin": False, "unlimited": False, "balance": round(balance / 1000, 3),
            "payments_enabled": _payments_enabled()}
