import json
import re
from typing import Any, Optional

from openai import AsyncOpenAI

from .config import Settings
from .types import CandidateImage


def _extract_json_object(text: str) -> dict[str, Any] | None:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


async def pick_best_image(
    dish_name: str,
    candidates: list[CandidateImage],
    *,
    settings: Settings,
) -> Optional[CandidateImage]:
    """
    Use a vision-capable LLM to pick the best candidate image for a dish name.
    """
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is required for AI ranking.")
    if not candidates:
        return None

    client = AsyncOpenAI(api_key=settings.openai_api_key)

    # Keep the prompt deterministic and demand a simple JSON answer.
    prompt = (
        "You are an assistant that chooses which candidate photo best matches a dish name.\n"
        f"Dish name: {dish_name}\n"
        "Candidates:\n"
    )

    # The content can include multiple images; we attach them as image_url parts.
    content: list[dict] = [{"type": "text", "text": prompt}]

    for i, cand in enumerate(candidates):
        content.append({"type": "text", "text": f"Candidate {i} URL: {cand.url}\n"})
        content.append({"type": "image_url", "image_url": {"url": cand.url}})

    content.append(
        {
            "type": "text",
            "text": (
                "Reply ONLY with valid JSON: {\"best_index\": <number>}.\n"
                "best_index must be an integer from 0 to "
                f"{len(candidates) - 1}. If none match, use -1."
            ),
        }
    )

    resp = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "user", "content": content}],
        temperature=0,
    )

    raw = resp.choices[0].message.content or ""
    obj = _extract_json_object(raw) or {}
    best_index = obj.get("best_index")
    if not isinstance(best_index, int):
        return None
    if best_index < 0 or best_index >= len(candidates):
        return None
    return candidates[best_index]

