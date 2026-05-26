from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CandidateImage:
    """
    A candidate image URL returned by an image search provider.
    """

    url: str
    thumbnail_url: Optional[str] = None
    source: str = "google_cse"

