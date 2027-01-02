from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, field_validator

SERVICE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_FILE = SERVICE_DIR / "config.yaml"
DEFAULT_DOTENV_FILE = SERVICE_DIR / ".env"


def _validate_http_url(value: str) -> str:
    normalized = value.strip().rstrip("/")
    if not normalized.startswith(("http://", "https://")):
        raise ValueError("base_url 必须以 http:// 或 https:// 开头")
    return normalized


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "agent-service"
    host: str = "127.0.0.1"
    port: int = Field(default=8001, ge=1, le=65535)


class MallServiceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transport: Literal["http", "mcp"] = "http"
    base_url: str = "http://127.0.0.1:8002"
    mcp_url: str = "http://127.0.0.1:8003/mcp"
    _normalize_mcp_url = field_validator("mcp_url")(_validate_http_url)

    draft_ttl_seconds: int = Field(default=900, ge=1, le=86400)
    timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    _normalize_base_url = field_validator("base_url")(_validate_http_url)


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    base_url: str = "https://api.openai.com/v1"
    wire_api: Literal["chat_completions", "responses"] = "chat_completions"
    api_key_env: str = Field(default="OPENAI_API_KEY", min_length=1)

    _normalize_base_url = field_validator("base_url")(_validate_http_url)


class RuntimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_turns: int = Field(default=8, ge=1, le=50)
    session_db_path: Path = Path("data/conversations.sqlite3")
    tracing_enabled: bool = False
    plan_context_ttl_seconds: int = Field(default=300, ge=1, le=86400)
    plan_candidate_ttl_seconds: int = Field(default=60, ge=1, le=3600)


class FileConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: AppConfig = Field(default_factory=AppConfig)
    mall: MallServiceConfig = Field(default_factory=MallServiceConfig)
    model: ModelConfig
    runtime: RuntimeConfig = Field(default_factory=RuntimeConfig)


class Settings(BaseModel):
    app: AppConfig
    mall: MallServiceConfig
    model: ModelConfig
    runtime: RuntimeConfig
    config_path: Path
    openai_api_key: str | None = None

    @property
    def app_name(self) -> str:
        return self.app.name

    @property
    def mall_service_url(self) -> str:
        return self.mall.base_url

    @property
    def openai_model(self) -> str:
        return self.model.name

    @property
    def openai_base_url(self) -> str:
        return self.model.base_url

    @property
    def wire_api(self) -> Literal["chat_completions", "responses"]:
        return self.model.wire_api

    @property
    def session_db_path(self) -> Path:
        return self.runtime.session_db_path

    @property
    def max_turns(self) -> int:
        return self.runtime.max_turns

    @property
    def plan_context_ttl_seconds(self) -> int:
        return self.runtime.plan_context_ttl_seconds

    @property
    def plan_candidate_ttl_seconds(self) -> int:
        return self.runtime.plan_candidate_ttl_seconds


def _env_value(
    name: str,
    environ: Mapping[str, str],
    dotenv: Mapping[str, str | None],
) -> str | None:
    value = environ.get(name)
    if value is None:
        value = dotenv.get(name)
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _as_section(raw: Mapping[str, Any], key: str) -> dict[str, Any]:
    section = raw.get(key)
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        raise TypeError(f"配置项 {key} 必须是 YAML 映射")
    return dict(section)


def load_settings(
    config_path: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = DEFAULT_DOTENV_FILE,
) -> Settings:
    env = os.environ if environ is None else environ
    selected_dotenv = Path(dotenv_path) if dotenv_path is not None else None
    dotenv = (
        dotenv_values(selected_dotenv)
        if selected_dotenv is not None and selected_dotenv.exists()
        else {}
    )
    configured_path = config_path or _env_value("AGENT_CONFIG_FILE", env, dotenv)
    selected_path = Path(configured_path or DEFAULT_CONFIG_FILE)
    if not selected_path.is_absolute():
        selected_path = Path.cwd() / selected_path
    selected_path = selected_path.expanduser().resolve()

    try:
        raw = yaml.safe_load(selected_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"无法读取 YAML 配置文件: {selected_path}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"YAML 配置格式错误: {selected_path}") from exc

    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise TypeError("YAML 配置文件顶层必须是映射")

    app_data = _as_section(raw, "app")
    mall_data = _as_section(raw, "mall")
    model_data = _as_section(raw, "model")
    runtime_data = _as_section(raw, "runtime")

    env_overrides: list[tuple[dict[str, Any], str, str | None]] = [
        (app_data, "host", _env_value("AGENT_HOST", env, dotenv)),
        (app_data, "port", _env_value("AGENT_PORT", env, dotenv)),
        (mall_data, "mcp_url", _env_value("AGENT_MALL_MCP_URL", env, dotenv)),
        (mall_data, "base_url", _env_value("AGENT_MALL_SERVICE_URL", env, dotenv)),
        (model_data, "name", _env_value("AGENT_OPENAI_MODEL", env, dotenv)),
        (model_data, "base_url", _env_value("AGENT_OPENAI_BASE_URL", env, dotenv)),
    ]
    for target, key, value in env_overrides:
        if value is not None:
            target[key] = value

    config = FileConfig.model_validate(
        {
            "app": app_data,
            "mall": mall_data,
            "model": model_data,
            "runtime": runtime_data,
        }
    )

    db_path = config.runtime.session_db_path.expanduser()
    if not db_path.is_absolute() and str(db_path) != ":memory:":
        db_path = (selected_path.parent / db_path).resolve()
    runtime = config.runtime.model_copy(update={"session_db_path": db_path})

    api_key = _env_value(config.model.api_key_env, env, dotenv)
    if api_key is None:
        api_key = _env_value("AGENT_OPENAI_API_KEY", env, dotenv)

    return Settings(
        app=config.app,
        mall=config.mall,
        model=config.model,
        runtime=runtime,
        config_path=selected_path,
        openai_api_key=api_key,
    )


@lru_cache
def get_settings() -> Settings:
    return load_settings()
