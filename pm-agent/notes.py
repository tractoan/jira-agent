"""Ghi chú / nhắc nhở cá nhân, lưu local trong notes.json (không đồng bộ lên Jira).

Mỗi ghi chú: {"id", "text", "due" (YYYY-MM-DD, tuỳ chọn), "time" (HH:MM, tuỳ chọn), "people", "issues",
              "project", "product", "created", "done", "done_at", "notified"}
Nhắc nhở hiện ở: đầu khung chat web, system prompt (câu hỏi "hôm nay cần làm gì"), báo cáo sáng,
và tin nhắn Mattermost đúng giờ (nếu bật Mattermost và ghi chú có giờ).
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime
from pathlib import Path

PATH = Path(__file__).with_name("notes.json")
_lock = threading.Lock()


def _load() -> dict:
    if not PATH.exists():
        return {"notes": []}
    try:
        return json.loads(PATH.read_text("utf-8-sig"))
    except ValueError as e:
        raise ValueError(f"notes.json đang lỗi cú pháp ({e}); sửa tay trước") from None


def _save(d: dict):
    tmp = PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PATH)


def _check_date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s.strip()).isoformat()
    except ValueError:
        raise ValueError(f"Ngày '{s}' không hợp lệ, cần dạng YYYY-MM-DD (hãy tự quy đổi 'mai', 'thứ 2 tuần sau'...)")


def _check_time(s: str | None) -> str | None:
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[:hH.]?(\d{2})?", s.strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        raise ValueError(f"Giờ '{s}' không hợp lệ, cần dạng HH:MM")
    return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"


# ---------------- thao tác ----------------
def add(text: str, due=None, time=None, people=None, issues=None, project=None, product=None) -> dict:
    if not (text or "").strip():
        raise ValueError("Nội dung ghi chú trống")
    with _lock:
        d = _load()
        note = {"id": max([n["id"] for n in d["notes"]] or [0]) + 1, "text": text.strip(),
                "due": _check_date(due), "time": _check_time(time),
                "people": people or [], "issues": [i.upper() for i in issues or []],
                "project": project, "product": product,
                "created": datetime.now().isoformat(timespec="minutes"), "done": False}
        if note["time"] and not note["due"]:
            note["due"] = date.today().isoformat()
        d["notes"].append({k: v for k, v in note.items() if v not in (None, [], "")} | {"done": False})
        _save(d)
    return note


def update(note_id: int, text=None, due=None, time=None, done=None) -> dict:
    with _lock:
        d = _load()
        n = next((x for x in d["notes"] if x["id"] == int(note_id)), None)
        if not n:
            raise ValueError(f"Không có ghi chú #{note_id}")
        if text:
            n["text"] = text.strip()
        if due is not None:
            n["due"] = _check_date(due)
            n.pop("notified", None)
        if time is not None:
            n["time"] = _check_time(time)
            n.pop("notified", None)
        if done is not None:
            n["done"] = bool(done)
            if done:
                n["done_at"] = datetime.now().isoformat(timespec="minutes")
            else:
                n.pop("done_at", None)
        _save(d)
        return n


def delete(ids: list[int]) -> list[int]:
    with _lock:
        d = _load()
        ids = {int(i) for i in ids}
        gone = [n["id"] for n in d["notes"] if n["id"] in ids]
        d["notes"] = [n for n in d["notes"] if n["id"] not in ids]
        _save(d)
        return gone


def find(when: str = "open", query: str | None = None, person=None, project=None, product=None, issue=None) -> list[dict]:
    """when: due (đến hạn hôm nay + quá hạn) | upcoming (sắp tới) | nodate | open (mọi việc chưa xong) | done | all"""
    today = date.today().isoformat()
    out = []
    for n in _load()["notes"]:
        if when == "done" and not n.get("done"):
            continue
        if when not in ("done", "all") and n.get("done"):
            continue
        if when == "due" and not (n.get("due") and n["due"] <= today):
            continue
        if when == "upcoming" and not (n.get("due") and n["due"] > today):
            continue
        if when == "nodate" and n.get("due"):
            continue
        if query and query.lower() not in n["text"].lower():
            continue
        if person and person not in n.get("people", []):
            continue
        if project and project != n.get("project"):
            continue
        if product and product != n.get("product"):
            continue
        if issue and issue.upper() not in n.get("issues", []):
            continue
        out.append(n)
    out.sort(key=lambda n: (n.get("due") or "9999", n.get("time") or "99", n["id"]))
    return out


def due_today() -> list[dict]:
    try:
        return find("due")
    except ValueError:
        return []


def fmt(n: dict) -> str:
    today = date.today().isoformat()
    when = ""
    if n.get("due"):
        when = ("QUÁ HẠN " if n["due"] < today else "hôm nay " if n["due"] == today else "") + n["due"]
        when += f" {n['time']}" if n.get("time") else ""
    refs = ", ".join(n.get("issues", []) + n.get("people", []) + [x for x in (n.get("project"), n.get("product")) if x])
    return f"#{n['id']} " + (f"[{when}] " if when else "") + n["text"] + (f" ({refs})" if refs else "")


def prompt_block() -> str:
    try:
        due, opened = find("due"), find("open")
    except ValueError as e:
        return f"GHI CHÚ: {e}"
    lines = []
    if due:
        lines.append("NHẮC NHỞ ĐẾN HẠN của người dùng (nhắc khi họ hỏi hôm nay cần làm gì / báo cáo): "
                     + "; ".join(fmt(n) for n in due[:10]))
    rest = len(opened) - len(due)
    if rest > 0:
        lines.append(f"Còn {rest} ghi chú chưa đến hạn / không có hạn (dùng note_list để xem).")
    return "\n".join(lines)


# ---------------- nhắc đúng giờ qua Mattermost ----------------
def due_for_ping(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    return [n for n in due_today() if n.get("time") and not n.get("notified")
            and (n["due"] < today or n["time"] <= hm)]


def mark_notified(note_id: int):
    with _lock:
        d = _load()
        for n in d["notes"]:
            if n["id"] == note_id:
                n["notified"] = True
        _save(d)


def start_reminder_loop():
    """web.py: mỗi phút kiểm tra ghi chú có giờ; đến giờ thì nhắn riêng Mattermost cho chính người dùng."""
    import config
    if not config.MM_CONFIGURED:
        return

    def loop():
        import time as _t
        while True:
            try:
                pending = due_for_ping()
                if pending:
                    import roles
                    from directory import directory
                    from mattermost_client import MattermostClient
                    mm = MattermostClient()
                    for n in pending:
                        mm.dm(directory.mm_username(roles.me()), f":alarm_clock: **Nhắc nhở**: {fmt(n)}")
                        mark_notified(n["id"])
            except Exception as e:
                print(f"[nhắc nhở] lỗi: {e}")
            _t.sleep(60)
    threading.Thread(target=loop, daemon=True, name="reminders").start()
