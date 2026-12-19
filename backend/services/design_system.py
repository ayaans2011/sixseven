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
            "content_max_width": "1200px",
            "reading_max_width": "68ch",
            "spacing_scale": ["4px", "8px", "12px", "16px", "24px", "32px", "48px", "64px", "96px", "128px"],
            "grid": "Choose an intentional editorial, asymmetric, split-screen, bento, dashboard, or commerce composition that fits the product; do not default every section to identical cards.",
            "page_rhythm": "Create a distinctive first viewport, then vary section density and composition. Use generous whitespace around important content and tighter spacing for related controls.",
        },
        "art_direction": [
            "Infer a specific visual concept from the business, audience and content; avoid generic AI-template appearance.",
            "Make the hero visually memorable with a strong headline, concise supporting copy, one clear primary action and a purposeful visual focal point.",
            "Use a deliberate mix of section compositions: split layouts, image-led sections, editorial text, feature comparisons, stats only when meaningful, and clear conversion sections.",
            "Use high-quality relevant imagery where it improves the story. Prefer stable remote image URLs from reputable image sources or CSS treatments; never invent local image paths that do not exist.",
            "Use restrained gradients, subtle borders, layered surfaces and meaningful hover/focus transitions; avoid excessive glassmorphism, glow and decoration.",
            "Use a coherent icon set such as lucide when available; never use emoji as interface icons.",
            "Do not fabricate customer logos, reviews, awards, statistics, product capabilities or business contact details.",
        ],
        "component_rules": [
            "Define reusable design tokens for colors, typography, spacing, radii, shadows and container widths; apply them consistently across every page.",
            "BUTTON SIZE SYSTEM: Define shared button variants (primary, secondary, tertiary, destructive, icon-only) and sizes (sm, md, lg) using reusable CSS classes or components; never style each button independently.",
            "Use these practical control dimensions: small buttons 36px minimum height with 12px horizontal padding; default buttons 44px minimum height with 16–20px horizontal padding; large/hero buttons 48–52px minimum height with 20–24px horizontal padding. On touch-first mobile layouts, make primary interactive controls at least 44–48px tall.",
            "Keep button labels vertically centered, single-line where practical, with 14–16px medium/semibold text, consistent icon gaps, and balanced padding. Avoid oversized buttons, tiny buttons, excessive pill shapes, inconsistent heights, and buttons stretched to full width unless the layout calls for it.",
            "Inputs, selects and textareas must share a consistent 44–48px control height, border, radius, typography and focus treatment; align them precisely with adjacent buttons.",
            "Establish a restrained spacing rhythm and consistent alignment: use shared container widths, section spacing, grid gaps and card padding rather than arbitrary per-element values.",
            "Use a deliberate typography scale and line-height; avoid too many font weights, oversized body text, cramped headings or inconsistent text alignment.",
            "Establish a strong type scale with expressive headings, readable body copy, controlled line lengths and clear metadata.",
            "Use reusable components with consistent variants for buttons, inputs, navigation, cards, dialogs, badges and feedback states.",
            "Use one primary accent color and a limited supporting palette; reserve the accent for meaningful actions and emphasis.",
            "Avoid repeated generic card grids. Vary layout based on information hierarchy and give each section a clear purpose.",
            "Use realistic, specific sample content that matches the requested product; avoid repeated filler text and lorem ipsum.",
            "Include empty, loading, success, validation-error and disabled states for relevant interactive components.",
            "Use semantic HTML, accessible labels, keyboard navigation, visible focus states and sufficient color contrast.",
        ],
        "interaction_contract": [
            "Every visible button, link, tab, menu, filter, search field, form and toggle must have a meaningful working behavior.",
            "Use real application state for tabs, filters, sorting, search, cart actions, dialogs, accordions and dashboard controls; do not create decorative controls that do nothing.",
            "Forms must validate input, show helpful errors and display a clear success or submission state. If no backend exists, implement an honest local demo interaction and label it appropriately.",
            "Navigation links must lead to real sections or implemented routes; avoid href=\"#\" placeholders.",
            "Add restrained transitions for hover, focus, opening and state changes; respect prefers-reduced-motion.",
            "Do not claim persistence, authentication, payments, email delivery or external integrations unless they are actually connected.",
        ],
        "responsive_rules": [
            "Include the viewport meta tag and mobile-first responsive styles.",
            "Design mobile layouts intentionally; reflow grids, stack columns, resize typography and keep controls comfortably tappable.",
            "Use responsive navigation with an accessible working mobile menu.",
            "Prevent horizontal overflow; constrain images with appropriate aspect ratios and object-fit.",
            "Check navigation, forms, tables, dialogs and dense dashboards at narrow widths.",
        ],
        "quality_checklist": [
            "Distinctive art direction and polished first viewport",
            "Consistent visual hierarchy, spacing and design tokens across pages",
            "Readable typography, accessible contrast and visible keyboard focus",
            "Relevant imagery and no broken or fabricated assets",
            "Every visible control has a meaningful interaction",
            "Forms show validation and success/error feedback",
            "No placeholder links, dead buttons, filler copy or repeated generic sections",
            "No clipped, overlapping or horizontally overflowing content",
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
        + "\n\nART DIRECTION:\n"
        + "\n".join("- " + rule for rule in brief["art_direction"])
        + "\n\nINTERACTION CONTRACT:\n"
        + "\n".join("- " + rule for rule in brief["interaction_contract"])
        + "\n\nRESPONSIVE RULES:\n"
        + "\n".join("- " + rule for rule in brief["responsive_rules"])
        + "\nApply these tokens consistently in the generated CSS/components. "
        "Do not copy a generic template; compose the page around the user's actual content. "
        "The design brief is guidance, not permission to omit requested functionality."
    )
