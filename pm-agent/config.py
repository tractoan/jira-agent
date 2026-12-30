"""Đọc cấu hình từ file .env (không cần thư viện ngoài)."""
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


ENV_PATH = Path(__file__).with_name(".env")


def save_env(key: str, value: str) -> None:
    """Ghi / sửa một dòng KEY=VALUE trong .env (giữ nguyên các dòng khác) và cập nhật cấu hình đang chạy."""
    lines = ENV_PATH.read_text("utf-8-sig").splitlines() if ENV_PATH.exists() else []
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key and not line.lstrip().startswith("#"):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    tmp = ENV_PATH.with_suffix(".env.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    tmp.replace(ENV_PATH)
    os.environ[key] = value
    globals()[key] = value.rstrip("/") if key.endswith("_URL") else value


PY_TESTED = ((3, 9), (3, 13))    # các phiên bản Python đã chạy thử đầy đủ


def python_warning() -> str | None:
    """Cảnh báo khi Python nằm ngoài khoảng đã kiểm thử (chỉ cảnh báo, không chặn)."""
    v = sys.version_info[:2]
    if PY_TESTED[0] <= v <= PY_TESTED[1]:
        return None
    lo, hi = (".".join(map(str, x)) for x in PY_TESTED)
    return (f"⚠ Đang chạy Python {v[0]}.{v[1]}; trợ lý được kiểm thử trên Python {lo} đến {hi}. "
            + ("Hãy cài bản mới hơn." if v < PY_TESTED[0] else "Nếu gặp lỗi, hãy dùng Python 3.12 hoặc 3.13."))


def _get(name: str, default: str | None = None, required: bool = False) -> str:
    val = os.environ.get(name, default)
    if required and not val:
        raise SystemExit(f"Thiếu cấu hình bắt buộc: {name} (xem .env.example)")
    return val or ""


# --- LLM (Ollama / Open WebUI / bất kỳ endpoint tương thích OpenAI) ---
LLM_BASE_URL = _get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
LLM_CHAT_PATH = _get("LLM_CHAT_PATH", "/chat/completions")
LLM_API_KEY = _get("LLM_API_KEY", "")
LLM_MODEL = _get("LLM_MODEL", "qwen3.6-27b")
LLM_TEMPERATURE = float(_get("LLM_TEMPERATURE", "0.2"))
LLM_TIMEOUT = int(_get("LLM_TIMEOUT", "300"))

# --- Jira Server 7.10.2: REST API v2, Basic auth (bản 7.x chưa có Personal Access Token) ---
JIRA_URL = _get("JIRA_URL", required=True).rstrip("/")
JIRA_USER = _get("JIRA_USER", required=True)
JIRA_PASSWORD = _get("JIRA_PASSWORD", required=True)
JIRA_DEFAULT_PROJECT = _get("JIRA_DEFAULT_PROJECT", "")
# Trường ngày bắt đầu / kết thúc (thường là custom field của plugin Gantt/kế hoạch, vd customfield_10300).
# Để trống = tự dò theo tên trường ("Start date", "Ngày bắt đầu"...). Chạy: py check_jira_fields.py để xem.
JIRA_START_DATE_FIELD = _get("JIRA_START_DATE_FIELD", "")
JIRA_END_DATE_FIELD = _get("JIRA_END_DATE_FIELD", "")        # để trống = tự dò; không có thì chỉ dùng Due Date
JIRA_DATE_FIELDS_AUTO = _get("JIRA_DATE_FIELDS_AUTO", "true").lower() != "false"
# Trường Sprint của Jira Software: để trống = tự dò (kiểu com.pyxis.greenhopper.jira:gh-sprint)
JIRA_SPRINT_FIELD = _get("JIRA_SPRINT_FIELD", "")
# Trường Program Increment (ID customfield_xxxxx hoặc tên). Trống = tự dò theo tên "Program Increment" / "PI"
JIRA_PI_FIELD = _get("JIRA_PI_FIELD", "")
SPRINT_WARN_DAYS = int(_get("SPRINT_WARN_DAYS", "2"))   # sprint còn <= N ngày mà việc chưa xong -> cảnh báo
JIRA_DEFAULT_START_TODAY = _get("JIRA_DEFAULT_START_TODAY", "true").lower() != "false"   # có hạn mà không nói ngày bắt đầu -> hôm nay

# --- Gitea: REST API v1, token ---
GITEA_URL = _get("GITEA_URL", required=True).rstrip("/")
GITEA_TOKEN = _get("GITEA_TOKEN", required=True)
# Danh sách repo cần giám sát, dạng owner/repo, phân tách bằng dấu phẩy. Để trống = tự lấy mọi repo token truy cập được.
GITEA_REPOS = [r.strip() for r in _get("GITEA_REPOS", "").split(",") if r.strip()]

# --- Giám sát ---
STALE_DAYS = int(_get("STALE_DAYS", "3"))          # issue đang làm mà không có commit quá N ngày => cảnh báo
COMMIT_SCAN_LIMIT = int(_get("COMMIT_SCAN_LIMIT", "200"))  # số commit gần nhất quét mỗi repo
VERIFY_SSL = _get("VERIFY_SSL", "true").lower() != "false"
# PROXY_BYPASS=true: bỏ qua proxy hệ thống (Internet Options / HTTP_PROXY) khi gọi Jira, Gitea, LiteLLM, Mattermost nội bộ.
# Hay cần trên Windows: trình duyệt mở được Jira nhưng Python báo ConnectTimeout.
# (Không đặt tên biến kết thúc bằng _PROXY vì Python sẽ hiểu nhầm là địa chỉ proxy.)
USE_SYSTEM_PROXY = _get("PROXY_BYPASS", "false").lower() != "true"
CONNECT_TIMEOUT = float(_get("CONNECT_TIMEOUT", "10"))   # giây chờ mở kết nối; quá thì báo lỗi sớm

# --- Mattermost (tuỳ chọn) ---
# MM_ENABLED=false: tắt hẳn Mattermost (agent không thấy công cụ nhắn tin, không tự thông báo).
# true / để trống: bật nếu đã điền đủ MM_URL + tài khoản (hoặc token).
MM_ENABLED = _get("MM_ENABLED", "true").strip().lower() not in ("false", "0", "no", "off")
MM_URL = _get("MM_URL", "").rstrip("/")
# Cách 1: đăng nhập bằng tài khoản (khi Mattermost không cho dùng token). Nên tạo một user riêng, vd "tro-ly-jira".
MM_USER = _get("MM_USER", "")
MM_PASSWORD = _get("MM_PASSWORD", "")
# Cách 2: token của bot account / personal access token (nếu Mattermost cho phép). Có token thì dùng token.
MM_TOKEN = _get("MM_TOKEN", "")
MM_CONFIGURED = MM_ENABLED and bool(MM_URL and (MM_TOKEN or (MM_USER and MM_PASSWORD)))
MM_TEAM = _get("MM_TEAM", "")                   # team mặc định khi ghi tên kênh không kèm team
MM_NOTIFY_ON_CHANGE = _get("MM_NOTIFY_ON_CHANGE", "true").lower() != "false"   # tự nhắn khi giao/sửa/chuyển/bình luận
MM_MAX_RECIPIENTS = int(_get("MM_MAX_RECIPIENTS", "30"))

# Giao diện web: hiện tab Giám sát hay không. Trống = theo vai trò (Scrum Master ẩn, vai trò khác hiện); true / false = cố định
UI_SHOW_MONITOR = _get("UI_SHOW_MONITOR", "")


def perf_warnings() -> bool:
    """Cảnh báo / so sánh / xếp hạng hiệu suất THEO TỪNG NGƯỜI (ai quá hạn nhiều nhất, ai đang kẹt, số cảnh báo của
    từng người...). MẶC ĐỊNH TẮT: chỉ bật khi PERFORMANCE_WARNINGS=true. Cờ trên từng việc luôn giữ."""
    return _get("PERFORMANCE_WARNINGS", "false").strip().lower() in ("1", "true", "yes", "on", "bật", "bat", "có", "co")

# --- Confluence (lịch sprint) ---
CONFLUENCE_URL = _get("CONFLUENCE_URL", "").rstrip("/")            # vd http://confluence.local:8090 (tự suy từ link trang nếu trống)
CONFLUENCE_PAGE = _get("CONFLUENCE_PAGE", "")                      # link trang chứa bảng lịch sprint (hoặc pageId)
CONFLUENCE_USER = _get("CONFLUENCE_USER", "")
CONFLUENCE_PASSWORD = _get("CONFLUENCE_PASSWORD", "")
CALENDAR_SYNC_TIME = _get("CALENDAR_SYNC_TIME", "06:30")           # giờ đồng bộ lịch sprint hằng ngày
CALENDAR_VISION = _get("CALENDAR_VISION", "true").lower() != "false"   # bảng là ẢNH -> nhờ LLM (qwen3.6 đọc ảnh) trích dữ liệu
SCHEDULE_WORKDAYS = _get("SCHEDULE_WORKDAYS", "true").lower() != "false"  # "trước N ngày" tính theo ngày làm việc (bỏ T7, CN)
SCHEDULE_GRACE_HOURS = float(_get("SCHEDULE_GRACE_HOURS", "12"))   # máy tắt lúc tới giờ: còn trong N giờ thì vẫn gửi bù

# --- Người dùng agent ---
ME = _get("ME", "")            # username Jira của bạn; để trống = JIRA_USER (khuyên dùng tài khoản Jira của chính bạn)
ME_ROLE = _get("ME_ROLE", "").strip().lower()   # teamlead (pm) / leader (lead) / sm / dev; trống = tự xác định theo danh bạ

# --- Danh bạ tự đồng bộ từ Jira ---
DIRECTORY_SYNC_HOURS = float(_get("DIRECTORY_SYNC_HOURS", "12"))   # 0 = tắt tự đồng bộ
DIRECTORY_SYNC_PROJECTS = [x.strip() for x in _get("DIRECTORY_SYNC_PROJECTS", "").split(",") if x.strip()]
DIRECTORY_SYNC_GROUPS = [x.strip() for x in _get("DIRECTORY_SYNC_GROUPS", "").split(",") if x.strip()]

# Ánh xạ tài khoản Jira -> Gitea (nếu tên khác nhau). Ví dụ: {"nguyenvana": "anv"}
_user_map_file = Path(__file__).with_name("user_map.json")
USER_MAP: dict[str, str] = json.loads(_user_map_file.read_text("utf-8-sig")) if _user_map_file.exists() else {}
