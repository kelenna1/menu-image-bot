import asyncio
import os
import json
import time
from pathlib import Path
from typing import Optional

import aiohttp
from aiogram import Bot, Router
from aiogram.filters import CommandStart
from aiogram.types import FSInputFile, Message
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings
from .menu_parser import parse_menu_items
from .image_search import search_images
from .ranker import pick_best_image
from .types import CandidateImage


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


async def download_telegram_file(
    *,
    bot_token: str,
    file_path: str,
    timeout_seconds: int,
    max_bytes: int,
) -> bytes:
    """
    Download a Telegram file via file_path.
    """
    url = f"https://api.telegram.org/file/bot{bot_token}/{file_path}"
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            resp.raise_for_status()
            content_length: Optional[int] = resp.content_length
            if content_length is not None and content_length > max_bytes:
                raise ValueError(f"Telegram file too large: {content_length} bytes")
            data = await resp.read()
            if len(data) > max_bytes:
                raise ValueError(f"Telegram file too large after download: {len(data)} bytes")
            return data


def build_router(settings: Settings) -> Router:
    router = Router()

    @router.message(CommandStart())
    async def start_handler(message: Message) -> None:
        await message.answer(
            "Send a photo of a menu. I will extract the dish names and return best-matching pictures for each item."
        )

    @router.message()
    async def menu_dispatch(message: Message, bot: Bot) -> None:
        # We keep this handler permissive; only photo messages are processed.
        if not message.photo:
            return

        photo_sizes = message.photo
        # Telegram sorts photo sizes by increasing resolution; last is the largest.
        largest = photo_sizes[-1]

        sent_at = time.time()
        await message.answer("Received your menu photo. Downloading...")

        tg_file = await bot.get_file(largest.file_id)
        photo_bytes = await download_telegram_file(
            bot_token=settings.telegram_bot_token,
            file_path=tg_file.file_path,
            timeout_seconds=settings.http_timeout_seconds,
            max_bytes=settings.download_max_bytes,
        )

        # Save to disk for debugging and for later pipeline stages.
        data_dir = Path(__file__).resolve().parent.parent / "data"
        _ensure_dir(data_dir)
        filename = f"menu_{int(sent_at)}.jpg"
        menu_path = data_dir / filename
        menu_path.write_bytes(photo_bytes)

        kb = round(len(photo_bytes) / 1024, 1)
        await message.answer(f"Menu photo downloaded ({kb} KB). Next: parsing items from the image.")

        await message.answer("Parsing dish names (this may take a moment)...")
        try:
            items = await parse_menu_items(photo_bytes, settings=settings)
        except Exception as e:
            await message.answer(f"Menu parsing failed: {type(e).__name__}: {e}")
            return

        items_path = data_dir / f"menu_{int(sent_at)}_items.json"
        items_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

        if not items:
            await message.answer(
                "I couldn't confidently read any dish names from the menu. "
                "Try a clearer photo or crop closer to the items."
            )
            return

        pretty = ", ".join(items[: min(20, len(items))])
        await message.answer(f"Found {len(items)} item(s): {pretty}")

        await message.answer("Searching for image candidates for each item (Google CSE)...")

        # Limit concurrent requests to avoid hitting quotas too fast.
        sem = asyncio.Semaphore(3)

        async def _search_one(name: str):
            async with sem:
                cands = await search_images(
                    name,
                    settings=settings,
                    top_n=settings.candidates_per_item,
                )
                return name, cands

        try:
            results = await asyncio.gather(*[_search_one(n) for n in items])
        except Exception as e:
            await message.answer(f"Image search failed: {type(e).__name__}: {e}")
            return

        candidates_map: dict[str, list[dict]] = {}
        for name, cands in results:
            candidates_map[name] = [
                {"url": c.url, "thumbnail_url": c.thumbnail_url, "source": c.source} for c in cands
            ]

        candidates_path = data_dir / f"menu_{int(sent_at)}_candidates.json"
        candidates_path.write_text(json.dumps(candidates_map, ensure_ascii=False, indent=2), encoding="utf-8")

        found_any = any(len(v) > 0 for v in candidates_map.values())
        if not found_any:
            await message.answer(
                "I found dish names, but image search returned no results. "
                "Try a different menu photo or check your GOOGLE_CX/GOOGLE_API_KEY."
            )
            return

        await message.answer("Image candidates found. Ranking best matches with AI...")

        sem_rank = asyncio.Semaphore(2)

        async def _rank_one(name: str):
            async with sem_rank:
                raw_cands = candidates_map.get(name, [])
                cands: list[CandidateImage] = [
                    CandidateImage(
                        url=c.get("url", ""),
                        thumbnail_url=c.get("thumbnail_url"),
                        source=c.get("source", "google_cse"),
                    )
                    for c in raw_cands
                    if isinstance(c, dict) and isinstance(c.get("url"), str) and c.get("url")
                ]
                best = await pick_best_image(name, cands, settings=settings)
                return name, best

        try:
            rank_results = await asyncio.gather(*[_rank_one(n) for n in items])
        except Exception as e:
            await message.answer(f"AI ranking failed: {type(e).__name__}: {e}")
            return

        best_map: dict[str, dict | None] = {}
        for name, best in rank_results:
            if best is None:
                best_map[name] = None
            else:
                best_map[name] = {"url": best.url, "thumbnail_url": best.thumbnail_url, "source": best.source}

        best_path = data_dir / f"menu_{int(sent_at)}_best.json"
        best_path.write_text(json.dumps(best_map, ensure_ascii=False, indent=2), encoding="utf-8")

        found_best = any(v is not None for v in best_map.values())
        if not found_best:
            await message.answer(
                "I found candidates, but AI could not confidently pick a best photo for any item. "
                "Try a clearer menu image."
            )
            return

        await message.answer("AI ranking complete. Downloading and sending best photos...")

        @retry(wait=wait_exponential(multiplier=0.75, min=1, max=8), stop=stop_after_attempt(3), reraise=True)
        async def download_image_bytes(session: aiohttp.ClientSession, url: str) -> tuple[bytes, str]:
            async with session.get(url, allow_redirects=True) as resp:
                resp.raise_for_status()
                content_type = (resp.headers.get("content-type") or "").lower()
                url_lower = url.lower()

                allowed_exts = (".jpg", ".jpeg", ".png", ".webp", ".gif")
                if content_type:
                    if "image/" not in content_type:
                        raise ValueError(f"Not an image content-type: {content_type}")
                elif not url_lower.endswith(allowed_exts):
                    # Some hosts don't set content-type; try to infer from URL extension.
                    raise ValueError("Missing content-type and unknown image extension")

                # Rough image-type detection for file extension.
                ext = ".jpg"
                if content_type and "png" in content_type:
                    ext = ".png"
                elif content_type and "webp" in content_type:
                    ext = ".webp"
                elif content_type and ("jpeg" in content_type or "jpg" in content_type):
                    ext = ".jpg"
                elif not content_type:
                    if url_lower.endswith(".png"):
                        ext = ".png"
                    elif url_lower.endswith(".webp"):
                        ext = ".webp"
                    else:
                        ext = ".jpg"

                content_length: Optional[int] = resp.content_length
                if content_length is not None and content_length > settings.download_max_bytes:
                    raise ValueError(f"Image too large: {content_length} bytes")

                data = await resp.read()
                if len(data) > settings.download_max_bytes:
                    raise ValueError(f"Image too large after download: {len(data)} bytes")
                return data, ext

        best_dir = data_dir / f"best_{int(sent_at)}"
        _ensure_dir(best_dir)

        timeout = aiohttp.ClientTimeout(total=settings.http_timeout_seconds)
        sent_count = 0
        failed_items: list[str] = []

        async with aiohttp.ClientSession(timeout=timeout) as session:
            for idx, name in enumerate(items):
                best = best_map.get(name)
                if not best:
                    continue

                url = best.get("url")
                if not isinstance(url, str) or not url:
                    continue

                try:
                    img_bytes, ext = await download_image_bytes(session, url)
                    best_path = best_dir / f"item_{idx}_{name[:40].replace(' ', '_')}{ext}"
                    best_path.write_bytes(img_bytes)

                    await bot.send_photo(
                        chat_id=message.chat.id,
                        photo=FSInputFile(str(best_path)),
                        caption=name,
                    )
                    sent_count += 1
                    # Small delay to be kind to Telegram + upstream hosts.
                    await asyncio.sleep(0.15)
                except Exception:
                    failed_items.append(name)

        if failed_items:
            await message.answer(
                f"Sent {sent_count} photo(s). Could not download/send for: {', '.join(failed_items[:10])}"
            )
        else:
            await message.answer(f"Sent {sent_count} photo(s) for all items.")

    return router

