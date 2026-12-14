"""Explicit Hero client configuration."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv as _load_dotenv

from ._security import https_origin
from .exceptions import ConfigurationError

DEFAULT_TOKEN_PATH = Path.home() / ".cache" / "herohealth" / "tokens.json"
DEFAULT_OAUTH_ENDPOINT = "https://id.herohealth.com"
DEFAULT_OAUTH_CLIENT_ID = "sGNw0O6padHYWwSWIon21jt1QqEYAkmZLYUps60L"


@dataclass(frozen=True, slots=True)
class HeroClientConfig:
    """Resolved client settings with deterministic constructor precedence.

    Explicit constructor arguments override environment variables, which
    override documented defaults. When ``load_dotenv`` is enabled, a project
    ``.env`` is loaded without overriding existing process environment values.
    """

    api_url: str
    rtm_url: str
    oauth_endpoint: str
    oauth_client_id: str
    token_path: Path
    account_id: str | None
    load_dotenv: bool = True
    use_env: bool = True
    persist_tokens: bool = True
    request_timeout: float = 60.0

    def __post_init__(self) -> None:
        for label, value in (
            ("api_url", self.api_url),
            ("rtm_url", self.rtm_url),
            ("oauth_endpoint", self.oauth_endpoint),
        ):
            try:
                https_origin(value)
            except ValueError as err:
                raise ConfigurationError(f"{label} must use HTTPS") from err
        if not isinstance(self.request_timeout, (int, float)) or not math.isfinite(
            self.request_timeout
        ):
            raise ConfigurationError("request_timeout must be a finite number of seconds")
        if self.request_timeout <= 0:
            raise ConfigurationError("request_timeout must be positive")
        if not self.oauth_client_id.strip():
            raise ConfigurationError("oauth_client_id must not be empty")

    @classmethod
    def from_sources(
        cls,
        *,
        api_url: str | None = None,
        rtm_url: str | None = None,
        oauth_endpoint: str | None = None,
        oauth_client_id: str | None = None,
        token_path: Path | None = None,
        account_id: str | None = None,
        load_dotenv: bool = True,
        use_env: bool = True,
        persist_tokens: bool = True,
        request_timeout: float = 60.0,
        env: dict[str, str] | None = None,
        dotenv_path: Path | None = None,
    ) -> HeroClientConfig:
        if load_dotenv and use_env:
            _load_dotenv(dotenv_path or Path.cwd() / ".env")

        if env is not None:
            environment = env
        elif use_env:
            environment = dict(os.environ)
        else:
            environment = {}

        resolved_api = (
            api_url or environment.get("HERO_API_URL") or "https://cloud.herohealth.com/"
        ).rstrip("/") + "/"
        resolved_rtm = (
            rtm_url or environment.get("HERO_RTM_URL") or "https://rtm.herohealth.com/"
        ).rstrip("/") + "/"
        resolved_oauth = (
            oauth_endpoint or environment.get("HERO_OAUTH_ENDPOINT") or f"{DEFAULT_OAUTH_ENDPOINT}/"
        ).rstrip("/")
        resolved_client = (
            oauth_client_id or environment.get("HERO_OAUTH_CLIENT_ID") or DEFAULT_OAUTH_CLIENT_ID
        )
        resolved_token = token_path or DEFAULT_TOKEN_PATH
        resolved_account = account_id or environment.get("HERO_ACCOUNT_ID", "").strip() or None

        return cls(
            api_url=resolved_api,
            rtm_url=resolved_rtm,
            oauth_endpoint=resolved_oauth,
            oauth_client_id=resolved_client,
            token_path=resolved_token,
            account_id=resolved_account,
            load_dotenv=False,
            use_env=use_env,
            persist_tokens=persist_tokens,
            request_timeout=request_timeout,
        )

    def __repr__(self) -> str:
        account = "<set>" if self.account_id else None
        return (
            "HeroClientConfig("
            f"api_url={self.api_url!r}, "
            f"rtm_url={self.rtm_url!r}, "
            f"oauth_endpoint={self.oauth_endpoint!r}, "
            f"token_path={self.token_path!r}, "
            f"account_id={account!r}, "
            f"persist_tokens={self.persist_tokens}, "
            f"request_timeout={self.request_timeout})"
        )
