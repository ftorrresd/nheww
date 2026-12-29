"""Runtime configuration, read from the environment (or a local .env file)."""

from __future__ import annotations

from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# When the nightly copy is made, on the household's clock (NHEWW_TIMEZONE).
BACKUP_HOUR = 3
# The folders restore.py leaves what was there in, next to the database.
ASIDE = "before-restore-"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "NHEWW_TIMEZONE=" in .env means "not set"
        extra="ignore",  # a settings file may still have settings that no longer exist
        populate_by_name=True,
    )

    # --- the database: one SQLite file, created on the first start ---
    database: Path = Field(Path("data/nheww.db"), alias="NHEWW_DATABASE")
    # A copy of it every day at BACKUP_HOUR, kept this many days, in backup_dir (by default
    # the folder "backups" next to the database).
    backup: bool = Field(True, alias="NHEWW_BACKUP")
    backup_dir: Path | None = Field(None, alias="NHEWW_BACKUP_DIR")
    backup_keep_days: int = Field(30, ge=1, alias="NHEWW_BACKUP_KEEP_DAYS")
    # The "Desktop app" client of the owner's Google project (docs/SERVER.md). `nheww backup-setup`
    # uses it, and from then on every copy goes to Google Drive too.
    google_client_id: str = Field("", alias="NHEWW_GOOGLE_CLIENT_ID")
    google_client_secret: str = Field("", alias="NHEWW_GOOGLE_CLIENT_SECRET", repr=False)
    google_url: str = Field("", alias="NHEWW_GOOGLE_URL")  # a stand-in for Google, for the tests

    # --- secrets ---
    deepseek_api_key: str = Field("", alias="DEEPSEEK_API_KEY")

    # --- the app's address ---
    # The name people open the app at. Dev mode does not use it.
    address: str = Field("", alias="NHEWW_ADDRESS")
    # Where the program listens, for HTTP. By default only this computer reaches it.
    host: str = Field("127.0.0.1", alias="NHEWW_HOST")
    port: int = Field(8000, ge=0, le=65535, alias="NHEWW_PORT")  # 0 = any free one
    # The proxy that ends HTTPS in front of nheww: its address or network. Only its word is taken
    # for who the client is, which is what limits wrong passwords. Empty = there is none.
    trusted_proxies: str = Field("", alias="NHEWW_TRUSTED_PROXIES")

    # --- conversations ---
    # How long nheww waits for an answer that holds up no entry (a pending one waits for ever). A
    # thread it is waiting on and its question are forgotten this many minutes after nheww's last
    # message in it. A thread that was settled is shown to the model for as long, as background to the person's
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
    # The household's clock: what "hoje" means, the day of each entry, and when the daily
    # backup is taken (the hour is at the top of this file).
    timezone: str = Field("America/Manaus", alias="NHEWW_TIMEZONE")
    currency: str = Field("BRL", alias="NHEWW_CURRENCY")

    # --- guard rails ---
    daily_run_limit: int = Field(300, alias="NHEWW_DAILY_RUN_LIMIT")
    # While the model has no credits, how often the queue is tried again.
    credit_retry_seconds: int = Field(60, ge=5, alias="NHEWW_CREDIT_RETRY_SECONDS")
    # People are warned when less than this is left, in the currency of the account with the
    # provider. 0 = never.
    low_credits: Decimal = Field(Decimal("1.00"), ge=0, alias="NHEWW_LOW_CREDITS")

    @cached_property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def files(self) -> Path:
        """Where the files people sent are kept (files.py)."""
        return self.database.parent / "files"

    @property
    def backups(self) -> Path:
        """Where the daily copies of the database go."""
        return self.backup_dir or self.database.parent / "backups"

    @property
    def backup_key(self) -> Path:
        """The half of the recovery key that only closes copies (copies.py)."""
        return self.database.parent / "backup-key.txt"

    @property
    def google_approval(self) -> Path:
        """The owner's approval to use Google Drive (drive.py). It is a secret, and in no copy."""
        return self.database.parent / "google-drive.json"

    @property
    def restoring(self) -> Path:
        """What a restore got ready and has not put in place yet (restore.py)."""
        return self.database.parent / "restore"

    @property
    def incoming(self) -> Path:
        """Copies that came from the owner's computer, to be restored (backup_commands.py)."""
        return self.database.parent / "incoming"
