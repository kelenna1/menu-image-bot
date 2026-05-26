import os
from typing import Optional

from pydantic import BaseModel, Field


class Settings(BaseModel):
    telegram_bot_token: str = Field(alias="TELEGRAM_BOT_TOKEN")

    # Google Programmable Search Engine (CSE) API credentials (used later)
    google_api_key: Optional[str] = Field(default=None, alias="GOOGLE_API_KEY")
    google_cx: Optional[str] = Field(default=None, alias="GOOGLE_CX")

    # OpenAI API credentials (used later)
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    menu_language: Optional[str] = Field(default=None, alias="MENU_LANGUAGE")

    # Limit number of items processed per menu to control cost/latency
    max_items: int = Field(default=15, alias="MAX_ITEMS")

    # For image matching: how many candidates per dish to consider
    candidates_per_item: int = Field(default=3, alias="CANDIDATES_PER_ITEM")

    # Network/IO safety
    http_timeout_seconds: int = Field(default=25, alias="HTTP_TIMEOUT_SECONDS")
    download_max_bytes: int = Field(default=5_000_000, alias="DOWNLOAD_MAX_BYTES")

    @classmethod
    def from_env(cls) -> "Settings":
        # pydantic reads env-like dict values as strings; that is fine for our use.
        return cls.model_validate(dict(os.environ))

