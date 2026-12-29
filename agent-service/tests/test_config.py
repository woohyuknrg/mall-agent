from pathlib import Path

import pytest

from agent_service.core.config import load_settings


def write_config(path: Path) -> None:
    path.write_text(
        """
app:
  name: custom-agent
  host: 0.0.0.0
  port: 9001
mall:
  base_url: http://127.0.0.1:9102/
  timeout_seconds: 9
model:
  name: qwen-plus
  base_url: https://llm.example.com/v1/
  wire_api: responses
  api_key_env: CUSTOM_LLM_KEY
runtime:
  max_turns: 5
  session_db_path: state/chat.sqlite3
  tracing_enabled: true
""".strip(),
        encoding="utf-8",
    )


def test_yaml_config_drives_runtime_settings(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    write_config(config_path)

    settings = load_settings(
        config_path,
        environ={"CUSTOM_LLM_KEY": "test-secret"},
        dotenv_path=None,
    )

    assert settings.app_name == "custom-agent"
    assert settings.app.host == "0.0.0.0"
    assert settings.app.port == 9001
    assert settings.mall_service_url == "http://127.0.0.1:9102"
    assert settings.mall.timeout_seconds == 9
    assert settings.openai_model == "qwen-plus"
    assert settings.openai_base_url == "https://llm.example.com/v1"
    assert settings.wire_api == "responses"
    assert settings.openai_api_key == "test-secret"
    assert settings.max_turns == 5
    assert settings.runtime.tracing_enabled is True
    assert settings.session_db_path == (tmp_path / "state/chat.sqlite3").resolve()


def test_environment_overrides_yaml_for_local_orchestration(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    write_config(config_path)

    settings = load_settings(
        config_path,
        environ={
            "AGENT_MALL_SERVICE_URL": "http://127.0.0.1:9999",
            "AGENT_OPENAI_MODEL": "override-model",
            "AGENT_OPENAI_BASE_URL": "http://127.0.0.1:7777/v1",
        },
        dotenv_path=None,
    )

    assert settings.mall_service_url == "http://127.0.0.1:9999"
    assert settings.openai_model == "override-model"
    assert settings.openai_base_url == "http://127.0.0.1:7777/v1"


def test_dotenv_can_select_config_file(tmp_path: Path) -> None:
    config_path = tmp_path / "alternate.yaml"
    write_config(config_path)
    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text(
        f"AGENT_CONFIG_FILE={config_path}\nCUSTOM_LLM_KEY=from-dotenv\n",
        encoding="utf-8",
    )

    settings = load_settings(environ={}, dotenv_path=dotenv_path)

    assert settings.config_path == config_path.resolve()
    assert settings.openai_model == "qwen-plus"
    assert settings.openai_api_key == "from-dotenv"


def test_invalid_base_url_is_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "model:\n  name: demo\n  base_url: ftp://invalid\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="base_url"):
        load_settings(config_path, environ={}, dotenv_path=None)
