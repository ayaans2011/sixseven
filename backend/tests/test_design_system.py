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



def test_design_brief_requires_distinctive_art_direction_and_real_interactions():
    brief = build_design_brief("Create a modern SaaS website dashboard")
    assert brief["layout"]["content_max_width"] == "1200px"
    assert any("memorable" in rule for rule in brief["art_direction"])
    assert any("working behavior" in rule for rule in brief["interaction_contract"])
    assert any("placeholder links" in item for item in brief["quality_checklist"])


def test_formatted_guidance_includes_visual_and_functional_contracts():
    guidance = format_design_guidance("Build a responsive ecommerce website")
    assert "ART DIRECTION:" in guidance
    assert "INTERACTION CONTRACT:" in guidance
    assert "prefers-reduced-motion" in guidance
    assert "Do not claim persistence" in guidance
    assert "RESPONSIVE RULES:" in guidance



def test_design_brief_enforces_consistent_professional_control_sizing():
    brief = build_design_brief("Create a professional responsive business website")
    rules = brief["component_rules"]
    assert any("BUTTON SIZE SYSTEM" in rule for rule in rules)
    assert any("44px minimum height" in rule for rule in rules)
    assert any("Inputs, selects and textareas" in rule for rule in rules)
    assert any("restrained spacing rhythm" in rule for rule in rules)


def test_design_intelligence_infers_audience_goal_and_layout_for_restaurant():
    brief = build_design_brief("Build a restaurant website with online reservations")
    assert "People deciding where and what to eat" in brief["audience"]
    assert "booking" in brief["primary_goal"].lower()
    assert brief["layout"]["archetype"] == "image-led-hospitality"
    assert "Menu highlights" in brief["layout"]["section_sequence"]


def test_design_intelligence_respects_explicit_layout_direction():
    brief = build_design_brief("Create a playful SaaS website using a bento grid")
    assert brief["visual_style"] == "playful"
    assert brief["layout"]["archetype"] == "bento"


def test_design_intelligence_selects_commerce_conversion_path():
    brief = build_design_brief("Create an ecommerce website with a shopping cart and checkout")
    assert brief["layout"]["archetype"] == "commerce-catalog"
    assert "purchase" in brief["primary_goal"].lower()


def test_design_intelligence_formats_audience_and_section_sequence():
    guidance = format_design_guidance("Create a portfolio website for a photographer")
    assert "AUDIENCE AND CONVERSION GOAL" in guidance
    assert "project-led-portfolio" in guidance
    assert "Selected work with context" in guidance
    assert "CONTENT STRATEGY" in guidance
