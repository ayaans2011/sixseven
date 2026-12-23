"""Run bounded Playwright smoke tests inside an existing user's Daytona preview sandbox.

The browser is restricted to the preview's loopback ports. No external URLs are
visited, no form submissions are made, and screenshots/log output are bounded.
"""
import json
import os
from typing import Any

from services.daytona_preview import DaytonaNotConfigured, DaytonaPreviewError

BROWSER_SCRIPT_PATH = "/tmp/zeroaxis_playwright_smoke.py"
BROWSER_REPORT_PATH = "/tmp/zeroaxis_playwright_report.json"
BROWSER_SCRIPT = r"""
import asyncio, base64, json
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

async def main():
    report = {
        "status": "failed", "url": "http://127.0.0.1:4173/",
        "title": "", "page_errors": [], "console_errors": [],
        "failed_requests": [], "external_requests_blocked": 0,
        "links_checked": 0, "links_navigated": 0,
        "buttons_found": 0, "buttons_clicked": 0,
        "forms_found": 0, "forms_inspected": 0,
        "viewport_results": [], "interaction_results": [],
        "screenshot_base64": None, "limitations": [
            "Interactions are conservative: only clearly safe local navigation and non-destructive buttons are activated.",
            "Forms are inspected but never submitted; payment, account, delete, and other sensitive actions are never activated.",
            "Only the isolated local preview is reachable; external requests are blocked.",
            "This is not a full accessibility, security, or cross-browser audit."
        ]
    }
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        context = await browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=False)
        page = await context.new_page()
        async def guard(route):
            url = route.request.url
            if url.startswith(("data:", "blob:")):
                await route.continue_()
                return
            try:
                parsed = urlsplit(url)
                allowed = parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost") and parsed.port in (4173, 4174, 8000)
            except Exception:
                allowed = False
            if allowed:
                await route.continue_()
            else:
                report["external_requests_blocked"] += 1
                await route.abort()
        await page.route("**/*", guard)
        page.on("pageerror", lambda error: report["page_errors"].append(str(error)[:500]) if len(report["page_errors"]) < 20 else None)
        page.on("console", lambda msg: report["console_errors"].append(msg.text[:500]) if msg.type == "error" and len(report["console_errors"]) < 20 else None)
        page.on("requestfailed", lambda request: report["failed_requests"].append({"url": request.url[:300], "error": (request.failure or "")[:200]}) if len(report["failed_requests"]) < 20 else None)
        try:
            response = await page.goto(report["url"], wait_until="domcontentloaded", timeout=25000)
            report["http_status"] = response.status if response else None
            try:
                await page.wait_for_load_state("networkidle", timeout=5000)
            except PlaywrightTimeoutError:
                report["network_idle_timeout"] = True
        except Exception as exc:
            report["fatal_error"] = str(exc)[:700]
        if "fatal_error" not in report:
            report["title"] = (await page.title())[:200]
            report["body_text_length"] = len((await page.locator("body").inner_text())[:10000])
            report["visible_content_count"] = await page.evaluate(r'''() => {
                const media = new Set(["IMG", "CANVAS", "SVG", "VIDEO", "IFRAME"]);
                return [...document.body.querySelectorAll("*")].filter(el => {
                    const rect = el.getBoundingClientRect();
                    let opacity = 1;
                    for (let ancestor = el; ancestor; ancestor = ancestor.parentElement) {
                        const style = getComputedStyle(ancestor);
                        if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse" || style.contentVisibility === "hidden") return false;
                        opacity *= Number.parseFloat(style.opacity || "1");
                    }
                    if (rect.width < 2 || rect.height < 2 || opacity <= 0.01) return false;
                    return (el.children.length === 0 && (el.innerText || el.textContent || "").trim().length > 0) || media.has(el.tagName);
                }).length;
            }''')
            report["links_checked"] = await page.locator("a[href]").count()
            report["buttons_found"] = await page.locator("button, [role=button]").count()
            report["forms_found"] = await page.locator("form").count()
            report["forms_inspected"] = await page.locator("form").count()
            report["screenshot_base64"] = base64.b64encode(await page.screenshot(type="jpeg", quality=55, full_page=False)).decode("ascii")

            # Exercise internal navigation only. Never follow external links, downloads, or
            # links with destructive/account/financial intent.
            links = page.locator("a[href]")
            for index in range(min(await links.count(), 12)):
                link = links.nth(index)
                try:
                    href = await link.get_attribute("href")
                    label = ((await link.inner_text()) or "")[:80].strip()
                    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                        continue
                    parsed = urlsplit(href)
                    if parsed.scheme or parsed.netloc or any(word in (href + " " + label).lower() for word in ("logout", "delete", "remove", "checkout", "payment", "purchase")):
                        continue
                    before = page.url
                    await link.click(timeout=1500)
                    await page.wait_for_timeout(250)
                    if page.url.startswith("http://127.0.0.1:4173/"):
                        report["links_navigated"] += 1
                        report["interaction_results"].append({"type": "link", "label": label, "result": "navigated", "from": before[:200], "to": page.url[:200]})
                        await page.goto(report["url"], wait_until="domcontentloaded", timeout=10000)
                    else:
                        report["interaction_results"].append({"type": "link", "label": label, "result": "blocked_external_navigation"})
                        await page.goto(report["url"], wait_until="domcontentloaded", timeout=10000)
                except Exception as exc:
                    report["interaction_results"].append({"type": "link", "index": index, "result": "failed", "error": str(exc)[:200]})

            # Activate only buttons with an explicit low-risk label. This avoids submitting
            # forms or triggering destructive, financial, authentication, or upload actions.
            buttons = page.locator("button, [role=button]")
            safe_words = ("open", "show", "hide", "toggle", "next", "previous", "menu", "tab", "expand", "collapse", "learn more")
            blocked_words = ("delete", "remove", "pay", "buy", "purchase", "checkout", "submit", "save", "send", "login", "log in", "sign", "logout", "upload", "cancel", "confirm", "reset")
            for index in range(min(await buttons.count(), 20)):
                button = buttons.nth(index)
                try:
                    label = ((await button.inner_text()) or await button.get_attribute("aria-label") or "")[:100].strip()
                    lowered = label.lower()
                    if not lowered or any(word in lowered for word in blocked_words) or not any(word in lowered for word in safe_words):
                        continue
                    if not await button.is_visible() or not await button.is_enabled():
                        continue
                    await button.click(timeout=1500)
                    await page.wait_for_timeout(150)
                    report["buttons_clicked"] += 1
                    report["interaction_results"].append({"type": "button", "label": label, "result": "clicked"})
                except Exception as exc:
                    report["interaction_results"].append({"type": "button", "index": index, "result": "failed", "error": str(exc)[:200]})

            # Capture a separate narrow-viewport check and restore desktop dimensions.
            for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
                await page.set_viewport_size(viewport)
                await page.wait_for_timeout(200)
                dimensions = await page.evaluate("() => ({ viewport: window.innerWidth, document: document.documentElement.scrollWidth, horizontal_overflow: document.documentElement.scrollWidth > window.innerWidth + 2, body_height: document.body.scrollHeight })")
                report["viewport_results"].append(dimensions)
            # Deterministic visual design audit: inspect rendered control geometry and hierarchy.
            visual_audit = await page.evaluate(r'''() => {
                const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
                };
                const controls = [...document.querySelectorAll('button, [role="button"], input, select, textarea')].filter(visible);
                const buttons = controls.filter(el => el.matches('button, [role="button"]'));
                const fields = controls.filter(el => el.matches('input, select, textarea'));
                const heights = (items) => items.map(el => Math.round(el.getBoundingClientRect().height));
                const buttonHeights = heights(buttons);
                const fieldHeights = heights(fields);
                const undersizedButtons = buttonHeights.filter(h => h < 40).length;
                const undersizedFields = fieldHeights.filter(h => h < 40).length;
                const spread = values => values.length > 1 ? Math.max(...values) - Math.min(...values) : 0;
                const h1Count = document.querySelectorAll('h1').length;
                const findings = [];
                if (undersizedButtons) findings.push({severity: 'high', code: 'undersized_buttons', count: undersizedButtons, detail: 'Visible buttons below 40px height'});
                if (undersizedFields) findings.push({severity: 'medium', code: 'undersized_fields', count: undersizedFields, detail: 'Visible form controls below 40px height'});
                if (spread(buttonHeights) > 14) findings.push({severity: 'medium', code: 'inconsistent_button_heights', spread: spread(buttonHeights), detail: 'Button heights vary significantly'});
                if (spread(fieldHeights) > 14) findings.push({severity: 'medium', code: 'inconsistent_field_heights', spread: spread(fieldHeights), detail: 'Form control heights vary significantly'});
                if (h1Count !== 1) findings.push({severity: 'low', code: 'heading_hierarchy', count: h1Count, detail: 'Expected one primary H1 heading'});
                let score = 100;
                score -= Math.min(35, undersizedButtons * 8);
                score -= Math.min(20, undersizedFields * 5);
                if (spread(buttonHeights) > 14) score -= 12;
                if (spread(fieldHeights) > 14) score -= 8;
                if (h1Count !== 1) score -= 8;
                return {score: Math.max(0, score), controls_checked: controls.length, buttons_checked: buttons.length, fields_checked: fields.length, findings};
            }''')
            report["visual_audit"] = visual_audit
            blank_page = report["visible_content_count"] == 0
            if blank_page:
                report["failure_reason"] = "The preview returned a page, but no visible text, images, canvas, or other page content was rendered."
            elif report["page_errors"]:
                report["failure_reason"] = "The page raised JavaScript runtime errors."
            elif not response or not 200 <= response.status < 300:
                report["failure_reason"] = "The preview did not return a successful HTTP response."
            elif any(item.get("horizontal_overflow") for item in report["viewport_results"]):
                report["failure_reason"] = "The preview has horizontal overflow at a tested viewport."
            elif visual_audit["score"] < 70:
                report["failure_reason"] = "The preview did not meet the minimum visual quality score."
            report["status"] = "passed" if response and 200 <= response.status < 300 and not blank_page and not report["page_errors"] and not any(item.get("horizontal_overflow") for item in report["viewport_results"]) and visual_audit["score"] >= 70 else "failed"
        await context.close()
        await browser.close()
    with open("/tmp/zeroaxis_playwright_report.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle)
asyncio.run(main())
"""


def _browser_report_failure_reason(report: dict[str, Any]) -> str | None:
    """Enforce render-success criteria on the backend, not only in the browser script."""
    status = report.get("http_status")
    if type(status) is not int or not 200 <= status < 300:
        return "The preview did not return a successful HTTP response."
    if report.get("fatal_error"):
        return "The browser could not load the preview."
    if type(report.get("visible_content_count")) is not int or report["visible_content_count"] < 1:
        return "The preview returned a page, but no visible text, images, canvas, or other page content was rendered."
    if report.get("page_errors"):
        return "The page raised JavaScript runtime errors."

    viewports = report.get("viewport_results")
    if not isinstance(viewports, list) or not viewports:
        return "The browser did not complete responsive viewport checks."
    if any(not isinstance(item, dict) or item.get("horizontal_overflow") is not False for item in viewports):
        return "The preview has horizontal overflow or incomplete viewport results."

    visual_audit = report.get("visual_audit")
    score = visual_audit.get("score") if isinstance(visual_audit, dict) else None
    if type(score) not in (int, float) or score < 70:
        return "The preview did not meet the minimum visual quality score."
    if report.get("status") != "passed":
        return report.get("failure_reason") or "The browser checks did not pass."
    return None


def run_daytona_browser_tests(sandbox_id: str) -> dict[str, Any]:
    """Install/use Playwright in the isolated sandbox and test only its loopback preview."""
    if not os.environ.get("DAYTONA_API_KEY", "").strip():
        raise DaytonaNotConfigured("Daytona is not configured on the backend.")
    if not isinstance(sandbox_id, str) or not sandbox_id.strip() or len(sandbox_id) > 256:
        raise DaytonaPreviewError("The preview sandbox reference is invalid.")
    try:
        from daytona import Daytona
    except ImportError as exc:
        raise DaytonaNotConfigured("The Daytona Python SDK is not installed.") from exc
    try:
        with Daytona() as daytona:
            sandbox = daytona.v2.get(sandbox_id)
            if str(getattr(sandbox, "state", "unknown")) != "started":
                raise DaytonaPreviewError("The preview sandbox is no longer running. Start a new live preview.")
            if not sandbox.ports.is_in_use(4173):
                raise DaytonaPreviewError("The preview server is not running. Start a live preview first.")
            install = sandbox.process.run(
                "python3 -m pip install --disable-pip-version-check --no-input --quiet playwright",
                cwd="/tmp", timeout=120, execution_timeout=120,
            )
            if getattr(install, "exit_code", None) != 0:
                detail = (
                    getattr(install, "stderr", "")
                    or getattr(install, "output", "")
                    or ""
                )
                message = "Playwright could not be installed in the preview sandbox."
                if detail:
                    message += f" Installer output: {str(detail).strip()[-900:]}"
                raise DaytonaPreviewError(message)
            # The Playwright Python module starts its bundled Node driver before
            # --with-deps can run. Bootstrap libatomic first so that driver can start.
            bootstrap = sandbox.process.run(
                "sh -lc 'apt-get update -qq && apt-get install -y -qq libatomic1'",
                cwd="/tmp", timeout=120, execution_timeout=120,
            )
            if getattr(bootstrap, "exit_code", None) != 0:
                detail = (
                    getattr(bootstrap, "stderr", "")
                    or getattr(bootstrap, "output", "")
                    or ""
                )
                raise DaytonaPreviewError(
                    "The preview sandbox could not install libatomic1, which is required "
                    "by Playwright. The Daytona sandbox image must include this Linux "
                    f"library. {str(detail).strip()[-600:]}"
                )
            browser_install = sandbox.process.run(
                "python3 -m playwright install --with-deps chromium",
                cwd="/tmp", timeout=180, execution_timeout=180,
            )
            if getattr(browser_install, "exit_code", None) != 0:
                detail = (
                    getattr(browser_install, "stderr", "")
                    or getattr(browser_install, "output", "")
                    or ""
                )
                # Preserve the actionable installer error while bounding log exposure.
                detail = str(detail).strip()[-900:]
                message = "Chromium could not be downloaded or prepared in the preview sandbox."
                if detail:
                    message += f" Installer output: {detail}"
                message += " No browser test was run."
                raise DaytonaPreviewError(message)
            sandbox.fs.write_text(BROWSER_SCRIPT_PATH, BROWSER_SCRIPT)
            result = sandbox.process.run(
                "python3 /tmp/zeroaxis_playwright_smoke.py",
                cwd="/tmp", timeout=60, execution_timeout=60,
            )
            if getattr(result, "exit_code", None) != 0:
                raise DaytonaPreviewError("The isolated browser test could not finish.")
            raw = sandbox.fs.read_text(BROWSER_REPORT_PATH)
            report = json.loads(raw)
            failure_reason = _browser_report_failure_reason(report)
            if failure_reason:
                report["status"] = "failed"
                report.setdefault("failure_reason", failure_reason)
            screenshot = report.pop("screenshot_base64", None)
            if isinstance(screenshot, str) and len(screenshot) > 1_500_000:
                screenshot = None
            report["screenshot_base64"] = screenshot
            report["browser"] = "Playwright Chromium"
            report["sandbox_isolated"] = True
            return report
    except DaytonaPreviewError:
        raise
    except Exception as exc:
        raise DaytonaPreviewError("The isolated Playwright browser test failed. Check preview diagnostics and retry.") from exc
