"""Deterministic design briefs for ZEROAXIS web-project generation.

This module does not call an AI provider or execute generated code. It turns the
user's request into a compact, validated-by-construction design direction that
the project generator can follow consistently.
"""
import json
import re
from typing import Any


WEB_INTENT = re.compile(
    r"\b(website|web site|web app|web application|landing page|homepage|"
    r"frontend|front-end|user interface|\bui\b|dashboard|portfolio|"
    r"e-commerce|ecommerce|online store|online shop|website builder|"
    r"restaurant site|agency site|saas)\b",
    re.IGNORECASE,
)

STYLE_RULES = {
    "minimal": {
        "background": "#F7F7F4", "surface": "#FFFFFF", "text": "#171917",
        "muted": "#686D67", "accent": "#365C4B", "border": "#DFE2DA",
        "radius": "14px", "shadow": "0 12px 32px rgba(20, 30, 24, 0.07)",
        "font": "Inter, ui-sans-serif, system-ui, sans-serif",
    },
    "editorial": {
        "background": "#F4EFE7", "surface": "#FBF9F5", "text": "#24211D",
        "muted": "#71685E", "accent": "#A33E2F", "border": "#DED5C9",
        "radius": "4px", "shadow": "0 10px 28px rgba(45, 35, 25, 0.08)",
        "font": "Georgia, 'Times New Roman', serif",
    },
    "luxury": {
        "background": "#101010", "surface": "#1A1A19", "text": "#F4EFE6",
        "muted": "#B7ADA0", "accent": "#C6A66B", "border": "#39342C",
        "radius": "3px", "shadow": "0 16px 42px rgba(0, 0, 0, 0.28)",
        "font": "Inter, ui-sans-serif, system-ui, sans-serif",
    },
    "playful": {
        "background": "#FFF8ED", "surface": "#FFFFFF", "text": "#25212A",
        "muted": "#6D6470", "accent": "#E76F51", "border": "#F0DDC8",
        "radius": "20px", "shadow": "0 12px 30px rgba(93, 57, 40, 0.10)",
        "font": "Nunito, ui-sans-serif, system-ui, sans-serif",
    },
    "dark": {
        "background": "#0B0D12", "surface": "#151923", "text": "#F5F7FA",
        "muted": "#A3ACBC", "accent": "#8B9CFF", "border": "#2B3240",
        "radius": "12px", "shadow": "0 14px 36px rgba(0, 0, 0, 0.30)",
        "font": "Inter, ui-sans-serif, system-ui, sans-serif",
    },
    "saas": {
        "background": "#F8FAFC", "surface": "#FFFFFF", "text": "#0F172A",
        "muted": "#64748B", "accent": "#4F46E5", "border": "#E2E8F0",
        "radius": "12px", "shadow": "0 10px 28px rgba(15, 23, 42, 0.07)",
        "font": "Inter, ui-sans-serif, system-ui, sans-serif",
    },
}


def _contains(prompt: str, *terms: str) -> bool:
    lowered = prompt.lower()
    return any(term in lowered for term in terms)


def _choose_style(prompt: str, site_type: str) -> str:
    if _contains(prompt, "luxury", "luxurious", "premium", "high-end", "elegant"):
        return "luxury"
    if _contains(prompt, "editorial", "magazine", "publication", "blog"):
        return "editorial"
    if _contains(prompt, "playful", "fun", "friendly", "colorful", "colourful", "kids"):
        return "playful"
    if _contains(prompt, "dark theme", "dark mode", "dark website", "black background"):
        return "dark"
    if _contains(prompt, "minimal", "minimalist", "clean", "simple"):
        return "minimal"
    if site_type in {"restaurant", "creative portfolio", "agency"}:
        return "editorial"
    if site_type in {"dashboard", "saas", "e-commerce"}:
        return "saas"
    return "minimal"


def build_design_brief(prompt: str) -> dict[str, Any] | None:
    """Return a compact design brief for web requests; None for non-web projects."""
    request = (prompt or "").strip()
    if not request or not WEB_INTENT.search(request):
        return None

    if _contains(request, "restaurant", "cafe", "café", "food menu"):
        site_type = "restaurant"
    elif _contains(request, "portfolio", "personal brand", "photographer"):
        site_type = "creative portfolio"
    elif _contains(request, "dashboard", "admin panel", "analytics"):
        site_type = "dashboard"
    elif _contains(request, "e-commerce", "ecommerce", "online store", "online shop"):
        site_type = "e-commerce"
    elif _contains(request, "saas", "software as a service"):
        site_type = "saas"
    elif _contains(request, "agency", "marketing studio", "design studio"):
        site_type = "agency"
    else:
        site_type = "general website"

    style = _choose_style(request, site_type)
    tokens = dict(STYLE_RULES[style])

    # Honor explicit hexadecimal brand colors instead of silently replacing them.
    supplied_colors = re.findall(r"(?<![\w])#[0-9a-fA-F]{6}(?![\w])", request)
    if supplied_colors:
        tokens["accent"] = supplied_colors[0].upper()
        if len(supplied_colors) > 1:
            tokens["background"] = supplied_colors[1].upper()
        if len(supplied_colors) > 2:
            tokens["text"] = supplied_colors[2].upper()

    css_variables = {
        "--color-background": tokens["background"],
        "--color-surface": tokens["surface"],
        "--color-text": tokens["text"],
        "--color-muted": tokens["muted"],
        "--color-accent": tokens["accent"],
        "--color-border": tokens["border"],
        "--radius-card": tokens["radius"],
        "--shadow-card": tokens["shadow"],
        "--font-body": tokens["font"],
    }
    return {
        "site_type": site_type,
        "visual_style": style,
        "design_tokens": css_variables,
        "layout": {
            "content_max_width": "1120px",
            "reading_max_width": "68ch",
            "spacing_scale": ["4px", "8px", "12px", "16px", "24px", "32px", "48px", "64px", "96px"],
            "grid": "Use a deliberate responsive 12-column or simpler content grid; avoid arbitrary positioning.",
        },
        "component_rules": [
            "Establish a clear type scale and a visible hierarchy between page title, section headings, body and metadata.",
            "Use consistent spacing, alignment, border radius, shadows and container widths across the whole site.",
            "Make navigation, buttons, forms, cards and footer feel like one coherent design system.",
            "Use one primary accent color; reserve it for meaningful actions and emphasis.",
            "Use real visual assets only when relevant; never use emoji as substitute icons or fabricate testimonials, metrics or logos.",
            "Avoid generic repeated card grids: choose layouts that fit the content and give important sections distinct composition.",
            "Use accessible contrast, visible focus states, semantic headings and descriptive button labels.",
        ],
        "responsive_rules": [
            "Include the viewport meta tag.",
            "Design mobile layouts intentionally; stack columns, resize type and make controls comfortably tappable.",
            "Prevent horizontal overflow and keep images within their containers.",
            "Check navigation, forms, tables and cards at narrow widths.",
        ],
        "quality_checklist": [
            "Consistent visual hierarchy and spacing",
            "Readable typography and accessible color contrast",
            "Clear primary call to action",
            "No clipped, overlapping or horizontally overflowing content",
            "Consistent header, section and footer alignment",
            "Responsive desktop, tablet and mobile layouts",
        ],
    }


def format_design_guidance(prompt: str) -> str:
    """Format the deterministic brief for inclusion in the generation system prompt."""
    brief = build_design_brief(prompt)
    if brief is None:
        return ""
    return (
        "\n\nVISUAL DESIGN BRIEF (follow this as the project's shared design system):\n"
        + json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
        + "\nApply these tokens consistently in the generated CSS/components. "
        "Do not copy a generic template; compose the page around the user's actual content. "
        "The design brief is guidance, not permission to omit requested functionality."
    )
