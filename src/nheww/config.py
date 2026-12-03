"""Runtime configuration, read from the environment (or a local .env file)."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_KEY_LENGTH = 4

# When the reports go out, on the household's clock (NHEWW_TIMEZONE).
DAILY_HOUR = 10  # every day at 10:00
MONTHLY_HOUR = 15  # the 1st of the month at 15:00
WEEKLY_HOUR = 16  # Mondays at 16:00
# When the daily backup of the database is taken, on the same clock.
BACKUP_HOUR = 3


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "NHEWW_TIMEZONE=" in .env means "not set"
        extra="ignore",
        populate_by_name=True,
    )

    # --- the database: one SQLite file, created on the first start ---
    database: Path = Field(Path("data/nheww.db"), alias="NHEWW_DATABASE")
    # A copy of it every day at BACKUP_HOUR, kept this many days, in backup_dir (by default
    # the folder "backups" next to the database).
    backup: bool = Field(True, alias="NHEWW_BACKUP")
    backup_dir: Path | None = Field(None, alias="NHEWW_BACKUP_DIR")
    backup_keep_days: int = Field(30, ge=1, alias="NHEWW_BACKUP_KEEP_DAYS")

    # --- secrets ---
    telegram_bot_token: str = Field("", alias="TELEGRAM_BOT_TOKEN")
    deepseek_api_key: str = Field("", alias="DEEPSEEK_API_KEY")
    # What a person types to be let in, and again to authorize a destructive operation.
    # Compared by the program (upper and lower case are the same: phones capitalise the first
    # letter of a message), never shown to the model, never stored in the database.
    access_key: str = Field("", alias="NHEWW_ACCESS_KEY")

    # Only for a self-hosted Bot API server or for tests; empty = Telegram's own servers.
    telegram_api_url: str | None = Field(None, alias="NHEWW_TELEGRAM_API_URL")

    # --- conversations ---
    # How long nheww waits for an answer. A thread it is waiting on, its question and a pending
    # authorization are all forgotten this many minutes after nheww's last message in it. A
    # thread that was settled is shown to the model for as long, as background to the person's
    # next messages, which may follow it up.
    thread_minutes: int = Field(10, ge=1, alias="NHEWW_THREAD_MINUTES")

    # --- model ---
    llm_base_url: str = Field("https://api.deepseek.com", alias="NHEWW_LLM_BASE_URL")
    agent_model: str = Field("deepseek-flash", alias="NHEWW_AGENT_MODEL")
    vision_model: str = Field("deepseek-flash", alias="NHEWW_VISION_MODEL")
    router_model: str = Field("deepseek-flash", alias="NHEWW_ROUTER_MODEL")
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
    # The household's clock: what "hoje" means, the day of each entry, and when the reports go
    # out (the hours are at the top of this file).
    timezone: str = Field("America/Manaus", alias="NHEWW_TIMEZONE")
    currency: str = Field("BRL", alias="NHEWW_CURRENCY")

    # --- guard rails and scheduled reports ---
    daily_run_limit: int = Field(300, alias="NHEWW_DAILY_RUN_LIMIT")
    daily_summary: bool = Field(True, alias="NHEWW_DAILY_SUMMARY")
    weekly_summary: bool = Field(True, alias="NHEWW_WEEKLY_SUMMARY")
    monthly_summary: bool = Field(True, alias="NHEWW_MONTHLY_SUMMARY")
    # While the model has no credits, how often the queue is tried again.
    credit_retry_seconds: int = Field(60, ge=5, alias="NHEWW_CREDIT_RETRY_SECONDS")

    @cached_property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def backups(self) -> Path:
        """Where the daily copies of the database go."""
        return self.backup_dir or self.database.parent / "backups"

    @property
    def place(self) -> str:
        """The household's clock as people call it: "Manaus" for America/Manaus."""
        return self.timezone.rsplit("/", 1)[-1].replace("_", " ")

    @property
    def access_key_problem(self) -> str | None:
        """Why the access key cannot be used, or None when it can."""
        key = self.access_key.strip()
        if not key:
            return "NHEWW_ACCESS_KEY is not set"
        if len(key) < MIN_KEY_LENGTH:
            return f"NHEWW_ACCESS_KEY must have at least {MIN_KEY_LENGTH} characters"
        if key.startswith("/"):
            return "NHEWW_ACCESS_KEY cannot start with '/': Telegram would read it as a command"
        return None
