"""Gọi LLM qua LiteLLM (chuẩn OpenAI) — chỉ dùng cho AI review."""
from __future__ import annotations

import re

import requests

import config


def chat(prompt: str) -> str:
    if not config.LLM_BASE_URL:
        raise RuntimeError("Chưa cấu hình LLM_BASE_URL")
    headers = {"Content-Type": "application/json"}
    if config.LLM_API_KEY:
        headers["Authorization"] = f"Bearer {config.LLM_API_KEY}"
    r = requests.post(f"{config.LLM_BASE_URL}{config.LLM_CHAT_PATH}", headers=headers,
                      timeout=config.LLM_TIMEOUT, verify=config.VERIFY_SSL, json={
                          "model": config.LLM_MODEL, "temperature": config.LLM_TEMPERATURE, "stream": False,
                          "messages": [{"role": "user", "content": prompt}]})
    if r.status_code >= 400:
        raise RuntimeError(f"LLM lỗi {r.status_code}: {r.text[:300]}")
    text = r.json()["choices"][0]["message"].get("content") or ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
