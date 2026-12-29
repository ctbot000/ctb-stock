"""Settings, each from an environment variable such as CTB_STOCK_PORT."""

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CTB_STOCK_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Path("data")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # "naver" for real prices, "demo" for made-up ones that need no network.
    feed: Literal["naver", "demo"] = "naver"
    starting_krw: Decimal = Field(Decimal(10_000_000), ge=0)
    starting_usd: Decimal = Field(Decimal(10_000), ge=0)
    # Whether visitors can make an account.
    sign_up: bool = True
    # Set when served over HTTPS, so that sign-ins are never sent without it.
    secure_cookies: bool = False
