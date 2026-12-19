"""Admin controls and AICredits observability ingestion.

Secrets are configured in Render environment variables; no provider credentials are
stored in source. OTLP ingestion intentionally stores billing metadata only.
"""
import hmac
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from database import get_client, get_db
from security import get_current_user, audit_log

router = APIRouter(prefix="/api/ai/admin", tags=["ai-admin"])
INR_PER_RUPEE_CREDIT = Decimal("8000")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _require_admin(user):
    if not isinstance(user, dict) or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")


def _offer_defaults():
    return {"threshold_inr": 500.0, "bonus_percent": 10.0, "enabled": True,
            "minimum_topup_inr": 10.0, "maximum_topup_inr": 50000.0,
            "updated_at": None, "updated_by": None}


class WalletAdjustment(BaseModel):
    customer_id: str = Field(min_length=1, max_length=128)
    action: str = Field(pattern="^(add|deduct)$")
    credits: Decimal = Field(gt=0, le=100000000, max_digits=12, decimal_places=3)
    reason: str = Field(min_length=5, max_length=240)
    reference: str | None = Field(default=None, max_length=100)


class OfferSettings(BaseModel):
    threshold_inr: Decimal = Field(ge=0, le=50000, max_digits=8, decimal_places=2)
    bonus_percent: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    enabled: bool = True
    minimum_topup_inr: Decimal = Field(ge=10, le=50000, max_digits=8, decimal_places=2)
    maximum_topup_inr: Decimal = Field(ge=10, le=50000, max_digits=8, decimal_places=2)


@router.get("/customers")
async def list_ai_customers(q: str = "", user: dict = Depends(get_current_user)):
    _require_admin(user)
    db = get_db()
    query = {"role": {"$ne": "admin"}}
    if q.strip():
        term = q.strip()[:100]
        query["$or"] = [{"email": {"$regex": term, "$options": "i"}},
                        {"name": {"$regex": term, "$options": "i"}},
                        {"_id": term}]
    customers = await db.users.find(query, {"password_hash": 0, "reset_token": 0}).sort("created_at", -1).limit(100).to_list(100)
    ids = [str(x["_id"]) for x in customers]
    wallets = await db.ai_credit_wallets.find({"user_id": {"$in": ids}}).to_list(100)
    wallet_map = {x["user_id"]: x for x in wallets}
    topups = await db.ai_credit_topups.aggregate([
        {"$match": {"user_id": {"$in": ids}}},
        {"$group": {"_id": "$user_id", "paid_inr": {"$sum": {"$cond": [{"$eq": ["$status", "credited"]}, "$amount", 0]}},
                    "payments": {"$sum": 1}}}
    ]).to_list(100)
    paid_map = {x["_id"]: x for x in topups}
    return [{"id": str(x["_id"]), "name": x.get("name", ""), "email": x.get("email", ""),
             "phone": x.get("phone", ""), "created_at": x.get("created_at"),
             "wallet_balance": round(int(wallet_map.get(str(x["_id"]), {}).get("balance_milli", 0))/1000, 3),
             "paid_inr": round(float(paid_map.get(str(x["_id"]), {}).get("paid_inr", 0) or 0), 2),
             "payment_count": int(paid_map.get(str(x["_id"]), {}).get("payments", 0))}
            for x in customers]


@router.get("/customers/{customer_id}")
async def get_ai_customer(customer_id: str, user: dict = Depends(get_current_user)):
    _require_admin(user)
    db = get_db()
    customer = await db.users.find_one({"_id": __import__("bson").ObjectId(customer_id), "role": {"$ne": "admin"}},
                                       {"password_hash": 0, "reset_token": 0})
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found.")
    uid = str(customer["_id"])
    wallet = await db.ai_credit_wallets.find_one({"user_id": uid}) or {"balance_milli": 0}
    ledger = await db.ai_credit_ledger.find({"user_id": uid}, {"_id": 0, "operation_id": 0}).sort("created_at", -1).limit(200).to_list(200)
    payments = await db.ai_credit_topups.find({"user_id": uid}, {"_id": 0, "payment_url": 0}).sort("created_at", -1).limit(100).to_list(100)
    usage = await db.ai_provider_usage.find({"user_id": uid}, {"_id": 0}).sort("created_at", -1).limit(100).to_list(100)
    return {"customer": {"id": uid, "name": customer.get("name"), "email": customer.get("email"),
                         "phone": customer.get("phone"), "created_at": customer.get("created_at")},
            "wallet_balance": round(int(wallet.get("balance_milli", 0))/1000, 3),
            "ledger": ledger, "payments": payments, "usage": usage}


@router.post("/wallet/adjust")
async def adjust_ai_wallet(data: WalletAdjustment, user: dict = Depends(get_current_user)):
    _require_admin(user)
    from bson import ObjectId
    db = get_db()
    try:
        oid = ObjectId(data.customer_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid customer ID.")
    customer = await db.users.find_one({"_id": oid, "role": {"$ne": "admin"}})
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found.")
    milli = int((data.credits * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    delta = milli if data.action == "add" else -milli
    operation_id = "admin-adjust:" + uuid.uuid4().hex
    await db.ai_credit_wallets.update_one(
        {"user_id": data.customer_id}, {"$setOnInsert": {"user_id": data.customer_id, "balance_milli": 0,
         "created_at": _now()}, "$set": {"updated_at": _now()}}, upsert=True)
    client = get_client()
    async with await client.start_session() as session:
        async with session.start_transaction():
            changed = await db.ai_credit_wallets.update_one(
                {"user_id": data.customer_id, **({"balance_milli": {"$gte": milli}} if delta < 0 else {})},
                {"$inc": {"balance_milli": delta}, "$set": {"updated_at": _now()}}, session=session)
            if not changed.modified_count:
                raise HTTPException(status_code=409, detail="Insufficient wallet balance for this deduction.")
            await db.ai_credit_ledger.insert_one({"operation_id": operation_id, "user_id": data.customer_id,
                "delta_milli": delta, "status": "admin_adjustment", "description": data.reason,
                "reference": data.reference, "admin_id": user["id"], "admin_email": user.get("email"),
                "created_at": _now()}, session=session)
    await audit_log("ai_credit_wallet_adjusted", user["id"], user.get("email"),
                    "ai_credit_wallet", data.customer_id)
    wallet = await db.ai_credit_wallets.find_one({"user_id": data.customer_id})
    return {"success": True, "balance": round(int(wallet.get("balance_milli", 0))/1000, 3),
            "adjusted_credits": round(milli/1000, 3), "action": data.action}


@router.get("/offers")
async def get_ai_offer(user: dict = Depends(get_current_user)):
    _require_admin(user)
    item = await get_db().ai_credit_settings.find_one({"key": "topup_offer"}, {"_id": 0})
    return item.get("value", _offer_defaults()) if item else _offer_defaults()


@router.put("/offers")
async def update_ai_offer(data: OfferSettings, user: dict = Depends(get_current_user)):
    _require_admin(user)
    if data.minimum_topup_inr > data.maximum_topup_inr:
        raise HTTPException(status_code=400, detail="Minimum top-up cannot exceed maximum top-up.")
    value = {"threshold_inr": float(data.threshold_inr), "bonus_percent": float(data.bonus_percent),
             "enabled": data.enabled, "minimum_topup_inr": float(data.minimum_topup_inr),
             "maximum_topup_inr": float(data.maximum_topup_inr), "updated_at": _now(),
             "updated_by": user.get("email")}
    await get_db().ai_credit_settings.update_one({"key": "topup_offer"},
        {"$set": {"value": value}}, upsert=True)
    await audit_log("ai_credit_offer_updated", user["id"], user.get("email"), "ai_credit_settings", "topup_offer")
    return value


@router.get("/payments")
async def list_ai_payments(user: dict = Depends(get_current_user)):
    _require_admin(user)
    db = get_db()
    rows = await db.ai_credit_topups.find({}, {"_id": 0, "payment_url": 0}).sort("created_at", -1).limit(500).to_list(500)
    ids = list({r.get("user_id") for r in rows if r.get("user_id")})
    from bson import ObjectId
    valid_ids = []
    for value in ids:
        try: valid_ids.append(ObjectId(value))
        except Exception: pass
    users = await db.users.find({"_id": {"$in": valid_ids}}, {"name": 1, "email": 1}).to_list(500)
    user_map = {str(x["_id"]): x for x in users}
    return [{**r, "customer_name": user_map.get(r.get("user_id"), {}).get("name", ""),
             "customer_email": user_map.get(r.get("user_id"), {}).get("email", "")} for r in rows]


@router.get("/model-catalog")
async def aicredits_model_catalog(user: dict = Depends(get_current_user)):
    _require_admin(user)
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.get("https://api.aicredits.in/api/models")
            response.raise_for_status()
            payload = response.json()
    except Exception:
        cached = await get_db().ai_credit_model_catalog.find_one({"key": "latest"}, {"_id": 0})
        if cached:
            return {**cached, "stale": True}
        raise HTTPException(status_code=502, detail="Could not retrieve the official AICredits model catalogue.")
    models = payload.get("data", []) if isinstance(payload, dict) else []
    normalized = []
    for m in models:
        if not isinstance(m, dict): continue
        normalized.append({"id": m.get("id"), "name": m.get("name") or m.get("id"),
            "input_cost_per_token_inr": m.get("input_cost_per_token_inr"),
            "output_cost_per_token_inr": m.get("output_cost_per_token_inr"),
            "input_per_million_inr": round(float(m["input_cost_per_token_inr"])*1_000_000, 6) if m.get("input_cost_per_token_inr") is not None else None,
            "output_per_million_inr": round(float(m["output_cost_per_token_inr"])*1_000_000, 6) if m.get("output_cost_per_token_inr") is not None else None})
    result = {"models": normalized, "source": "AICredits public model catalogue", "fetched_at": _now(), "stale": False}
    await get_db().ai_credit_model_catalog.update_one({"key": "latest"}, {"$set": {"key": "latest", **result}}, upsert=True)
    return result


def _otlp_value(value):
    if not isinstance(value, dict): return value
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value: return value[key]
    if "value" in value: return _otlp_value(value["value"])
    return None


def _span_attributes(span):
    attrs = {}
    for item in span.get("attributes", []) if isinstance(span, dict) else []:
        if not isinstance(item, dict): continue
        key = str(item.get("key", "")).lower()
        if any(term in key for term in ("cost", "token", "model", "request", "provider", "status", "latency", "duration")):
            attrs[key[:100]] = _otlp_value(item.get("value"))
    return attrs


@router.get("/observability")
async def get_aicredits_observability(user: dict = Depends(get_current_user)):
    _require_admin(user)
    db = get_db()
    alerts = await db.ai_credits_alerts.find({}, {"_id": 0}).sort("received_at", -1).limit(100).to_list(100)
    spans = await db.ai_credits_otel_spans.find({}, {"_id": 0, "span_key": 0, "trace_id": 0}).sort("received_at", -1).limit(200).to_list(200)
    all_costs = []
    for span in spans:
        attrs = span.get("attributes", {})
        for key, value in attrs.items():
            if "cost" in key.lower() and "inr" in key.lower():
                try:
                    all_costs.append(float(value))
                except (TypeError, ValueError):
                    pass
                break
    return {"alerts": alerts, "spans": spans,
            "telemetry_cost_inr_recent_200": round(sum(all_costs), 6),
            "telemetry_cost_spans_with_inr": len(all_costs),
            "telemetry_cost_note": "Sum of AICredits OTLP span cost attributes where an INR cost field was supplied. This is a recent 200-span window, not lifetime billing."}


@router.post("/integrations/aicredits/otel/v1/traces")
async def ingest_aicredits_otel(request: Request, authorization: str | None = Header(default=None)):
    expected = os.environ.get("AICREDITS_OTEL_INGEST_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="OpenTelemetry ingestion is not configured.")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid telemetry token.")
    payload = await request.json()
    spans = []
    for resource in payload.get("resourceSpans", []) if isinstance(payload, dict) else []:
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                attrs = _span_attributes(span)
                if attrs:
                    spans.append({"trace_id": span.get("traceId"), "span_id": span.get("spanId"),
                        "name": str(span.get("name", "request"))[:160], "attributes": attrs,
                        "received_at": _now()})
    db = get_db()
    inserted = 0
    for span in spans[:500]:
        key = span.get("span_id") or uuid.uuid4().hex
        result = await db.ai_credits_otel_spans.update_one({"span_key": key},
            {"$setOnInsert": {"span_key": key, **span}}, upsert=True)
        inserted += int(bool(result.upserted_id))
    return {"accepted": len(spans[:500]), "inserted": inserted}


@router.post("/integrations/aicredits/alerts/{secret}")
async def ingest_aicredits_alert(secret: str, request: Request):
    expected = os.environ.get("AICREDITS_ALERT_WEBHOOK_SECRET", "").strip()
    if not expected or not hmac.compare_digest(secret, expected):
        raise HTTPException(status_code=404, detail="Not found.")
    payload = await request.json()
    safe = {}
    if isinstance(payload, dict):
        for key, value in payload.items():
            k = str(key).lower()
            if any(term in k for term in ("balance", "budget", "alert", "event", "key_name", "threshold", "time", "type")):
                safe[str(key)[:80]] = str(value)[:240]
    event_key = str(payload.get("event_id") or payload.get("id") or uuid.uuid4().hex) if isinstance(payload, dict) else uuid.uuid4().hex
    await get_db().ai_credits_alerts.update_one({"event_key": event_key},
        {"$setOnInsert": {"event_key": event_key, "payload": safe, "received_at": _now(),
                          "status": "new"}}, upsert=True)
    return {"received": True}
