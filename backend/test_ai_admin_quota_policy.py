"""Authorization policy tests for the admin AI workspace quota exemption."""

from routes.ai_builder import _is_admin_user


def test_database_admin_role_is_exempt_from_app_daily_quotas():
    assert _is_admin_user({"id": "admin-1", "role": "admin"}) is True


def test_customer_role_is_not_exempt_from_app_daily_quotas():
    assert _is_admin_user({"id": "customer-1", "role": "customer"}) is False


def test_missing_or_invalid_user_role_is_not_exempt():
    assert _is_admin_user({}) is False
    assert _is_admin_user(None) is False
    assert _is_admin_user({"role": "Admin"}) is False
