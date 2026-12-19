""""Policy tests for customer AI credits and payment safety defaults."""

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


def test_workload_pricing_scales_up_for_complex_projects():
    from routes.ai_builder import _complexity_multiplier

    assert _complexity_multiplier("Simple landing page", 2) == 1
    assert _complexity_multiplier("Responsive website with dashboard and analytics", 8) == 4
    assert _complexity_multiplier(
        "Full-stack multi-page application with authentication, database, API, payments and admin dashboard",
        18,
    ) == 6


def test_workload_pricing_is_server_bounded():
    from routes.ai_builder import _complexity_multiplier

    # Large inputs cannot push the server-calculated tier above the 6x ceiling.
    assert _complexity_multiplier("x" * 10000, 1000) <= 6
    assert _complexity_multiplier("", 1) == 1
"