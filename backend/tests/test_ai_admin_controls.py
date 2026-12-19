from routes.ai_admin_controls import _offer_defaults, _otlp_value, _span_attributes


def test_default_ai_topup_offer_is_editable_and_safe():
    offer = _offer_defaults()
    assert offer["threshold_inr"] == 500.0
    assert offer["bonus_percent"] == 10.0
    assert offer["enabled"] is True
    assert offer["minimum_topup_inr"] <= offer["maximum_topup_inr"]


def test_otlp_value_extracts_supported_scalar_types():
    assert _otlp_value({"stringValue": "model-x"}) == "model-x"
    assert _otlp_value({"intValue": "123"}) == "123"
    assert _otlp_value({"doubleValue": 0.25}) == 0.25
    assert _otlp_value({"boolValue": True}) is True


def test_otlp_span_parser_keeps_billing_metadata_only():
    span = {
        "attributes": [
            {"key": "gen_ai.request.model", "value": {"stringValue": "model-x"}},
            {"key": "aicredits.cost_inr", "value": {"doubleValue": 0.42}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "100"}},
            {"key": "gen_ai.prompt", "value": {"stringValue": "private prompt"}},
        ]
    }
    attrs = _span_attributes(span)
    assert attrs["gen_ai.request.model"] == "model-x"
    assert attrs["aicredits.cost_inr"] == 0.42
    assert attrs["gen_ai.usage.input_tokens"] == "100"
    assert "gen_ai.prompt" not in attrs
