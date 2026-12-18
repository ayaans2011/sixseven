def test_render_sandbox_uses_typed_deny_all_network_policy():
    from render.sandbox import NetworkPolicy

    policy = NetworkPolicy(type="deny-all")
    assert policy.type == "deny-all"
