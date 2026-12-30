"""Test each configured provider independently with a synthetic JSON request."""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv

from services.llm import _call_llm


async def check(provider: str, default_model: str) -> bool:
    name = provider.upper()
    model = os.getenv(f"{name}_MODEL", default_model)
    if not os.getenv(f"{name}_API_KEY", "").strip():
        print(f"{provider} ({model}) - missing API key")
        return False
    result = await _call_llm('Return only JSON {"ok": true}', provider=provider)
    ok = bool(result and result.get("ok") is True)
    print(f"{provider} ({model}) - {'connected' if ok else 'no valid response'}")
    return ok


async def main() -> int:
    load_dotenv(Path(__file__).with_name(".env"))
    results = await asyncio.gather(check("Gemini", "gemini-2.0-flash"), check("OpenAI", "gpt-4o-mini"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
