"""AI planning layer for ZEROAXIS. Plans are advisory and never execute code."""
import json
import logging
import os
import re
from typing import Any

import requests
from fastapi import HTTPException

from services.ai_agent import _request_velona_fallback, resolve_provider_model, velona_fallback_enabled

MAX_PLAN_STEPS = 12


def validate_agent_plan(raw: str) -> dict[str, Any]:
    value = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", value, re.IGNORECASE)
    if fenced:
        value = fenced.group(1).strip()
    try:
        payload = json.loads(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=502, detail="The AI returned an invalid project plan.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="The AI project plan has an invalid structure.")
    summary = payload.get("summary")
    steps = payload.get("steps")
    if not isinstance(summary, str) or not summary.strip() or not isinstance(steps, list) or not 1 <= len(steps) <= MAX_PLAN_STEPS:
        raise HTTPException(status_code=502, detail="The AI project plan is incomplete.")
    cleaned_steps = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise HTTPException(status_code=502, detail="The AI project plan contains an invalid step.")
        title = step.get("title")
        description = step.get("description")
        files = step.get("files", [])
        validation = step.get("validation", "")
        if not isinstance(title, str) or not title.strip() or not isinstance(description, str) or not description.strip():
            raise HTTPException(status_code=502, detail="The AI project plan contains an incomplete step.")
        if not isinstance(files, list) or len(files) > 20 or any(not isinstance(path, str) or len(path) > 180 for path in files):
            raise HTTPException(status_code=502, detail="The AI project plan contains invalid file references.")
        if not isinstance(validation, str):
            raise HTTPException(status_code=502, detail="The AI project plan contains invalid validation instructions.")
        cleaned_steps.append({
            "id": index + 1,
            "title": title.strip()[:120],
            "description": description.strip()[:1200],
            "files": [path.strip() for path in files],
            "validation": validation.strip()[:600],
        })
    assumptions = payload.get("assumptions", [])
    risks = payload.get("risks", [])
    for name, items in (("assumptions", assumptions), ("risks", risks)):
        if not isinstance(items, list) or len(items) > 10 or any(not isinstance(item, str) for item in items):
            raise HTTPException(status_code=502, detail=f"The AI project plan contains invalid {name}.")
    return {
        "summary": summary.strip()[:1500],
        "assumptions": [item.strip()[:400] for item in assumptions],
        "steps": cleaned_steps,
        "risks": [item.strip()[:400] for item in risks],
    }


def create_agent_plan(prompt: str) -> dict[str, Any]:
    """Create a structured plan using the same configured provider as code generation."""
    provider = os.environ.get("AI_PROVIDER", "gemini").strip().lower()
    model = os.environ.get("AI_MODEL", "").strip()
    if provider == "aicredits":
        model = resolve_provider_model(provider, model)

    key_names = {
        "groq": "GROQ_API_KEY",
        "aicredits": "AICREDITS_API_KEY",
    }
    key_name = key_names.get(provider, "AI_API_KEY")
    api_key = os.environ.get(key_name, "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail=f"AI planning is not configured. Add {key_name} to the backend environment.")

    system = (
        "You are the technical planning agent for ZEROAXIS AI. Break the user's application request into a practical, "
        "ordered implementation plan. Do not write code and do not claim to have executed anything. "
        "Return only JSON with keys summary (string), assumptions (array of strings), steps (array of objects with "
        "title, description, files (array of relative paths), validation), and risks (array of strings). "
        "Use 3 to 10 concrete steps, identify frontend/backend/database work where applicable, include validation "
        "for each step, and flag security or privacy risks. Never request secrets in source files."
    )
    try:
        if provider == "gemini":
            model = model or "gemini-2.5-flash"
            if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
                raise HTTPException(status_code=500, detail="AI_MODEL contains an invalid model name.")
            response = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 8192},
                },
                timeout=(10, 75),
            )
        elif provider in {"groq", "aicredits", "openai", "openai-compatible"}:
            if provider == "groq":
                base_url = "https://api.groq.com/openai/v1"
                model = model or "openai/gpt-oss-120b"
            elif provider == "aicredits":
                base_url = "https://api.aicredits.in/v1"
                model = model or "qwen/qwen3-coder"
            else:
                base_url = os.environ.get("AI_API_BASE_URL", "https://api.openai.com/v1").rstrip("/")
                model = model or "gpt-4o-mini"
            endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
            response = requests.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                    "temperature": 0.1,
                    "max_completion_tokens": 8192,
                },
                timeout=(10, 75),
            )
        else:
            raise HTTPException(status_code=500, detail="Unsupported AI_PROVIDER.")
        # Keep the configured provider primary and use Velona as the secondary fallback.
        if (response.status_code in {402, 408, 429} or response.status_code >= 500) and velona_fallback_enabled():
            logger = logging.getLogger(__name__)
            logger.warning("Planning fallback: attempting Velona after provider=%s status=%s", provider, response.status_code)
            velona_response, velona_model = _request_velona_fallback(prompt, system, 8192)
            if velona_response is not None and velona_response.status_code < 400:
                response = velona_response
                provider = "velona-fallback"
                model = velona_model
            else:
                logger.error("Planning fallback failed: provider=Velona model=%s", velona_model)

        if response.status_code >= 400:
            if provider == "aicredits" and response.status_code == 401:
                raise HTTPException(status_code=503, detail="AICredits rejected the API key. Check AICREDITS_API_KEY in the backend environment.")
            if provider == "aicredits" and response.status_code == 402:
                raise HTTPException(status_code=402, detail="AICredits balance or API-key budget is exhausted.")
            if provider == "aicredits" and response.status_code == 404:
                raise HTTPException(status_code=503, detail=f"AICredits model '{model}' is unavailable. Check AICREDITS_MODEL against /v1/models.")
            if response.status_code == 429:
                raise HTTPException(status_code=429, detail="The AI provider is rate-limited. Wait before requesting another plan.")
            raise HTTPException(status_code=502, detail="The AI provider could not create a project plan.")
        payload = response.json()
        if provider == "gemini":
            candidates = payload.get("candidates") or []
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            raw = "\n".join(part.get("text", "") for part in parts if isinstance(part, dict))
        else:
            raw = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not raw:
            raise HTTPException(status_code=502, detail="The AI provider returned an empty project plan.")
        try:
            return validate_agent_plan(raw)
        except HTTPException:
            # A successful HTTP response can still contain invalid JSON. Give
            # Velona one bounded recovery attempt instead of returning malformed content.
            if provider == "velona-fallback" or not velona_fallback_enabled():
                raise
            logger = logging.getLogger(__name__)
            logger.warning("Primary provider returned an invalid plan; trying Velona recovery")
            recovery_response, recovery_model = _request_velona_fallback(
                prompt,
                system + " Return compact, complete JSON only. Use 3 concise steps if needed.",
                8192,
            )
            if recovery_response is None or recovery_response.status_code >= 400:
                raise HTTPException(status_code=502, detail="The primary provider returned an invalid plan and Velona could not recover it.")
            recovery_payload = recovery_response.json()
            recovery_raw = recovery_payload.get("choices", [{}])[0].get("message", {}).get("content", "")
            if not recovery_raw:
                raise HTTPException(status_code=502, detail="Velona returned an empty project plan.")
            return validate_agent_plan(recovery_raw)
    except HTTPException:
        raise
    except requests.Timeout:
        raise HTTPException(status_code=504, detail="AI planning timed out. Try a shorter project description.")
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="Could not reach the AI provider for project planning.")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(status_code=502, detail="The AI provider returned an unreadable project plan.")
