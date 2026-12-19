"""Policy tests for customer AI credits and payment safety defaults."""

from routes.ai_credits import (
    WELCOME_MILLI,
    _admin,
    _payments_enabled,
    _topup_credits_milli,
)


def test_welcome_credits_and_custom_topup_formula_are_server_defined():
    from decimal import Decimal

    assert WELCOME_MILLI == 50_000
    assert _topup_credits_milli(Decimal("100.00")) == 800_000_000
    assert _topup_credits_milli(Decimal("500.00")) == 4_000_000_000
    assert _topup_credits_milli(Decimal("501.00")) == 4_408_800_000
    assert _topup_credits_milli(Decimal("1000.00")) == 8_800_000_000


def test_only_database_admin_role_bypasses_customer_wallet():
    assert _admin({"id": "a", "role": "admin"}) is True
    assert _admin({"id": "c", "role": "customer"}) is False
    assert _admin({"id": "c", "role": "Admin"}) is False
    assert _admin(None) is False


def test_live_credit_payments_are_disabled_unless_explicitly_enabled(monkeypatch):
    monkeypatch.delenv("AI_CREDIT_PAYMENTS_ENABLED", raising=False)
    assert _payments_enabled() is False
    monkeypatch.setenv("AI_CREDIT_PAYMENTS_ENABLED", "true")
    assert _payments_enabled() is True


def test_generation_credit_surcharge_scales_with_requested_complexity():
    from routes.ai_builder import _estimate_complexity_surcharge_milli

    simple = _estimate_complexity_surcharge_milli("Build a simple one-page personal portfolio.")
    complex_prompt = (
        "Build a multi-page React application with MongoDB database, authentication, "
        "admin roles, payments, API backend, analytics dashboard, realtime chat, "
        "notifications, routing, automated tests and deployment."
    )
    complex = _estimate_complexity_surcharge_milli(complex_prompt)
    assert simple == 0
    assert complex > simple
    assert complex <= 15_000


def test_generation_complexity_surcharge_is_bounded():
    from routes.ai_builder import _estimate_complexity_surcharge_milli

    assert _estimate_complexity_surcharge_milli("database " * 5000) == 15_000
