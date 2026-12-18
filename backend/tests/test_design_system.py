from services.design_system import build_design_brief, format_design_guidance


def test_build_design_brief_returns_none_for_non_web_project():
    assert build_design_brief("Create a Python command-line calculator") is None


def test_build_design_brief_creates_consistent_minimal_website_tokens():
    brief = build_design_brief("Create a clean minimal business website")
    assert brief["site_type"] == "general website"
    assert brief["visual_style"] == "minimal"
    assert brief["design_tokens"]["--color-background"] == "#F7F7F4"
    assert brief["design_tokens"]["--color-accent"] == "#365C4B"
    assert "responsive_rules" in brief
    assert "quality_checklist" in brief


def test_build_design_brief_selects_style_from_user_request():
    brief = build_design_brief("Build a luxury restaurant website")
    assert brief["site_type"] == "restaurant"
    assert brief["visual_style"] == "luxury"


def test_build_design_brief_honors_explicit_brand_colors():
    brief = build_design_brief("Create a website using #123456 and #ABCDEF")
    assert brief["design_tokens"]["--color-accent"] == "#123456"
    assert brief["design_tokens"]["--color-background"] == "#ABCDEF"


def test_format_design_guidance_only_adds_brief_for_web_projects():
    assert format_design_guidance("Create a Python CLI tool") == ""
    guidance = format_design_guidance("Create a responsive SaaS dashboard")
    assert "VISUAL DESIGN BRIEF" in guidance
    assert '"site_type":"dashboard"' in guidance
    assert "--color-accent" in guidance
