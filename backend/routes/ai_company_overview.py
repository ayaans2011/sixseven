"""Company-wide AI customer and finance overview for administrators.

Figures are operational estimates, not audited accounts. AI top-ups are cash receipts;
unused customer wallet balances remain outstanding service obligations.
"""
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from database import get_db
from security import get_current_user

router = APIRouter(prefix="/api/ai/admin", tags=["ai-admin"])


def _admin(user):
    if not isinstance(user, dict) or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")


def _money(value):
    return round(float(value or 0), 4)


@router.get("/company-overview")
async def company_overview(user: dict = Depends(get_current_user)):
    _admin(user)
    db = get_db()
    now = datetime.now(timezone.utc)
    cutoff_iso = (now - timedelta(days=30)).isoformat()

    # Counts cover the complete collections, not the limited recent tables used by
    # the older AI analytics endpoint.
    total_customers = await db.users.count_documents({"role": {"$ne": "admin"}})
    total_accounts = await db.users.count_documents({})
    paying_pipeline = await db.ai_credit_topups.aggregate([
        {"$match": {"status": "credited"}},
        {"$group": {"_id": "$user_id", "paid": {"$sum": {"$ifNull": ["$amount", 0]}}}},
        {"$group": {"_id": None, "customers": {"$sum": 1}, "revenue": {"$sum": "$paid"}}},
    ]).to_list(1)
    paying_customers = int(paying_pipeline[0]["customers"]) if paying_pipeline else 0
    recent_paying_ids = await db.ai_credit_topups.distinct("user_id", {"status": "credited", "created_at": {"$gte": cutoff_iso}})
    recent_usage_ids = await db.ai_provider_usage.distinct("user_id", {"created_at": {"$gte": cutoff_iso}})
    active_customers_30d = len({str(x) for x in recent_paying_ids + recent_usage_ids if x})
    all_topups = await db.ai_credit_topups.aggregate([
        {"$group": {
            "_id": None,
            "verified_revenue": {"$sum": {"$cond": [{"$eq": ["$status", "credited"]}, {"$ifNull": ["$amount", 0]}, 0]}},
            "verified_count": {"$sum": {"$cond": [{"$eq": ["$status", "credited"]}, 1, 0]}},
            "pending_count": {"$sum": {"$cond": [{"$eq": ["$status", "pending"]}, 1, 0]}},
            "failed_count": {"$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}},
        }}
    ]).to_list(1)
    payments = all_topups[0] if all_topups else {}

    recent_topups = await db.ai_credit_topups.aggregate([
        {"$match": {"created_at": {"$gte": cutoff_iso}, "status": "credited"}},
        {"$group": {"_id": None, "revenue": {"$sum": {"$ifNull": ["$amount", 0]}}, "count": {"$sum": 1}}},
    ]).to_list(1)
    recent_usage = await db.ai_provider_usage.aggregate([
        {"$match": {"created_at": {"$gte": cutoff_iso}}},
        {"$group": {
            "_id": None, "operations": {"$sum": 1},
            "tokens": {"$sum": {"$ifNull": ["$total_tokens", 0]}},
            "cost": {"$sum": {"$ifNull": ["$cost_inc_gst_inr", 0]}},
            "missing_cost": {"$sum": {"$cond": [{"$eq": ["$cost_status", None]}, 1, 0]}},
        }}
    ]).to_list(1)
    all_usage = await db.ai_provider_usage.aggregate([
        {"$group": {
            "_id": None, "operations": {"$sum": 1},
            "input_tokens": {"$sum": {"$ifNull": ["$input_tokens", 0]}},
            "output_tokens": {"$sum": {"$ifNull": ["$output_tokens", 0]}},
            "tokens": {"$sum": {"$ifNull": ["$total_tokens", 0]}},
            "cost": {"$sum": {"$ifNull": ["$cost_inc_gst_inr", 0]}},
            "missing_cost": {"$sum": {"$cond": [{"$eq": ["$cost_status", None]}, 1, 0]}},
        }}
    ]).to_list(1)
    all_previews = await db.ai_daytona_preview_runs.aggregate([
        {"$group": {
            "_id": None, "runs": {"$sum": 1},
            "estimated_cost": {"$sum": {"$ifNull": ["$estimated_cost_inr", 0]}},
            "missing_rate": {"$sum": {"$cond": [{"$eq": ["$estimated_cost_inr", None]}, 1, 0]}},
        }}
    ]).to_list(1)
    wallets = await db.ai_credit_wallets.aggregate([
        {"$group": {"_id": None, "balance_milli": {"$sum": {"$ifNull": ["$balance_milli", 0]}}, "wallets": {"$sum": 1}}}
    ]).to_list(1)

    p30 = recent_topups[0] if recent_topups else {}
    u30 = recent_usage[0] if recent_usage else {}
    uall = all_usage[0] if all_usage else {}
    preview = all_previews[0] if all_previews else {}
    wallet = wallets[0] if wallets else {}
    provider_cost = _money(uall.get("cost"))
    preview_cost = _money(preview.get("estimated_cost"))
    revenue = _money(payments.get("verified_revenue"))
    missing_usage = int(uall.get("missing_cost", 0) or 0)
    missing_preview = int(preview.get("missing_rate", 0) or 0)
    # This is a cash-receipt contribution estimate, not accounting profit.
    contribution = None if missing_usage or missing_preview else _money(revenue - provider_cost - preview_cost)
    outstanding_credits = int(wallet.get("balance_milli", 0) or 0) / 1000
    outstanding_face_value = round(outstanding_credits / 8000, 2)

    return {
        "as_of": now.isoformat(),
        "customer_metrics": {
            "registered_customers": total_customers,
            "total_accounts_including_admins": total_accounts,
            "paying_customers_all_time": paying_customers,
            "active_ai_customers_last_30_days": active_customers_30d,
            "non_paying_customers": max(0, total_customers - paying_customers),
            "customer_count_note": "Registered accounts excluding admins; paying customers are distinct users with at least one verified AI top-up.",
        },
        "payments": {
            "verified_cash_received_all_time_inr": revenue,
            "verified_topups": int(payments.get("verified_count", 0) or 0),
            "pending_topups": int(payments.get("pending_count", 0) or 0),
            "failed_topups": int(payments.get("failed_count", 0) or 0),
            "verified_cash_received_last_30_days_inr": _money(p30.get("revenue")),
            "verified_topups_last_30_days": int(p30.get("count", 0) or 0),
        },
        "usage": {
            "ai_operations_all_time": int(uall.get("operations", 0) or 0),
            "input_tokens_all_time": int(uall.get("input_tokens", 0) or 0),
            "output_tokens_all_time": int(uall.get("output_tokens", 0) or 0),
            "total_tokens_all_time": int(uall.get("tokens", 0) or 0),
            "provider_cost_all_time_inr": provider_cost,
            "provider_usage_records_missing_cost": missing_usage,
            "ai_operations_last_30_days": int(u30.get("operations", 0) or 0),
            "tokens_last_30_days": int(u30.get("tokens", 0) or 0),
            "provider_cost_last_30_days_inr": _money(u30.get("cost")),
        },
        "previews": {
            "runs_all_time": int(preview.get("runs", 0) or 0),
            "estimated_cost_all_time_inr": preview_cost,
            "runs_missing_configured_rate": missing_preview,
        },
        "wallets": {
            "wallet_count": int(wallet.get("wallets", 0) or 0),
            "outstanding_customer_credits": round(outstanding_credits, 3),
            "outstanding_credit_face_value_estimate_inr": outstanding_face_value,
        },
        "profitability": {
            "cash_contribution_estimate_before_fixed_overhead_inr": contribution,
            "estimated_costs_inr": _money(provider_cost + preview_cost),
            "configured_fixed_monthly_overhead_inr": _money(os.environ.get("ZEROAXIS_FIXED_MONTHLY_COST_INR", 0)),
            "status": "incomplete_cost_data" if contribution is None else "partial_cash_contribution_estimate",
            "explanation": "Verified AI top-ups minus recorded AI-provider and preview estimates. Not net profit: excludes unused-credit obligations, payment fees, taxes, fixed overhead allocation and unrecorded costs.",
        },
    }
