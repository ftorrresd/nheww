"""Runtime configuration, read from the environment (or a local .env file)."""

from __future__ import annotations

from functools import cached_property
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "NHEWW_CHAT_ID=" in .env means "not set"
        extra="ignore",
        populate_by_name=True,
    )

    # --- secrets ---
    database_url: str = Field(alias="DATABASE_URL")
    telegram_bot_token: str = Field("", alias="TELEGRAM_BOT_TOKEN")
    deepseek_api_key: str = Field("", alias="DEEPSEEK_API_KEY")

    # Only for a self-hosted Bot API server or for tests; empty = Telegram's own servers.
    telegram_api_url: str | None = Field(None, alias="NHEWW_TELEGRAM_API_URL")

    # --- who may talk to the bot ---
    chat_id: int | None = Field(None, alias="NHEWW_CHAT_ID")
    allowed_user_ids_raw: str = Field("", alias="NHEWW_ALLOWED_USER_IDS")
    # "all": every message in the group is for nheww. "mention": only @nheww and replies to nheww.
    trigger: Literal["mention", "all"] = Field("all", alias="NHEWW_TRIGGER")
    # Extra names that work after "@" besides the bot's real username (which must end in "bot").
    aliases_raw: str = Field("nheww", alias="NHEWW_ALIASES")
    # A message that is not a reply continues the previous conversation when it arrives within
    # this many minutes of it ("pix", typed right after nheww's question). 0 = never.
    follow_up_minutes: int = Field(10, ge=0, alias="NHEWW_FOLLOW_UP_MINUTES")

    # --- model ---
    llm_base_url: str = Field("https://api.deepseek.com", alias="NHEWW_LLM_BASE_URL")
    agent_model: str = Field("deepseek-flash", alias="NHEWW_AGENT_MODEL")
    vision_model: str = Field("deepseek-flash", alias="NHEWW_VISION_MODEL")
    reasoning_effort: Literal["off", "low", "high", "max"] = Field(
        "high", alias="NHEWW_REASONING_EFFORT"
    )
    max_steps: int = Field(10, alias="NHEWW_MAX_STEPS")

    # --- speech to text ---
    # "deepseek": DeepSeek's own ASR endpoint, same key as the model.
    # "openai": any OpenAI-compatible /audio/transcriptions endpoint (Groq, OpenAI, ...).
    stt_provider: Literal["deepseek", "openai"] = Field("deepseek", alias="NHEWW_STT_PROVIDER")
    stt_base_url: str = Field("https://api.groq.com/openai/v1", alias="NHEWW_STT_BASE_URL")
    stt_api_key: str = Field("", alias="NHEWW_STT_API_KEY")
    stt_model: str = Field("whisper-large-v3-turbo", alias="NHEWW_STT_MODEL")

    # --- household ---
    timezone: str = Field("America/Sao_Paulo", alias="NHEWW_TIMEZONE")
    currency: str = Field("BRL", alias="NHEWW_CURRENCY")

    # --- guard rails and scheduled messages ---
    daily_run_limit: int = Field(300, alias="NHEWW_DAILY_RUN_LIMIT")
    remind_after_hours: int = Field(12, alias="NHEWW_REMIND_AFTER_HOURS")
    expire_after_days: int = Field(7, alias="NHEWW_EXPIRE_AFTER_DAYS")
    weekly_summary: bool = Field(True, alias="NHEWW_WEEKLY_SUMMARY")
    monthly_summary: bool = Field(True, alias="NHEWW_MONTHLY_SUMMARY")

    @cached_property
    def allowed_user_ids(self) -> frozenset[int]:
        return frozenset(
            int(p) for p in self.allowed_user_ids_raw.replace(";", ",").split(",") if p.strip()
        )

    @cached_property
    def aliases(self) -> tuple[str, ...]:
        return tuple(
            p.strip().lstrip("@").lower() for p in self.aliases_raw.split(",") if p.strip()
        )

    @cached_property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def setup_mode(self) -> bool:
        """No allow-list yet: the bot only answers /id, so the ids can be discovered."""
        return not self.allowed_user_ids
