"""Lịch sprint (PI / Iteration) lấy từ một trang Confluence, lưu trong sprint_calendar.json.

PI2 + Iteration 3  ->  code "2.3"  ->  Sprint 2.3 (tên sprint trên Jira có thêm VS, vd "VS Payment Sprint 2.3").
Bảng trên Confluence có thể là bảng HTML (đọc trực tiếp) hoặc ẢNH chụp bảng (nhờ LLM đọc ảnh trích dữ liệu).
"""
from __future__ import annotations

import base64
import json
import re
import threading
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

import config

PATH = Path(__file__).with_name("sprint_calendar.json")
_lock = threading.Lock()

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ---------------- ngày tháng ----------------
def parse_day(text: str, ref: date | None = None) -> date | None:
    """'2026-12-01', '01/12/2026', '1/12/26', '01.12', '01-Dec-2026', 'Dec 1, 2026', '1 Dec' ... (ngày/tháng kiểu VN)."""
    t = (text or "").strip().lower().replace(",", " ")
    ref = ref or date.today()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?(?!\d)", t)
    if m:
        y = m.group(3)
        return _mk(_year(y, ref, int(m.group(2)), int(m.group(1))), int(m.group(2)), int(m.group(1)))
    m = re.search(r"(\d{1,2})[\s\-]*([a-z]{3})[a-z]*[\s\-]*(\d{2,4})?", t)
    if m and m.group(2) in _MONTHS:
        return _mk(_year(m.group(3), ref, _MONTHS[m.group(2)], int(m.group(1))), _MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(r"([a-z]{3})[a-z]*\s+(\d{1,2})(?:\s+(\d{2,4}))?", t)
    if m and m.group(1) in _MONTHS:
        return _mk(_year(m.group(3), ref, _MONTHS[m.group(1)], int(m.group(2))), _MONTHS[m.group(1)], int(m.group(2)))
    return None


def _year(y: str | None, ref: date, month: int, day: int) -> int:
    if y:
        y = int(y)
        return y + 2000 if y < 100 else y
    # không ghi năm: chọn năm để ngày gần hôm nay nhất
    cands = [ref.year - 1, ref.year, ref.year + 1]
    return min(cands, key=lambda yy: abs(((_mk(yy, month, day) or ref) - ref).days))


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


# ---------------- đọc bảng HTML ----------------
class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._row, self._cell, self._span = [], None, None, 1

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._span = [], int(dict(attrs).get("rowspan") or 1)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append((" ".join("".join(self._cell).split()), self._span))
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _grid(rows: list[list[tuple[str, int]]]) -> list[list[str]]:
    """Trải các ô gộp nhiều dòng (rowspan), vd cột PI gộp cho nhiều iteration."""
    out, carry = [], {}
    for row in rows:
        cells, it, col = [], iter(row), 0
        while True:
            if col in carry and carry[col][1] > 0:
                cells.append(carry[col][0])
                carry[col] = (carry[col][0], carry[col][1] - 1)
                col += 1
                continue
            try:
                text, span = next(it)
            except StopIteration:
                break
            cells.append(text)
            if span > 1:
                carry[col] = (text, span - 1)
            col += 1
        out.append(cells)
    return out


_H = {"pi": ("pi", "program increment"), "it": ("iteration", "iter", "sprint", "ite", "lần lặp"),
      "start": ("start", "bắt đầu", "bat dau", "from", "begin", "từ ngày", "tu ngay"),
      "end": ("end", "kết thúc", "ket thuc", "to", "finish", "đến ngày", "den ngay")}


def parse_tables(html: str, ref: date | None = None) -> list[dict]:
    p = _Tables()
    p.feed(html or "")
    best: list[dict] = []
    for t in p.tables:
        grid = _grid(t)
        if len(grid) < 2:
            continue
        head = [c.lower() for c in grid[0]]
        col = {}
        for k, keys in _H.items():
            for i, h in enumerate(head):
                if i not in col.values() and any(h == x or h.startswith(x + " ") or x in h.split() or x in h for x in keys):
                    col[k] = i
                    break
        if "start" not in col or "end" not in col:
            continue
        rows, last_pi = [], None
        for r in grid[1:]:
            get = lambda k: r[col[k]] if k in col and col[k] < len(r) else ""
            pi_txt, it_txt = get("pi"), get("it")
            code = re.search(r"(\d+)\s*[.\-_/ ]\s*[iI]?\s*(\d+)", it_txt) if not pi_txt else None
            pi = int(re.search(r"\d+", pi_txt).group()) if re.search(r"\d+", pi_txt) else (int(code.group(1)) if code else last_pi)
            itn = int(code.group(2)) if code else (int(re.findall(r"\d+", it_txt)[-1]) if re.findall(r"\d+", it_txt) else None)
            s, e = parse_day(get("start"), ref), parse_day(get("end"), ref)
            if pi is None or itn is None or not s or not e:
                continue
            if e < s and e.month < s.month:
                e = _mk(e.year + 1, e.month, e.day) or e
            last_pi = pi
            rows.append(_row(pi, itn, s, e))
        if len(rows) > len(best):
            best = rows
    return best


def _row(pi: int, it: int, s: date, e: date) -> dict:
    return {"pi": pi, "iteration": it, "code": f"{pi}.{it}", "name": f"Sprint {pi}.{it}",
            "start": s.isoformat(), "end": e.isoformat()}


# ---------------- đọc ẢNH bằng LLM ----------------
VISION_PROMPT = (
    "Ảnh là bảng lịch sprint. Hãy đọc CHÍNH XÁC từng dòng và trả về DUY NHẤT một mảng JSON, mỗi phần tử: "
    '{"pi": số PI, "iteration": số iteration, "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}. '
    "Ô PI gộp nhiều dòng thì dùng cho mọi dòng bên dưới. Ngày dạng dd/mm là ngày/tháng. "
    f"Năm không ghi thì lấy năm gần với hôm nay ({date.today().isoformat()}). Không giải thích, không thêm chữ nào khác."
)


def parse_image(img: bytes, mime: str = "image/png") -> list[dict]:
    from agent import LLM, _strip_think
    msg = LLM().chat([{"role": "user", "content": [
        {"type": "text", "text": VISION_PROMPT},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(img).decode()}"}}]}])
    text = _strip_think(msg.get("content"))
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ValueError(f"LLM không trả về bảng JSON: {text[:200]}")
    rows = []
    for x in json.loads(m.group(0)):
        try:
            s, e = parse_day(str(x["start"])), parse_day(str(x["end"]))
            pi = int(re.sub(r"\D", "", str(x["pi"])))
            it = int(re.sub(r"\D", "", str(x["iteration"])))
            if s and e:
                rows.append(_row(pi, it, s, e))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    if not rows:
        raise ValueError(f"Không lấy được dòng hợp lệ nào từ câu trả lời của LLM: {text[:200]}")
    return rows


def validate(rows: list[dict]) -> list[str]:
    """Cảnh báo dữ liệu lạ (đọc ảnh có thể sai): ngày ngược, trùng mã, sprint chồng lấn."""
    warn, seen = [], set()
    rs = sorted(rows, key=lambda r: r["start"])
    for r in rs:
        if r["end"] < r["start"]:
            warn.append(f"Sprint {r['code']}: ngày kết thúc trước ngày bắt đầu")
        if r["code"] in seen:
            warn.append(f"Sprint {r['code']} xuất hiện hai lần")
        seen.add(r["code"])
    for a, b in zip(rs, rs[1:]):
        if b["start"] <= a["end"]:
            warn.append(f"Sprint {a['code']} và {b['code']} chồng ngày nhau")
    return warn


# ---------------- lưu / đọc ----------------
def load() -> dict:
    if not PATH.exists():
        return {"sprints": []}
    try:
        return json.loads(PATH.read_text("utf-8-sig"))
    except ValueError:
        return {"sprints": []}


def save(rows: list[dict], source: str, method: str) -> dict:
    """Lưu lịch mới; trả về khác biệt so với lịch cũ."""
    with _lock:
        old = {r["code"]: r for r in load().get("sprints", [])}
        rows = sorted(rows, key=lambda r: (r["pi"], r["iteration"]))
        data = {"source": source, "method": method, "synced_at": datetime.now().isoformat(timespec="minutes"),
                "warnings": validate(rows), "sprints": rows}
        tmp = PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(PATH)
    new = {r["code"]: r for r in rows}
    return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
            "changed": sorted(c for c in set(new) & set(old)
                              if (new[c]["start"], new[c]["end"]) != (old[c]["start"], old[c]["end"]))}


def sync() -> dict:
    """Đọc trang Confluence -> bảng HTML; không có thì đọc ảnh bằng LLM. Lỗi thì giữ lịch cũ."""
    from confluence_client import ConfluenceClient
    cf = ConfluenceClient()
    page = cf.page()
    rows, method = parse_tables(page["html"]), "html"
    if not rows:
        if not config.CALENDAR_VISION:
            raise ValueError("Trang không có bảng HTML lịch sprint, và CALENDAR_VISION=false (không đọc ảnh)")
        imgs = cf.page_images(page)
        if not imgs:
            raise ValueError(f"Trang '{page['title']}' không có bảng HTML lẫn ảnh nào để đọc lịch sprint")
        errors = []
        for name, data, mime in imgs:
            try:
                rows = parse_image(data, mime)
            except Exception as e:
                errors.append(f"{name}: {e}")
                continue
            if rows:
                method = f"image:{name}"
                break
        if not rows:
            raise ValueError("Không đọc được lịch sprint từ ảnh. " + "; ".join(errors)
                             + " — có thể model chưa hỗ trợ đọc ảnh qua LiteLLM; hãy nhập lịch qua chat.")
    diff = save(rows, f"Confluence: {page['title']} (v{page['version']})", method)
    return {"page": page["title"], "method": method, "count": len(rows), "diff": diff, "warnings": validate(rows)}


# ---------------- tra cứu ----------------
def sprints() -> list[dict]:
    return load().get("sprints", [])


def by_code(code: str) -> dict | None:
    m = re.search(r"(\d+)\s*[.\-_/ ]\s*[iI]?\s*(\d+)", code or "")
    c = f"{int(m.group(1))}.{int(m.group(2))}" if m else (code or "").strip()
    return next((s for s in sprints() if s["code"] == c), None)


def current(today: date | None = None) -> dict | None:
    t = (today or date.today()).isoformat()
    return next((s for s in sprints() if s["start"] <= t <= s["end"]), None)


def upcoming(today: date | None = None) -> dict | None:
    t = (today or date.today()).isoformat()
    return next((s for s in sorted(sprints(), key=lambda s: s["start"]) if s["start"] > t), None)


def code_regex(code: str) -> re.Pattern:
    """Khớp '2.3' trong tên sprint Jira (không nhầm 2.31 / 12.3), chấp nhận 2.3 / 2-3 / PI2.I3 / PI2 Iteration 3."""
    pi, it = code.split(".")
    return re.compile(rf"(?<!\d)(?:pi\s*)?{pi}\s*[.\-_ ]\s*(?:i(?:t(?:eration)?)?\s*)?{it}(?!\d)", re.I)


def add_workdays(d: date, n: int) -> date:
    """Cộng / trừ n ngày (làm việc nếu SCHEDULE_WORKDAYS, bỏ T7 và CN)."""
    if not config.SCHEDULE_WORKDAYS:
        return d + timedelta(days=n)
    step = 1 if n >= 0 else -1
    while n:
        d += timedelta(days=step)
        if d.weekday() < 5:
            n -= step
    return d
