"""Lập lịch nhiệm vụ cho Scrum Master, chạy theo mốc sprint trong lịch (sprint_calendar.json).

Quy tắc (schedules.json):
  {"id": "r1", "name": "...", "event": "sprint_end" | "sprint_start" | "daily",
   "offset": -2,              # số ngày so với mốc (âm = trước); tính theo ngày làm việc nếu SCHEDULE_WORKDAYS
   "time": "09:00",
   "action": "vs_remaining" | "remind_close" | "message",
   "vs": ["Payment"] | "all", "people": [...], "channel": "...", "message": "...", "enabled": true}

Chạy: web.py tự kiểm tra mỗi phút; hoặc `py main.py --run-schedules` (Task Scheduler / Jenkins mỗi 10–15 phút).
Mỗi lần nhắc (quy tắc + sprint / ngày) chỉ gửi MỘT lần (schedule_state.json). Máy tắt lúc tới giờ: bật lại trong
SCHEDULE_GRACE_HOURS giờ thì gửi bù; quá thì bỏ qua (không gửi nhắc đã lỗi thời).
"""
from __future__ import annotations

import json
import os
import threading
import time as _time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import config
import sprint_calendar as cal

RULES = Path(__file__).with_name("schedules.json")
STATE = Path(__file__).with_name("schedule_state.json")
LOCK = Path(__file__).with_name("schedule.lock")
_lock = threading.Lock()

EVENT_LABEL = {"sprint_end": "kết thúc sprint", "sprint_start": "bắt đầu sprint", "daily": "hằng ngày (ngày làm việc)"}
ACTION_LABEL = {"vs_remaining": "Tổng hợp việc còn lại của VS gửi Team Lead của VS",
                "remind_close": "Nhắc Team Lead của VS đóng sprint", "message": "Gửi tin nhắn"}


# ---------------- lưu trữ ----------------
def _read(p: Path, default):
    try:
        return json.loads(p.read_text("utf-8-sig")) if p.exists() else default
    except ValueError:
        return default


def _write(p: Path, data):
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def rules() -> list[dict]:
    return _read(RULES, [])


def save_rules(rs: list[dict]):
    with _lock:
        _write(RULES, rs)


def new_id(rs: list[dict]) -> str:
    n = max([int(r["id"][1:]) for r in rs if r.get("id", "").startswith("r") and r["id"][1:].isdigit()] or [0]) + 1
    return f"r{n}"


def describe(r: dict) -> str:
    when = EVENT_LABEL.get(r["event"], r["event"])
    if r["event"] != "daily":
        off = int(r.get("offset", 0))
        unit = "ngày làm việc" if config.SCHEDULE_WORKDAYS else "ngày"
        when = (f"{-off} {unit} trước khi {when}" if off < 0 else f"{off} {unit} sau khi {when}" if off > 0
                else f"ngày {when}")
    vs = "mọi VS" if r.get("vs") in (None, "all", []) else "VS " + ", ".join(r["vs"])
    return f"{when} lúc {r['time']} — {ACTION_LABEL.get(r['action'], r['action'])} ({vs})"


# ---------------- tính lần chạy ----------------
def _at(d: date, hm: str) -> datetime:
    h, m = (hm or "09:00").split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m))


def occurrences(r: dict, start: datetime, end: datetime) -> list[tuple[str, datetime, dict | None]]:
    """Các lần chạy của quy tắc trong khoảng [start, end]: (khoá chống trùng, thời điểm, sprint)."""
    out = []
    if r["event"] in ("sprint_end", "sprint_start"):
        for s in cal.sprints():
            base = date.fromisoformat(s["end" if r["event"] == "sprint_end" else "start"])
            d = cal.add_workdays(base, int(r.get("offset", 0))) if r.get("offset") else base
            t = _at(d, r["time"])
            if start <= t <= end:
                out.append((f"{r['id']}|{s['code']}", t, s))
    elif r["event"] == "daily":
        d = start.date()
        while d <= end.date():
            t = _at(d, r["time"])
            if d.weekday() < 5 and start <= t <= end:
                out.append((f"{r['id']}|{d.isoformat()}", t, cal.current(d)))
            d += timedelta(days=1)
    return out


def next_runs(r: dict, now: datetime | None = None, n: int = 2) -> list[str]:
    now = now or datetime.now()
    occ = occurrences(r, now, now + timedelta(days=400))
    return [f"{t:%d/%m/%Y %H:%M}" + (f" (Sprint {s['code']})" if s else "") for _, t, s in sorted(occ, key=lambda x: x[1])[:n]]


# ---------------- hành động ----------------
def _issue_lines(issues: list[dict], limit: int = 40) -> list[str]:
    from tools import _display
    by: dict[str, list[dict]] = {}
    for i in issues:
        by.setdefault(i["assignee"] or "", []).append(i)
    lines = []
    for u, items in sorted(by.items(), key=lambda x: -len(x[1])):
        lines.append(f"**{_display(u) if u else '(chưa giao)'}** — {len(items)} việc")
        for i in items:
            lines.append(f"- [{i['key']}]({config.JIRA_URL}/browse/{i['key']}) {i['summary']} — _{i['status']}_")
    return lines[:limit] + ([f"... và {len(lines) - limit} dòng nữa"] if len(lines) > limit else [])


def _vs_list(r: dict) -> list[dict]:
    import value_streams as vsm
    if r.get("vs") in (None, "all", []):
        return vsm.all_vs()
    return [v for v in (vsm.get(x) for x in r["vs"]) if v]


def build(r: dict, sprint: dict | None, today: date | None = None) -> dict:
    """Soạn tin cho một lần chạy (chưa gửi). Trả về {"plan": {...}, "notes": [...]}."""
    import notify
    import value_streams as vsm
    from tools import jira
    plan, notes_ = {"dms": [], "posts": []}, []
    if r["action"] in ("vs_remaining", "remind_close"):
        if not sprint:
            return {"plan": plan, "notes": ["Không có sprint nào trong lịch cho lần chạy này"]}
        idx = vsm.SprintIndex(jira)
        today = today or date.today()
        end = date.fromisoformat(sprint["end"])
        days_left = (end - today).days
        for v in _vs_list(r):
            sps = idx.for_vs(v, sprint["code"])
            pms = v.get("pms", [])
            if not pms:
                notes_.append(f"VS {v['name']}: chưa khai báo Team Lead")
                continue
            if not sps:
                notes_.append(f"VS {v['name']}: không thấy sprint Jira nào chứa '{sprint['code']}' và tên VS")
                continue
            ids = ", ".join(str(s["id"]) for s in sps)
            jql = f"sprint in ({ids}) AND statusCategory != Done ORDER BY assignee, priority DESC"
            issues = jira.search(jql, 300)
            names = ", ".join(s["name"] for s in sps)
            link = f"{config.JIRA_URL}/issues/?jql={quote(jql)}"
            if r["action"] == "vs_remaining":
                head = (f":clipboard: **VS {v['name']} — {sprint['name']}** ({names}) kết thúc **{end:%d/%m}**"
                        + (f" (còn {days_left} ngày)" if days_left > 0 else " (hôm nay)") + f". Còn **{len(issues)} việc chưa xong**:")
                body = _issue_lines(issues) if issues else ["Không còn việc nào. :tada:"]
                text = "\n".join([head, *body, f"[Xem trên Jira]({link})"])
            else:
                text = (f":alarm_clock: Hôm nay ({end:%d/%m}) là **ngày cuối {sprint['name']}** của VS {v['name']}. "
                        f"Nhờ anh/chị **đóng sprint** _{names}_ trên Jira sau khi review"
                        + (f"; còn {len(issues)} việc chưa xong — chuyển sang sprint sau hoặc backlog khi đóng. [Xem]({link})"
                           if issues else "; tất cả việc đã xong. :tada:"))
            if v.get("channel") and r.get("via") == "channel":
                plan["posts"].append({"channel": v["channel"], "text": " ".join(notify.mention(p) for p in pms) + "\n" + text})
            else:
                plan["dms"] += [{"to": p, "text": text} for p in pms]
    elif r["action"] == "message":
        text = (r.get("message") or "").replace("{sprint}", (sprint or {}).get("name", "")) \
            .replace("{start}", (sprint or {}).get("start", "")).replace("{end}", (sprint or {}).get("end", ""))
        targets = list(r.get("people") or [])
        for v in _vs_list(r) if r.get("vs") else []:
            targets += v.get("pms", [])
        plan["dms"] += [{"to": p, "text": text} for p in dict.fromkeys(targets)]
        if r.get("channel"):
            plan["posts"].append({"channel": r["channel"], "text": text})
    return {"plan": plan, "notes": notes_}


def deliver(plan: dict, title: str) -> dict:
    """Gửi qua Mattermost; Mattermost tắt thì đưa vào ghi chú nhắc nhở của người dùng (dải Nhắc nhở trên web)."""
    import notify
    import notes
    if not plan["dms"] and not plan["posts"]:
        return {"sent": []}
    if notify.enabled():
        return notify.send(plan)
    for m in plan["dms"] + plan["posts"]:
        notes.add(f"[{title}] gửi {m.get('to') or m.get('channel')}: {m['text'][:300]}", date.today().isoformat())
    return {"sent": [], "fallback": "Mattermost đang tắt: đã lưu vào Nhắc nhở hôm nay"}


# ---------------- vòng chạy ----------------
def _acquire() -> bool:
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        if _time.time() - LOCK.stat().st_mtime > 600:     # khoá kẹt quá 10 phút -> bỏ
            LOCK.unlink(missing_ok=True)
            return _acquire()
        return False


def tick(now: datetime | None = None, dry_run: bool = False) -> list[dict]:
    """Chạy các lần nhắc đã tới giờ (trong cửa sổ gửi bù) mà chưa gửi."""
    now = now or datetime.now()
    if not dry_run and not _acquire():
        return []
    results = []
    try:
        state = _read(STATE, {})
        window = now - timedelta(hours=config.SCHEDULE_GRACE_HOURS)
        # đồng bộ lịch sprint hằng ngày (nếu cấu hình Confluence)
        if config.CONFLUENCE_PAGE and config.CONFLUENCE_USER and config.CONFLUENCE_PASSWORD:
            key, t = f"sync|{now.date().isoformat()}", _at(now.date(), config.CALENDAR_SYNC_TIME)
            if t <= now and key not in state:
                try:
                    res = cal.sync()
                    state[key] = {"at": now.isoformat(timespec="minutes"), "result": res}
                except Exception as e:
                    state[key] = {"at": now.isoformat(timespec="minutes"), "error": str(e)}
                results.append({"rule": "sync_calendar", **state[key]})
        for r in rules():
            if not r.get("enabled", True):
                continue
            for key, t, sprint in occurrences(r, window, now):
                if key in state:
                    continue
                try:
                    b = build(r, sprint, now.date())
                    res = {"preview": b["plan"]} if dry_run else deliver(b["plan"], r.get("name") or r["id"])
                    rec = {"at": now.isoformat(timespec="minutes"), "due": t.isoformat(timespec="minutes"),
                           "notes": b["notes"], **res}
                except Exception as e:
                    rec = {"at": now.isoformat(timespec="minutes"), "error": str(e)}
                if not dry_run:
                    state[key] = rec
                results.append({"rule": r["id"], "key": key, **rec})
        if not dry_run:
            for k in [k for k, v in state.items() if v.get("at", "") < (now - timedelta(days=120)).isoformat()]:
                del state[k]
            _write(STATE, state)
    finally:
        if not dry_run:
            LOCK.unlink(missing_ok=True)
    return results


def last_runs(rule_id: str, n: int = 3) -> list[dict]:
    st = _read(STATE, {})
    xs = [{"key": k, **v} for k, v in st.items() if k.split("|")[0] == rule_id]
    return sorted(xs, key=lambda x: x.get("at", ""), reverse=True)[:n]


def start_loop():
    def loop():
        while True:
            try:
                for r in tick():
                    print(f"[lịch] {r.get('rule')} {r.get('key', '')}: "
                          f"{r.get('error') or r.get('sent') or r.get('fallback') or r.get('result') or ''}")
            except Exception as e:
                print(f"[lịch] lỗi: {e}")
            _time.sleep(60)
    threading.Thread(target=loop, daemon=True, name="scheduler").start()
