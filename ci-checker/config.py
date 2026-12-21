"""Cấu hình cho ci-checker. Trên Jenkins, các giá trị đến từ environment + Credentials;
khi chạy thử trên máy có thể đặt trong file .env cạnh script."""
from __future__ import annotations

import json
import os
import sys

# Windows: console/Jenkins mặc định cp1252/cp1258 -> in tiếng Việt, ký tự ⚠ ✔ sẽ lỗi. Ép UTF-8.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
from pathlib import Path


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_env(Path(__file__).with_name(".env"))


def _get(name: str, default: str | None = None, required: bool = False) -> str:
    val = os.environ.get(name, default)
    if required and not val:
        raise SystemExit(f"Thiếu cấu hình bắt buộc: {name}")
    return val or ""


# Jira Server 7.10.2 — Basic auth
JIRA_URL = _get("JIRA_URL", required=True).rstrip("/")
JIRA_USER = _get("JIRA_USER", required=True)
JIRA_PASSWORD = _get("JIRA_PASSWORD", required=True)
JIRA_DEFAULT_PROJECT = _get("JIRA_DEFAULT_PROJECT", "")

# Gitea — token cần quyền ghi repository nếu bật CI_GITEA_STATUS
GITEA_URL = _get("GITEA_URL", required=True).rstrip("/")
GITEA_TOKEN = _get("GITEA_TOKEN", "")

# LLM qua LiteLLM — chỉ cần khi CI_AI_REVIEW=true
LLM_BASE_URL = _get("LLM_BASE_URL", "").rstrip("/")
LLM_CHAT_PATH = _get("LLM_CHAT_PATH", "/chat/completions")
LLM_API_KEY = _get("LLM_API_KEY", "")
LLM_MODEL = _get("LLM_MODEL", "qwen3.6-27b")
LLM_TEMPERATURE = float(_get("LLM_TEMPERATURE", "0.2"))
LLM_TIMEOUT = int(_get("LLM_TIMEOUT", "300"))

VERIFY_SSL = _get("VERIFY_SSL", "true").lower() != "false"

_user_map_file = Path(__file__).with_name("user_map.json")
USER_MAP: dict[str, str] = json.loads(_user_map_file.read_text("utf-8-sig")) if _user_map_file.exists() else {}

# Danh bạ dùng chung với pm-agent (chép directory.json sang repo ci-checker): đối chiếu người commit qua email / tên Gitea
_dir_file = Path(__file__).with_name("directory.json")
MEMBERS: list[dict] = json.loads(_dir_file.read_text("utf-8-sig")).get("members", []) if _dir_file.exists() else []
for _m in MEMBERS:
    if _m.get("gitea"):
        USER_MAP.setdefault(_m["username"], _m["gitea"])
