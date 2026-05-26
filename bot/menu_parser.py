import base64
import json
import re
from typing import Any, Optional

from openai import AsyncOpenAI

from .config import Settings


_whitespace_re = re.compile(r"\s+")


def _normalize_name(name: str) -> str:
    name = name.strip()
    name = _whitespace_re.sub(" ", name)
    # Normalize for matching: lower-case and strip common punctuation.
    name = name.lower()
    name = name.strip(" -–—,.;:")
    return name


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        key = it
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _extract_json_object(text: str) -> Optional[dict[str, Any]]:
    """
    Best-effort: pull the first JSON object from model output.
    """
    text = text.strip()
    # If it's already clean JSON, this will work.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try to find {...} substring.
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


async def parse_menu_items(image_bytes: bytes, *, settings: Settings) -> list[str]:
    """
    Parse a menu photo into a list of dish/item names (normalized).
    """
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is required to parse menu images.")

    b64 = base64.b64encode(image_bytes).decode("ascii")
    image_data_url = f"data:image/jpeg;base64,{b64}"

    client = AsyncOpenAI(api_key=settings.openai_api_key)

    prompt = (
        "You are extracting food dish names from a restaurant menu image.\n"
        "Rules:\n"
        "- Identify only dish/item names (ignore prices, quantities, headings like 'MENU', and notes).\n"
        "- Output strictly JSON with the schema: {\"items\": [{\"name\": string}, ...]}.\n"
        "- If you cannot confidently find items, return an empty items array.\n"
        "- Keep names short (e.g., 'rice', 'egg', 'fish').\n"
        f"- Return at most {settings.max_items} items."
    )

    resp = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        ],
    )

    content = resp.choices[0].message.content or ""
    obj = _extract_json_object(content) or {}
    raw_items = obj.get("items", []) if isinstance(obj, dict) else []

    names: list[str] = []
    for it in raw_items:
        if isinstance(it, dict) and isinstance(it.get("name"), str):
            names.append(_normalize_name(it["name"]))
        elif isinstance(it, str):
            names.append(_normalize_name(it))

    # Basic cleanup: drop empty-ish tokens.
    names = [n for n in names if n and len(n) >= 2]
    names = _dedupe_preserve_order(names)
    return names[: settings.max_items]

