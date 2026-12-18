"""AI planning layer for ZEROAXIS. Plans are advisory and never execute code."""
import json
import os
import re
from typing import Any

import requests
from fastapi import HTTPException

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
    provider = os.environ.get("AI_PROVIDER", "gemini").strip().lower()
    model = os.environ.get("AI_MODEL", "").strip()
    api_key = os.environ.get("GROQ_API_KEY", "").strip() if provider == "groq" else os.environ.get("AI_API_KEY", "").strip()
    if not api_key:
        key_name = "GROQ_API_KEY" if provider == "groq" else "AI_API_KEY"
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
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 5000},
                },
                timeout=(10, 75),
            )
        elif provider in {"groq", "openai", "openai-compatible"}:
            if provider == "groq":
                base_url = "https://api.groq.com/openai/v1"
                model = model or "openai/gpt-oss-120b"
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
                    "max_completion_tokens": 5000,
                },
                timeout=(10, 75),
            )
        else:
            raise HTTPException(status_code=500, detail="Unsupported AI_PROVIDER.")
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail="The AI provider could not create a project plan.")
        payload = response.json()
        if provider == "gemini":
            candidates = payload.get("candidates") or []
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            raw = "\\n".join(part.get("text", "") for part in parts if isinstance(part, dict))
        else:
            raw = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not raw:
            raise HTTPException(status_code=502, detail="The AI provider returned an empty project plan.")
        return validate_agent_plan(raw)
    except HTTPException:
        raise
    except requests.Timeout:
        raise HTTPException(status_code=504, detail="AI planning timed out. Try a shorter project description.")
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="Could not reach the AI provider for project planning.")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(status_code=502, detail="The AI provider returned an unreadable project plan.")
