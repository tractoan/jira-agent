"""Soạn và gửi tin Mattermost: thông báo thay đổi task, tin nhắn tự do, giục tiến độ.

Mọi tin được soạn thành "kế hoạch gửi" (plan) TRƯỚC khi hỏi xác nhận, để người dùng thấy đúng nội dung sẽ gửi:
  plan = {"dms": [{"to": <jira username>, "text": ...}], "posts": [{"channel": <ref>, "text": ...}]}
"""
from __future__ import annotations

import config
from directory import directory


def enabled() -> bool:
    return config.MM_CONFIGURED


def link(key: str) -> str:
    return f"[{key}]({config.JIRA_URL}/browse/{key})"


def name(username: str | None) -> str:
    m = directory.member(username or "") or {}
    return m.get("display_name") or username or "?"


def mention(username: str) -> str:
    return "@" + directory.mm_username(username)


def sender() -> str:
    import roles
    return name(roles.me())


# ---------------- thông báo thay đổi task ----------------
def change_plan(event: str, assignee: str | None, issue: dict, **extra) -> dict | None:
    """event: created | assigned | updated | transitioned | commented. issue cần key (hoặc '{key}'), summary."""
    import roles
    if not (enabled() and config.MM_NOTIFY_ON_CHANGE and assignee) or assignee.lower() == roles.me().lower():
        return None
    who, k, summ = sender(), link(issue.get("key") or "{key}"), issue.get("summary", "")
    if event == "created":
        meta = " · ".join(x for x in (extra.get("priority") and f"Ưu tiên: {extra['priority']}",
                                       extra.get("start_date") and f"Bắt đầu: {extra['start_date']}",
                                       extra.get("duedate") and f"Hạn: {extra['duedate']}") if x)
        text = f":pushpin: **{who}** vừa giao cho bạn {k}: **{summ}**" + (f"\n{meta}" if meta else "")
    elif event == "assigned":
        text = f":pushpin: **{who}** vừa chuyển cho bạn {k}: **{summ}**"
    elif event == "updated":
        changes = ", ".join(f"{lbl}: **{extra[f]}**" for f, lbl in
                            (("start_date", "bắt đầu"), ("duedate", "hạn mới"), ("priority", "ưu tiên"), ("summary", "tiêu đề")) if extra.get(f))
        text = f":pencil2: **{who}** đã cập nhật {k} — {summ}" + (f"\n{changes}" if changes else "")
    elif event == "transitioned":
        text = f":arrows_counterclockwise: **{who}** đã chuyển {k} — {summ} sang **{extra.get('to_status')}**"
    elif event == "commented":
        body = (extra.get("body") or "").strip().replace("\n", "\n> ")
        text = f":speech_balloon: **{who}** bình luận trên {k} — {summ}:\n> {body[:800]}"
    else:
        return None
    return {"dms": [{"to": assignee, "text": text}], "posts": []}


# ---------------- tin nhắn tự do ----------------
def message_plan(message: str, users: list[str], channel: dict | None, mention_users: list[str],
                 issue: dict | None = None) -> dict:
    head = f"**{sender()}**: "
    if issue:
        head += f"(về {link(issue['key'])} — {issue.get('summary', '')})\n"
    if channel:
        tags = " ".join(mention(u) for u in mention_users)
        return {"dms": [], "posts": [{"channel": channel["ref"], "text": (tags + "\n" if tags else "") + head + message}]}
    return {"dms": [{"to": u, "text": head + message} for u in users], "posts": []}


# ---------------- giục tiến độ ----------------
def _issue_line(i: dict) -> str:
    flags = "; ".join(i.get("flags") or []) or i.get("status", "")
    due = f" · hạn {i['duedate']}" if i.get("duedate") else ""
    return f"- {link(i['key'])} {i.get('summary', '')}{due} — _{flags}_"


def nudge_plan(by_user: dict[str, list[dict]], note: str | None, channel: dict | None) -> dict:
    who = sender()
    tail = (f"\n{note}" if note else "") + "\nNếu đang vướng gì, trả lời tin này hoặc cập nhật trên Jira giúp mình nhé."
    if channel:
        parts = [f":alarm_clock: **Nhắc tiến độ** từ {who}:"]
        for u, issues in by_user.items():
            parts.append(f"\n{mention(u)}\n" + "\n".join(_issue_line(i) for i in issues))
        return {"dms": [], "posts": [{"channel": channel["ref"], "text": "\n".join(parts) + "\n" + tail}]}
    return {"dms": [{"to": u, "text": f":alarm_clock: Chào {name(u)}, {who} nhắc tiến độ các việc sau:\n"
                     + "\n".join(_issue_line(i) for i in issues) + "\n" + tail}
                    for u, issues in by_user.items()], "posts": []}


# ---------------- xem trước + gửi ----------------
def recipients(plan: dict) -> list[str]:
    return [d["to"] for d in plan["dms"]]


def preview(plan: dict) -> dict:
    out = {}
    if plan["dms"]:
        out["Nhắn riêng"] = ", ".join(f"{name(d['to'])} (@{directory.mm_username(d['to'])})" for d in plan["dms"])
    if plan["posts"]:
        out["Đăng vào kênh"] = ", ".join("~" + p["channel"] for p in plan["posts"])
    first = (plan["posts"] or plan["dms"])[0]["text"]
    more = len(plan["dms"]) + len(plan["posts"]) - 1
    out["Nội dung"] = first[:700] + ("…" if len(first) > 700 else "") + (f"\n(+{more} tin tương tự cho người khác)" if more else "")
    return out


def check_size(plan: dict):
    n = len(plan["dms"])
    if n > config.MM_MAX_RECIPIENTS:
        raise ValueError(f"Gửi tới {n} người vượt giới hạn MM_MAX_RECIPIENTS={config.MM_MAX_RECIPIENTS}. "
                         "Hãy đăng vào kênh hoặc chia nhỏ.")


def _fill(text: str, fmt: dict | None) -> str:
    """Thay {key}... bằng giá trị thật (không dùng str.format vì nội dung có thể chứa dấu ngoặc nhọn)."""
    for k, v in (fmt or {}).items():
        text = text.replace("{" + k + "}", str(v))
    return text


def send(plan: dict, fmt: dict | None = None) -> dict:
    from mattermost_client import MattermostClient, MattermostError
    mm = MattermostClient()
    sent, errors = [], []
    for d in plan["dms"]:
        text = _fill(d["text"], fmt)
        try:
            mm.dm(directory.mm_username(d["to"]), text)
            sent.append(f"@{directory.mm_username(d['to'])}")
        except MattermostError as e:
            errors.append(f"{d['to']}: {e}")
    for p in plan["posts"]:
        text = _fill(p["text"], fmt)
        ch = directory.channel(p["channel"])
        try:
            cid = ch["id"] if ch and ch.get("id") else mm.channel_by_name(*p["channel"].split("/", 1))["id"]
            mm.post(cid, text)
            sent.append("~" + p["channel"])
        except MattermostError as e:
            errors.append(f"~{p['channel']}: {e} (bot đã được thêm vào kênh chưa?)")
        except (TypeError, ValueError):
            errors.append(f"~{p['channel']}: không tìm thấy kênh")
    return {"sent": sent, **({"errors": errors} if errors else {})}
