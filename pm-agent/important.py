"""Nhiệm vụ quan trọng: danh sách việc người dùng muốn theo dõi sát, lưu local trong important.json.

Hai nguồn:
- Thêm tay qua chat ("đánh dấu ABC-12 là quan trọng", "thêm việc: chuẩn bị demo khách hàng").
- Quy tắc tự cập nhật ("cập nhật các nhiệm vụ thuộc project VS1 10 phút 1 lần"): cứ mỗi `interval` phút chạy JQL của
  quy tắc, thêm việc mới khớp, cập nhật trạng thái việc cũ, bỏ việc không còn khớp (vd đã Done).

important.json:
  {"items": [{"id", "key" | "text", "manual" (thêm tay), "sources" (id quy tắc), "note", "added", "snap", "done"}],
   "rules": [{"id": "w1", "name", "jql", "interval", "max", "enabled", "created", "last_run", "last_error", "last_count"}],
   "excluded": {"w1": ["ABC-3"]},   # việc người dùng đã bỏ -> quy tắc w1 không thêm lại (xoá w1 thì hết chặn;
                                    # thêm tay thì bỏ chặn); "next_rule": số cho mã quy tắc tiếp theo (không dùng lại mã đã xoá)
   "refreshed_at": "..."}
Nhiệm vụ (nhất là việc ngoài Jira) có thể gắn lịch nhắc `remind` (một lần / hằng ngày / ngày làm việc / hằng tuần /
mỗi N phút): tới giờ thì nhắn riêng Mattermost cho người dùng (nếu bật) và hiện ở thanh Nhắc nhở trên web, lặp lại tới khi Xong.
Đây là dữ liệu cá nhân (như notes.json): thêm / bỏ không cần khung xác nhận; quy tắc chỉ ĐỌC Jira.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

PATH = Path(__file__).with_name("important.json")
_lock = threading.RLock()
SNAP_FIELDS = ("summary", "type", "status", "status_category", "assignee", "priority", "duedate", "updated", "sprint",
               "last_comment")
DUE_STATES = {"overdue": "Quá hạn", "soon": "Sắp đến hạn", "later": "Chưa đến hạn", "nodate": "Không có hạn"}


def soon_days() -> int:
    """Số ngày tính là 'sắp đến hạn' (IMPORTANT_SOON_DAYS, mặc định 7 = 1 tuần)."""
    try:
        import config
        return max(0, int(config._get("IMPORTANT_SOON_DAYS", "7") or 7))
    except Exception:
        return 7
MAX_INTERVAL = 7 * 24 * 60


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load() -> dict:
    if not PATH.exists():
        return {"items": [], "rules": [], "excluded": {}}
    try:
        d = json.loads(PATH.read_text("utf-8-sig"))
    except ValueError as e:
        raise ValueError(f"important.json đang lỗi cú pháp ({e}); sửa tay trước") from None
    d.setdefault("items", [])
    d.setdefault("rules", [])
    ex = d.get("excluded")
    if isinstance(ex, list):     # bản cũ: danh sách chặn chung -> chỉ áp cho các quy tắc đang có (không còn quy tắc thì bỏ)
        d["excluded"] = {r["id"]: list(ex) for r in d["rules"]} if ex else {}
    d.setdefault("excluded", {})
    d["excluded"] = {k: v for k, v in d["excluded"].items() if v and any(r["id"] == k for r in d["rules"])}
    return d


def _save(d: dict):
    tmp = PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PATH)


def _next_id(xs: list[dict]) -> int:
    return max([x["id"] for x in xs] or [0]) + 1


def _snap(issue: dict, old: dict | None = None) -> dict:
    s = {k: issue.get(k) for k in SNAP_FIELDS if issue.get(k) not in (None, "", [])}
    if old and old.get("status") and s.get("status") and old["status"] != s["status"]:
        s["prev_status"], s["changed_at"] = old["status"], _now()
    elif old:
        for k in ("prev_status", "changed_at"):
            if old.get(k):
                s[k] = old[k]
    return s


def data() -> dict:
    with _lock:
        return _load()


# ---------------- nhiệm vụ ----------------
def add_issues(issues: list[dict], note: str | None = None) -> tuple[list[str], list[str]]:
    """issues: kết quả jira.search / get_issue. Trả (mới thêm, đã có sẵn)."""
    added, existed = [], []
    with _lock:
        d = _load()
        for iss in issues:
            key = iss["key"].upper()
            for ex in d["excluded"].values():       # thêm tay -> bỏ chặn ở mọi quy tắc
                if key in ex:
                    ex.remove(key)
            it = next((x for x in d["items"] if x.get("key") == key), None)
            if it:
                it["manual"] = True
                it["snap"] = _snap(iss, it.get("snap"))
                if note:
                    it["note"] = note
                existed.append(key)
                continue
            d["items"].append({"id": _next_id(d["items"]), "key": key, "manual": True, "sources": [],
                               **({"note": note} if note else {}), "added": _now(), "snap": _snap(iss)})
            added.append(key)
        _save(d)
    return added, existed


def add_text(text: str, note: str | None = None) -> dict:
    if not (text or "").strip():
        raise ValueError("Nội dung nhiệm vụ trống")
    with _lock:
        d = _load()
        it = {"id": _next_id(d["items"]), "text": text.strip(), "manual": True, "sources": [],
              **({"note": note} if note else {}), "added": _now(), "done": False}
        d["items"].append(it)
        _save(d)
    return it


def remove(ids=None, keys=None, done_only: bool = False) -> list[str]:
    """Bỏ nhiệm vụ theo số # hoặc mã issue. Các quy tắc ĐANG CÓ sẽ không thêm lại việc này (quy tắc tạo sau thì vẫn thêm;
    xoá quy tắc thì hết chặn)."""
    ids = {int(i) for i in ids or []}
    keys = {k.upper() for k in keys or []}
    gone = []
    with _lock:
        d = _load()
        keep = []
        for it in d["items"]:
            hit = it["id"] in ids or (it.get("key") or "") in keys
            if done_only:
                hit = it.get("done") or (it.get("snap") or {}).get("status_category") == "done"
            if not hit:
                keep.append(it)
                continue
            gone.append(it.get("key") or f"#{it['id']} {it.get('text', '')}")
            if it.get("key"):
                for r in d["rules"]:
                    ex = d["excluded"].setdefault(r["id"], [])
                    if it["key"] not in ex:
                        ex.append(it["key"])
        d["items"] = keep
        _save(d)
    return gone


def set_done(item_id: int, done: bool = True) -> dict:
    with _lock:
        d = _load()
        it = next((x for x in d["items"] if x["id"] == int(item_id)), None)
        if not it:
            raise ValueError(f"Không có nhiệm vụ #{item_id}")
        if it.get("key"):
            raise ValueError(f"#{item_id} là issue Jira ({it['key']}): trạng thái lấy theo Jira")
        it["done"] = bool(done)
        if done and it.get("remind"):
            it["remind"].pop("fired_at", None)   # xong việc thì thôi nhắc
        _save(d)
        return it


def update_note(item_id: int, note: str | None) -> dict:
    with _lock:
        d = _load()
        it = next((x for x in d["items"] if x["id"] == int(item_id)), None)
        if not it:
            raise ValueError(f"Không có nhiệm vụ #{item_id}")
        if note:
            it["note"] = note
        else:
            it.pop("note", None)
        _save(d)
        return it


def jira_keys() -> list[str]:
    return [x["key"] for x in data()["items"] if x.get("key")]


def apply_snapshots(found: list[dict], missing: list[str] | None = None):
    """Cập nhật thông tin Jira của các nhiệm vụ (sau khi làm mới)."""
    by = {i["key"].upper(): i for i in found}
    with _lock:
        d = _load()
        for it in d["items"]:
            k = it.get("key")
            if k in by:
                it["snap"] = _snap(by[k], it.get("snap"))
                it.pop("missing", None)
            elif k and missing and k in missing:
                it["missing"] = True
        d["refreshed_at"] = d["manual_refreshed_at"] = _now()
        _save(d)


# ---------------- quy tắc tự cập nhật ----------------
def _check_interval(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"Chu kỳ '{v}' không hợp lệ, cần số phút") from None
    if not 1 <= n <= MAX_INTERVAL:
        raise ValueError(f"Chu kỳ phải từ 1 đến {MAX_INTERVAL} phút")
    return n


def rules() -> list[dict]:
    return data()["rules"]


def get_rule(rid: str) -> dict:
    r = next((x for x in rules() if x["id"] == str(rid).strip().lower()), None)
    if not r:
        raise ValueError(f"Không có quy tắc '{rid}'. Các quy tắc: {', '.join(x['id'] for x in rules()) or '(chưa có)'}")
    return r


def add_rule(jql: str, interval: int, max_items: int = 50, name: str | None = None, scope: str | None = None) -> dict:
    with _lock:
        d = _load()
        n = max([int(re.sub(r"\D", "", x["id"]) or 0) for x in d["rules"]] + [int(d.get("next_rule") or 1) - 1]) + 1
        d["next_rule"] = n + 1                 # không dùng lại mã của quy tắc đã xoá
        r = {"id": f"w{n}", "name": name or scope or jql, "jql": jql, "interval": _check_interval(interval),
             "max": int(max_items or 50), "enabled": True, "created": _now(),
             **({"scope": scope} if scope else {})}
        d["rules"].append(r)
        _save(d)
    return r


def update_rule(rid: str, **changes) -> dict:
    with _lock:
        d = _load()
        r = next((x for x in d["rules"] if x["id"] == str(rid).strip().lower()), None)
        if not r:
            raise ValueError(f"Không có quy tắc '{rid}'")
        for k, v in changes.items():
            if v is None:
                continue
            if k == "interval":
                v = _check_interval(v)
            if k == "max":
                v = int(v)
            r[k] = v
        _save(d)
        return r


def delete_rule(rid: str) -> dict:
    """Xoá quy tắc; việc chỉ do quy tắc này thêm (không thêm tay) cũng bị bỏ khỏi danh sách."""
    rid = str(rid).strip().lower()
    with _lock:
        d = _load()
        r = next((x for x in d["rules"] if x["id"] == rid), None)
        if not r:
            raise ValueError(f"Không có quy tắc '{rid}'")
        d["rules"] = [x for x in d["rules"] if x["id"] != rid]
        keep, dropped = [], 0
        for it in d["items"]:
            if rid in it.get("sources", []):
                it["sources"] = [s for s in it["sources"] if s != rid]
                if not it["sources"] and not it.get("manual"):
                    dropped += 1
                    continue
            keep.append(it)
        d["items"] = keep
        d["excluded"].pop(rid, None)           # xoá quy tắc -> hết chặn: tạo lại quy tắc giống hệt sẽ thêm lại đủ việc
        _save(d)
    return {"deleted": rid, "removed_items": dropped}


def excluded_of(rid: str) -> list[str]:
    return list(data()["excluded"].get(str(rid).strip().lower(), []))


def restore_excluded(rid: str) -> list[str]:
    """Bỏ chặn mọi việc đã bỏ của quy tắc rid (lần chạy tới sẽ thêm lại nếu còn khớp)."""
    rid = str(rid).strip().lower()
    with _lock:
        d = _load()
        if not any(r["id"] == rid for r in d["rules"]):
            raise ValueError(f"Không có quy tắc '{rid}'")
        back = d["excluded"].pop(rid, [])
        _save(d)
    return back


def next_run(r: dict) -> str | None:
    if not r.get("enabled", True):
        return None
    if not r.get("last_run"):
        return _now()
    return (datetime.fromisoformat(r["last_run"]) + timedelta(minutes=r["interval"])).isoformat(timespec="seconds")


def due_rules(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    return [r for r in rules() if r.get("enabled", True)
            and (not r.get("last_run") or datetime.fromisoformat(r["last_run"]) + timedelta(minutes=r["interval"]) <= now)]


def apply_rule_result(rid: str, issues: list[dict] | None, error: str | None = None, total: int | None = None) -> dict:
    """Ghi kết quả một lần chạy quy tắc: thêm việc mới khớp, cập nhật việc cũ, bỏ việc không còn khớp."""
    with _lock:
        d = _load()
        r = next((x for x in d["rules"] if x["id"] == rid), None)
        if not r:
            return {"error": f"quy tắc {rid} đã bị xoá"}
        r["last_run"] = _now()
        if error:
            r["last_error"] = error
            _save(d)
            return {"rule": rid, "error": error}
        r.pop("last_error", None)
        ex = set(d["excluded"].get(rid, []))
        found = {i["key"].upper(): i for i in issues or [] if i["key"].upper() not in ex}
        added, removed = [], []
        keep = []
        for it in d["items"]:
            k = it.get("key")
            if k in found:
                it["snap"] = _snap(found.pop(k), it.get("snap"))
                it.pop("missing", None)
                if rid not in it.setdefault("sources", []):
                    it["sources"].append(rid)
            elif rid in it.get("sources", []):
                it["sources"] = [s for s in it["sources"] if s != rid]
                if not it["sources"] and not it.get("manual"):
                    removed.append(k)
                    continue
            keep.append(it)
        d["items"] = keep
        for k, iss in found.items():
            d["items"].append({"id": _next_id(d["items"]), "key": k, "manual": False, "sources": [rid],
                               "added": _now(), "snap": _snap(iss)})
            added.append(k)
        r["last_count"] = sum(1 for it in d["items"] if rid in it.get("sources", []))
        d["refreshed_at"] = r["last_run"]          # mốc "Cập nhật lúc" trên tab Nhiệm vụ quan trọng
        if total is not None and total > r["max"]:
            r["last_note"] = f"JQL khớp {total} việc, chỉ lấy {r['max']}"
        else:
            r.pop("last_note", None)
        _save(d)
    return {"rule": rid, "count": r["last_count"], "added": added, "removed": removed}


# ---------------- hiển thị ----------------
def describe(r: dict) -> str:
    every = f"{r['interval']} phút" if r["interval"] < 60 or r["interval"] % 60 else f"{r['interval'] // 60} giờ"
    return f"Mỗi {every}: {r['jql']} (tối đa {r['max']} việc)"


def is_done(it: dict) -> bool:
    return bool(it.get("done")) or (it.get("snap") or {}).get("status_category") == "done"


def due_state(it: dict, today: date | None = None) -> str:
    """overdue (đã qua hạn) | soon (hôm nay .. +soon_days ngày) | later (xa hơn) | nodate (không có hạn)."""
    d = (it.get("snap") or {}).get("duedate")
    if not d:
        return "nodate"
    today = today or date.today()
    if d < today.isoformat():
        return "overdue"
    return "soon" if d <= (today + timedelta(days=soon_days())).isoformat() else "later"


def days_left(it: dict) -> int | None:
    d = (it.get("snap") or {}).get("duedate")
    try:
        return (date.fromisoformat(d) - date.today()).days if d else None
    except ValueError:
        return None


def source(it: dict) -> dict:
    """Nguồn của nhiệm vụ: origin = jira | manual; label để hiển thị.
    Issue Jira: thêm thủ công và/hoặc do quy tắc tự cập nhật đưa vào; việc ngoài Jira: thêm thủ công."""
    if not it.get("key"):
        return {"origin": "manual", "label": "Thêm thủ công (ngoài Jira)"}
    how = (["thêm thủ công"] if it.get("manual") else []) + [f"tự cập nhật {r}" for r in it.get("sources", [])]
    return {"origin": "jira", "label": "Jira" + (" · " + ", ".join(how) if how else "")}


def comment_text(it: dict, limit: int = 160) -> str:
    c = (it.get("snap") or {}).get("last_comment")
    if not c:
        return ""
    when = f"{c['created'][8:10]}/{c['created'][5:7]} {c['created'][11:16]}" if len(c.get("created") or "") >= 16 else ""
    body = c.get("body") or ""
    return f"{c.get('author_name') or c.get('author') or '?'} ({when}): " + (body[:limit] + "…" if len(body) > limit else body)


SORTS = {"added": "Thứ tự thêm", "due": "Thời hạn (gần nhất trước)", "assignee": "Người làm (A → Z)"}


def select(items: list[dict], due=None, sort: str | None = None, only_open: bool = False) -> list[dict]:
    """Lọc theo trạng thái hạn (due: danh sách overdue / soon / later / nodate; trống = tất cả) và sắp xếp
    (added | due | assignee). Dùng chung cho chat, file PDF; giao diện web làm y hệt ở phía trình duyệt."""
    due = {d for d in (due or []) if d in DUE_STATES}
    xs = [it for it in items if (not only_open or not is_done(it)) and (not due or due_state(it) in due)]
    sort = sort if sort in SORTS else "added"
    if sort == "due":
        xs.sort(key=lambda it: ((it.get("snap") or {}).get("duedate") or "9999-12-31", it["id"]))
    elif sort == "assignee":
        xs.sort(key=lambda it: (not (it.get("snap") or {}).get("assignee"), ((it.get("snap") or {}).get("assignee") or "").lower(),
                                (it.get("snap") or {}).get("duedate") or "9999-12-31", it["id"]))
    return xs


def flags(it: dict) -> list[str]:
    s, out = it.get("snap") or {}, []
    if it.get("missing"):
        out.append("KHÔNG TÌM THẤY trên Jira")
    st = due_state(it)
    if not is_done(it) and st == "overdue":
        out.append("QUÁ HẠN")
    elif not is_done(it) and st == "soon":
        n = days_left(it)
        out.append("Sắp đến hạn: " + ("hôm nay" if n == 0 else "ngày mai" if n == 1 else f"còn {n} ngày"))
    if it.get("key") and not s.get("assignee") and not is_done(it):
        out.append("CHƯA GIAO người làm")
    if it.get("remind", {}).get("fired_at") and not is_done(it):
        out.append("ĐẾN GIỜ NHẮC")
    if s.get("prev_status") and s.get("changed_at", "") >= (datetime.now() - timedelta(days=1)).isoformat():
        out.append(f"Vừa đổi: {s['prev_status']} → {s.get('status')}")
    return out


def fmt(it: dict) -> str:
    if it.get("key"):
        s = it.get("snap") or {}
        bits = [s.get("status"), s.get("assignee") and f"@{s['assignee']}", s.get("duedate") and f"hạn {s['duedate']}"]
        line = f"#{it['id']} {it['key']} {s.get('summary') or ''} [{', '.join(b for b in bits if b)}]"
    else:
        line = f"#{it['id']} {it['text']}" + (" ✓" if it.get("done") else "")
    fl = flags(it)
    rm = it.get("remind")
    if rm:
        line += f" ⏰ {describe_remind(rm)}" + ("" if rm.get("enabled", True) else " (tắt)") + (
            f", lần tới {datetime.fromisoformat(rm['next']):%d/%m %H:%M}" if rm.get("next") and rm.get("enabled", True) else "")
    return line + (f" ⚠ {'; '.join(fl)}" if fl else "") + (f" — {it['note']}" if it.get("note") else "")


def prompt_block() -> str:
    try:
        d = data()
    except ValueError as e:
        return f"NHIỆM VỤ QUAN TRỌNG: {e}"
    if not d["items"] and not d["rules"]:
        return ""
    opened = [it for it in d["items"] if not is_done(it)]
    line = f"NHIỆM VỤ QUAN TRỌNG của người dùng: {len(opened)} việc đang mở"
    hot = [fmt(it) for it in opened if flags(it)][:5]
    if hot:
        line += "; cần chú ý: " + "; ".join(hot)
    if d["rules"]:
        line += ". Quy tắc tự cập nhật: " + "; ".join(f"{r['id']} {describe(r)}" + ("" if r.get("enabled", True) else " (tắt)")
                                                     for r in d["rules"])
    return line + " (important_list để xem đủ)."


# ---------------- nhắc nhở theo lịch (việc ngoài Jira hoặc issue) ----------------
# it["remind"] = {"at": "YYYY-MM-DDTHH:MM" (lần đầu), "repeat": none | daily | weekdays | weekly | interval,
#                 "every": phút (repeat=interval), "enabled", "next", "last", "fired_at" (đã nhắc, chưa xem), "count"}
REPEATS = {"none": "Một lần", "daily": "Hằng ngày", "weekdays": "Ngày làm việc (T2–T6)", "weekly": "Hằng tuần",
           "interval": "Lặp theo phút"}
_WD = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def _parse_at(at: str | None, time: str | None = None, now: datetime | None = None) -> datetime:
    """'YYYY-MM-DD HH:MM' | 'YYYY-MM-DDTHH:MM' | 'YYYY-MM-DD' (+ time) | chỉ giờ 'HH:MM' (hôm nay, đã qua thì mai)."""
    import notes
    now = now or datetime.now()
    at = (at or "").strip().replace("T", " ")
    d, t = None, time
    if at:
        parts = at.split()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[0]):
            d = date.fromisoformat(notes._check_date(parts[0]))
            t = parts[1] if len(parts) > 1 else t
        else:
            t = at
    hm = notes._check_time(t or "09:00")
    h, m = (int(x) for x in hm.split(":"))
    if d is None:
        x = now.replace(hour=h, minute=m, second=0, microsecond=0)
        return x if x > now else x + timedelta(days=1)
    return datetime(d.year, d.month, d.day, h, m)


def _advance(r: dict, t: datetime, now: datetime) -> datetime | None:
    """Lần nhắc kế tiếp sau `now` (máy tắt lâu thì bỏ qua các lần đã lỡ, chỉ nhắc bù một lần)."""
    rep = r.get("repeat", "none")
    if rep == "none":
        return None
    step = {"daily": timedelta(days=1), "weekdays": timedelta(days=1), "weekly": timedelta(days=7),
            "interval": timedelta(minutes=max(1, int(r.get("every") or 60)))}[rep]
    while t <= now or (rep == "weekdays" and t.weekday() >= 5):
        t += step
    return t


def _first_next(r: dict, now: datetime) -> datetime:
    t = datetime.fromisoformat(r["at"])
    if r.get("repeat") == "weekdays":
        while t.weekday() >= 5:
            t += timedelta(days=1)
    return t


def describe_remind(r: dict) -> str:
    at = datetime.fromisoformat(r["at"])
    rep = r.get("repeat", "none")
    if rep == "none":
        return f"Một lần {at:%d/%m/%Y %H:%M}"
    if rep == "interval":
        ev = int(r.get("every") or 60)
        every = f"{ev // 60} giờ" if ev % 60 == 0 else f"{ev} phút"
        return f"Mỗi {every}, từ {at:%d/%m %H:%M}"
    if rep == "weekly":
        return f"Hằng tuần {_WD[at.weekday()]} {at:%H:%M}"
    return f"{REPEATS[rep]} {at:%H:%M}" + (f", từ {at:%d/%m}" if at.date() > date.today() else "")


def set_remind(item_id: int, at: str | None = None, time: str | None = None, repeat: str = "none",
               every=None, enabled: bool = True) -> dict:
    rep = (repeat or "none").strip().lower()
    if rep not in REPEATS:
        raise ValueError("repeat phải là none / daily / weekdays / weekly / interval")
    if rep == "interval":
        every = _check_interval(every or 60)
    now = datetime.now()
    t = _parse_at(at, time, now) if (at or time) else now.replace(second=0, microsecond=0) + (
        timedelta(minutes=int(every)) if rep == "interval" else timedelta(minutes=1))
    r = {"at": t.isoformat(timespec="minutes"), "repeat": rep, "enabled": bool(enabled), "count": 0,
         **({"every": int(every)} if rep == "interval" else {})}
    nxt = _first_next(r, now)
    if rep == "none" and nxt <= now:
        raise ValueError(f"Thời điểm {nxt:%d/%m/%Y %H:%M} đã qua; chọn giờ trong tương lai")
    r["next"] = nxt.isoformat(timespec="minutes")
    with _lock:
        d = _load()
        it = next((x for x in d["items"] if x["id"] == int(item_id)), None)
        if not it:
            raise ValueError(f"Không có nhiệm vụ #{item_id}")
        it["remind"] = r
        if it.get("text"):
            it["done"] = False
        _save(d)
        return it


def update_remind(item_id: int, enabled=None, off: bool = False, ack: bool = False) -> dict:
    with _lock:
        d = _load()
        it = next((x for x in d["items"] if x["id"] == int(item_id)), None)
        if not it or not it.get("remind"):
            raise ValueError(f"Nhiệm vụ #{item_id} chưa có lịch nhắc")
        r = it["remind"]
        if off:
            it.pop("remind")
        else:
            if ack:
                r.pop("fired_at", None)
            if enabled is not None:
                r["enabled"] = bool(enabled)
                if enabled and (not r.get("next") or datetime.fromisoformat(r["next"]) <= datetime.now()):
                    nxt = _advance(r, datetime.fromisoformat(r.get("next") or r["at"]), datetime.now())
                    if nxt:
                        r["next"] = nxt.isoformat(timespec="minutes")
        _save(d)
        return it


def reminders() -> list[dict]:
    return [it for it in data()["items"] if it.get("remind")]


def alerts() -> list[dict]:
    """Nhắc nhở đã tới giờ mà người dùng chưa xem / chưa xong (hiện ở thanh Nhắc nhở trên web)."""
    try:
        return [it for it in reminders() if it["remind"].get("fired_at") and not is_done(it)]
    except ValueError:
        return []


def due_reminders(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    return [it for it in reminders() if it["remind"].get("enabled", True) and it["remind"].get("next")
            and not is_done(it) and datetime.fromisoformat(it["remind"]["next"]) <= now]


def fire_reminders(now: datetime | None = None, send=None) -> list[dict]:
    """Tới giờ: đánh dấu đã nhắc, tính lần kế tiếp, gửi tin (send(text) -> str | None, lỗi thì vẫn hiện trên web)."""
    now = now or datetime.now()
    out = []
    for it in due_reminders(now):
        with _lock:
            d = _load()
            cur = next((x for x in d["items"] if x["id"] == it["id"]), None)
            if not cur or not cur.get("remind"):
                continue
            r = cur["remind"]
            nxt = _advance(r, datetime.fromisoformat(r["next"]), now)
            r.update(last=now.isoformat(timespec="minutes"), fired_at=now.isoformat(timespec="minutes"),
                     count=int(r.get("count") or 0) + 1)
            if nxt:
                r["next"] = nxt.isoformat(timespec="minutes")
            else:
                r.pop("next", None)
            _save(d)
        res = {"rule": "remind", "item": it["id"], "next": r.get("next")}
        if send:
            try:
                res["sent"] = send(f":alarm_clock: **Nhắc nhiệm vụ quan trọng** {label(cur)}"
                                   + (f"\nLần nhắc tới: {datetime.fromisoformat(r['next']):%d/%m %H:%M}" if r.get("next") else ""))
            except Exception as e:
                res["error"] = f"không gửi được Mattermost: {e}"
        out.append(res)
    return out


def label(it: dict) -> str:
    """Nhãn ngắn cho tin nhắc: '#3 Gọi lại khách — ghi chú' hoặc '#4 ABC-7 Tiêu đề [In Progress]'."""
    sn = it.get("snap") or {}
    what = (f"{it['key']} {sn.get('summary') or ''}" + (f" [{sn['status']}]" if sn.get("status") else "")
            if it.get("key") else it.get("text", ""))
    return f"#{it['id']} {what.strip()}" + (f" — {it['note']}" if it.get("note") else "")


def notify_hint() -> str | None:
    import notify
    return None if notify.enabled() else "Mattermost đang tắt: nhắc nhở hiện trên web (thanh Nhắc nhở, thông báo trình duyệt) khi web đang mở"


def _mm_send():
    import notify
    if not notify.enabled():
        return None
    import roles
    from directory import directory
    from mattermost_client import MattermostClient

    def send(text: str) -> str:
        to = directory.mm_username(roles.me())
        MattermostClient().dm(to, text)
        return to
    return send


# ---------------- chạy quy tắc ----------------
def run_rule(r: dict, jira) -> dict:
    try:
        issues = jira.search(r["jql"], r.get("max", 50), with_comment=True)
        total = getattr(jira, "last_total", None)
    except Exception as e:
        miss = getattr(e, "missing_projects", None)
        msg = (f"Project {', '.join(miss)} không có trên Jira hoặc tài khoản không có quyền xem. Hãy xoá quy tắc {r['id']} "
               "rồi tạo lại với project đúng (form có gợi ý project).") if miss else str(e)
        return apply_rule_result(r["id"], None, error=msg)
    return apply_rule_result(r["id"], issues, total=total)


def refresh(jira) -> dict:
    """Làm mới thông tin Jira của mọi nhiệm vụ đang có (một truy vấn JQL, lỗi thì lấy từng issue)."""
    keys = jira_keys()
    if not keys:
        apply_snapshots([], [])
        return {"refreshed": 0}
    found, missing = [], []
    for i in range(0, len(keys), 100):
        chunk = keys[i:i + 100]
        try:
            found += jira.search(f"key in ({', '.join(chunk)})", len(chunk), with_comment=True)
        except Exception:
            for k in chunk:   # một mã đã bị xoá / đổi project làm hỏng cả câu JQL -> lấy từng cái
                try:
                    found.append(jira.get_issue(k))
                except Exception:
                    missing.append(k)
    apply_snapshots(found, missing)
    return {"refreshed": len(found), **({"missing": missing} if missing else {})}


# Trạng thái vòng chạy nền (hiện trên tab Tự động hoá để người dùng biết quy tắc CÓ đang chạy)
LOOP = {"started": None, "last_tick": None, "ticks": 0, "errors": []}


def _step(name: str, fn, out: list):
    """Chạy một bước của vòng nền; lỗi bước này không chặn các bước khác (vd Mattermost lỗi vẫn chạy quy tắc)."""
    try:
        res = fn()
        out += res if isinstance(res, list) else [res] if res else []
    except Exception as e:
        msg = f"{name}: {type(e).__name__}: {e}"
        out.append({"rule": name, "error": msg})
        LOOP["errors"] = ([{"at": _now(), "error": msg}] + LOOP["errors"])[:5]


def tick(jira, now: datetime | None = None) -> list[dict]:
    """Chạy lịch nhắc tới giờ, các quy tắc tới hạn, và định kỳ làm mới việc thêm tay (IMPORTANT_REFRESH_MINUTES).
    Mỗi bước, mỗi quy tắc chạy độc lập."""
    out: list = []
    _step("nhắc nhở", lambda: fire_reminders(now, _mm_send()), out)
    rules_due: list = []
    _step("đọc danh sách quy tắc", lambda: rules_due.extend(due_rules(now)), out)   # important.json lỗi cú pháp...
    for r in rules_due:
        _step(f"quy tắc {r['id']}", lambda r=r: run_rule(r, jira), out)

    def manual_refresh():
        import config
        every = int(config._get("IMPORTANT_REFRESH_MINUTES", "15") or 0)
        d = data()
        manual = [it for it in d["items"] if it.get("key") and not it.get("sources")]
        last = d.get("manual_refreshed_at") or d.get("refreshed_at")
        if every > 0 and manual and (not last or datetime.fromisoformat(last) + timedelta(minutes=every) <= (now or datetime.now())):
            return {"rule": "refresh", **refresh(jira)}
    _step("làm mới việc thêm tay", manual_refresh, out)
    LOOP["last_tick"], LOOP["ticks"] = _now(), LOOP["ticks"] + 1
    return out


def loop_status(max_age: int = 120) -> dict:
    """ok=True khi vòng nền (web.py) đã kiểm tra trong max_age giây gần đây."""
    last = LOOP.get("last_tick")
    age = (datetime.now() - datetime.fromisoformat(last)).total_seconds() if last else None
    return {"running": bool(LOOP.get("started")), "ok": age is not None and age <= max_age, "last_tick": last,
            "started": LOOP.get("started"), "ticks": LOOP.get("ticks"), "errors": LOOP.get("errors", [])}


def start_loop():
    """web.py: mỗi 30 giây kiểm tra lịch nhắc và quy tắc nào tới hạn."""
    LOOP["started"] = _now()

    def loop():
        import time as _t
        from tools import jira
        while True:
            try:
                for res in tick(jira):
                    if res.get("error") or res.get("added") or res.get("removed") or res.get("rule") == "remind":
                        print(f"[nhiệm vụ quan trọng] {res}")
            except Exception as e:
                print(f"[nhiệm vụ quan trọng] lỗi: {e}")
            _t.sleep(30)
    threading.Thread(target=loop, daemon=True, name="important").start()
