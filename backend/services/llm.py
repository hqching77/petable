import json
import os
import re
from datetime import datetime
from typing import Any

import httpx

AD_KEYWORDS = [
    "unsubscribe", "promotion", "sale", "discount", "newsletter", "marketing",
    "offer", "deal", "coupon", "limited time", "advertisement", "no-reply@marketing",
    "退订", "优惠", "促销", "广告", "特惠", "限时", "周刊", "推广", "活动通知",
]


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    return json.loads(text)


async def _call_llm(prompt: str) -> dict[str, Any] | None:
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(url, json=payload)
                r.raise_for_status()
                data = r.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return _extract_json(text)
        except Exception:
            return None

    if openai_key:
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        headers = {"Authorization": f"Bearer {openai_key}", "Content-Type": "application/json"}
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                r.raise_for_status()
                data = r.json()
                text = data["choices"][0]["message"]["content"]
                return _extract_json(text)
        except Exception:
            return None

    return None


async def classify_email(
    sender: str,
    subject: str,
    snippet: str,
    available_folders: list[str] | None = None,
) -> dict[str, Any]:
    folders_list = [f for f in (available_folders or []) if f and f.upper() != "INBOX"]
    folder_instruction = (
        f'Choose "recommended_folder" STRICTLY from this exact list of the user\'s existing folders: {json.dumps(folders_list, ensure_ascii=False)} (or null if none fit).'
        if folders_list
        else 'Set "recommended_folder" to null (no custom folders available).'
    )
    prompt = f"""You are an executive assistant filtering emails for a university student's tablet dashboard.
Decide if this email is IMPORTANT (personal message, professor/course notice, deadline, security/verification, bill/receipt, interview, research) or an AD/PROMOTION/NEWSLETTER/SPAM.
{folder_instruction}

Sender: {sender}
Subject: {subject}
Snippet: {snippet[:500]}

Return strict JSON:
{{
  "is_important": true or false,
  "category": "academic" | "personal" | "security" | "finance" | "ad" | "newsletter" | "other",
  "recommended_folder": one exact folder name from the list above or null,
  "summary": "concise 1-sentence summary in the same language as the email (max 100 chars)"
}}"""
    result = await _call_llm(prompt)
    if result and "is_important" in result:
        rec = result.get("recommended_folder")
        if rec not in folders_list:
            rec = None
        return {
            "is_important": bool(result.get("is_important", False)),
            "category": str(result.get("category", "other")),
            "recommended_folder": rec,
            "summary": str(result.get("summary", subject))[:140],
        }

    # Rule-based fallback when no LLM API key is configured
    combined = f"{sender} {subject} {snippet}".lower()
    is_ad = any(kw in combined for kw in AD_KEYWORDS)
    return {
        "is_important": not is_ad,
        "category": "ad" if is_ad else "other",
        "recommended_folder": None,
        "summary": subject[:120] if subject else snippet[:120],
    }


async def parse_voice_command(transcript: str, now_iso: str | None = None) -> dict[str, Any]:
    now_str = now_iso or datetime.now().isoformat(timespec="minutes")
    prompt = f"""You parse spoken commands for a student's tablet dashboard (petable).
Current local datetime: {now_str}
Transcript: "{transcript}"

Decide whether the user wants to add:
- "calendar": a scheduled event with a specific date/time (e.g., meeting, class, appointment, dinner at 7pm)
- "homework": a course assignment/homework with a course name or deadline
- "todo": a general task/reminder

Return strict JSON:
{{
  "intent": "todo" | "calendar" | "homework",
  "title": "clean concise title",
  "due_date": "YYYY-MM-DD or YYYY-MM-DDTHH:MM or null",
  "start_time": "YYYY-MM-DDTHH:MM or null (for calendar)",
  "end_time": "YYYY-MM-DDTHH:MM or null (for calendar)",
  "location": "string or null",
  "course": "course name or null (for homework)",
  "priority": "low" | "normal" | "high"
}}"""
    result = await _call_llm(prompt)
    if result and result.get("title"):
        return result

    # Simple rule-based fallback
    lower = transcript.lower()
    if any(w in lower for w in ["homework", "hw", "作业", "assignment"]):
        return {
            "intent": "homework",
            "title": transcript.strip(),
            "course": "General",
            "due_date": None,
            "priority": "normal",
        }
    if any(w in lower for w in ["meeting", "calendar", "schedule", "日程", "会议", "点", "pm", "am"]):
        return {
            "intent": "calendar",
            "title": transcript.strip(),
            "start_time": datetime.now().strftime("%Y-%m-%dT%H:%M"),
            "end_time": None,
            "location": None,
        }
    return {
        "intent": "todo",
        "title": transcript.strip(),
        "due_date": None,
        "priority": "normal",
    }
