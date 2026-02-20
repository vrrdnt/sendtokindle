"""Configuration management for sendtokindle."""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import tomli_w

CONFIG_DIR = Path.home() / ".config" / "sendtokindle"
CONFIG_PATH = CONFIG_DIR / "config.toml"


@dataclass
class SMTPConfig:
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    use_tls: bool = True


@dataclass
class KindleConfig:
    email: str = ""


@dataclass
class OutputConfig:
    save_dir: Optional[str] = None
    suffix: str = "_fixed"


@dataclass
class AppConfig:
    smtp: SMTPConfig = field(default_factory=SMTPConfig)
    kindle: KindleConfig = field(default_factory=KindleConfig)
    output: OutputConfig = field(default_factory=OutputConfig)


def config_exists() -> bool:
    return CONFIG_PATH.exists()


def load_config() -> AppConfig:
    """Load configuration from TOML file. Returns defaults if file doesn't exist."""
    if not CONFIG_PATH.exists():
        return AppConfig()

    with open(CONFIG_PATH, "rb") as f:
        data = tomllib.load(f)

    smtp_data = data.get("smtp", {})
    kindle_data = data.get("kindle", {})
    output_data = data.get("output", {})

    return AppConfig(
        smtp=SMTPConfig(**smtp_data),
        kindle=KindleConfig(**kindle_data),
        output=OutputConfig(**output_data),
    )


def save_config(config: AppConfig) -> None:
    """Save configuration to TOML file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    data = asdict(config)
    # Remove None values to keep the TOML clean
    if data["output"]["save_dir"] is None:
        del data["output"]["save_dir"]

    with open(CONFIG_PATH, "wb") as f:
        tomli_w.dump(data, f)


def validate_config(config: AppConfig) -> list[str]:
    """Return a list of validation errors. Empty list means config is valid."""
    errors = []
    if not config.smtp.host:
        errors.append("SMTP host is not set")
    if not config.smtp.username:
        errors.append("SMTP username is not set")
    if not config.smtp.password:
        errors.append("SMTP password is not set")
    if not config.kindle.email:
        errors.append("Kindle email is not set")
    return errors
