"""Kiểm tra kết nối LiteLLM: liệt kê model, thử chat, thử function calling.

    python check_llm.py
"""
from __future__ import annotations

import json
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import requests


def main():
    # Chỉ nạp phần LLM của cấu hình, không bắt buộc Jira/Gitea
    import os
    from pathlib import Path
    env = Path(__file__).with_name(".env")
    if env.exists():
        for line in env.read_text("utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    path = os.environ.get("LLM_CHAT_PATH", "/chat/completions")
    key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")
    verify = os.environ.get("VERIFY_SSL", "true").lower() != "false"
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    print(f"LiteLLM: {base}   model: {model}\n")

    # 1. Danh sách model
    try:
        r = requests.get(f"{base}/models", headers=h, timeout=30, verify=verify)
        r.raise_for_status()
        names = [m["id"] for m in r.json().get("data", [])]
        print("[1] Model key này được dùng:", *[f"    - {n}" for n in names], sep="\n")
        if model not in names:
            print(f"    ✗ LLM_MODEL='{model}' không có trong danh sách -> sửa .env cho khớp một tên ở trên.")
            sys.exit(1)
        print("    ✓ Model hợp lệ\n")
    except Exception as e:
        print(f"[1] ✗ Không lấy được /models: {e}\n    Kiểm tra LLM_BASE_URL (thử thêm/bớt /v1) và LLM_API_KEY.")
        sys.exit(1)

    # 2. Chat thường
    def chat(body):
        r = requests.post(f"{base}{path}", headers=h, json={"model": model, "stream": False, **body}, timeout=300, verify=verify)
        if r.status_code >= 400:
            raise RuntimeError(f"{r.status_code}: {r.text[:400]}")
        return r.json()["choices"][0]["message"]

    try:
        m = chat({"messages": [{"role": "user", "content": "Trả lời đúng một từ: xin chào"}]})
        print(f"[2] ✓ Chat OK: {(m.get('content') or '')[:80]!r}\n")
    except Exception as e:
        print(f"[2] ✗ Chat lỗi: {e}")
        sys.exit(1)

    # 3. Function calling — điều kiện bắt buộc để agent hoạt động
    tool = {"type": "function", "function": {
        "name": "jira_get_issue", "description": "Xem chi tiết issue Jira",
        "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}}}
    try:
        m = chat({"messages": [{"role": "user", "content": "Xem giúp issue ABC-12"}], "tools": [tool]})
        calls = m.get("tool_calls") or []
        if calls and calls[0]["function"]["name"] == "jira_get_issue":
            args = calls[0]["function"]["arguments"]
            print(f"[3] ✓ Function calling OK: jira_get_issue({args})")
            print("\nSẵn sàng: chạy `python main.py`.")
        else:
            print("[3] ✗ Model trả lời bằng chữ thay vì gọi công cụ:")
            print("    ", json.dumps(m, ensure_ascii=False)[:300])
            print("    -> Xem mục 'LiteLLM' trong README (nhờ admin dùng tiền tố ollama_chat/).")
            sys.exit(1)
    except Exception as e:
        print(f"[3] ✗ Lỗi khi gửi tools: {e}\n    -> Xem mục 'LiteLLM' trong README.")
        sys.exit(1)


if __name__ == "__main__":
    main()
