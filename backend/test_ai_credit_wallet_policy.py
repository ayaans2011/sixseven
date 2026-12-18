"""Policy tests for customer AI credits and payment safety defaults."""

from routes.ai_credits import (
    TOPUP_AMOUNT,
    TOPUP_MILLI,
    WELCOME_MILLI,
    _admin,
    _payments_enabled,
)


def test_welcome_and_topup_package_values_are_server_defined():
    assert WELCOME_MILLI == 50_000
    assert TOPUP_AMOUNT == 119.00
    assert TOPUP_MILLI == 84_500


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
