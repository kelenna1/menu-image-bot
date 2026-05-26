import aiohttp
from tenacity import retry, stop_after_attempt, wait_exponential
from typing import List

from .config import Settings
from .types import CandidateImage


def _to_candidate(it: dict) -> CandidateImage | None:
    link = it.get("link")
    if not isinstance(link, str) or not link.strip():
        return None
    image_obj = it.get("image") or {}
    thumb = None
    if isinstance(image_obj, dict):
        thumb = image_obj.get("thumbnailLink")
    if thumb is not None and not isinstance(thumb, str):
        thumb = None
    return CandidateImage(url=link, thumbnail_url=thumb)


@retry(wait=wait_exponential(multiplier=1, min=1, max=10), stop=stop_after_attempt(3))
async def search_images(query: str, *, settings: Settings, top_n: int) -> List[CandidateImage]:
    """
    Search for image candidates for a text query using Google Programmable Search (CSE).
    """
    if not settings.google_api_key or not settings.google_cx:
        raise RuntimeError("GOOGLE_API_KEY and GOOGLE_CX are required for image search.")

    endpoint = "https://www.googleapis.com/customsearch/v1"
    params = {
        "key": settings.google_api_key,
        "cx": settings.google_cx,
        "searchType": "image",
        "q": query,
        "num": min(max(top_n, 1), 10),  # Google API supports up to 10 per request
    }

    timeout = aiohttp.ClientTimeout(total=settings.http_timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(endpoint, params=params) as resp:
            resp.raise_for_status()
            data = await resp.json()

    items = data.get("items", [])
    if not isinstance(items, list):
        return []

    candidates: List[CandidateImage] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        cand = _to_candidate(it)
        if cand:
            candidates.append(cand)
        if len(candidates) >= top_n:
            break

    # Deduplicate by url to avoid repeated sends later.
    seen: set[str] = set()
    deduped: List[CandidateImage] = []
    for c in candidates:
        if c.url in seen:
            continue
        seen.add(c.url)
        deduped.append(c)
    return deduped

