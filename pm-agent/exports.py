"""Bản in / PDF tạo từ khung chat ("in pdf các nhiệm vụ còn tồn tại của project VS1").

Không tạo PDF phía máy chủ (chỉ dùng thư viện chuẩn): lưu dữ liệu báo cáo vào exports/<id>.json, trang /print/<id>
dựng HTML sẵn sàng in (A4 ngang); người dùng bấm "In / Lưu PDF" rồi chọn "Lưu dưới dạng PDF" trong hộp thoại in.

Báo cáo: {"id", "title", "subtitle", "created", "by", "summary": [[nhãn, giá trị]], "note",
          "sections": [{"heading", "columns": [...], "rows": [[...]], "flags_col": chỉ số cột cảnh báo}]}
"""
from __future__ import annotations

import html
import json
import re
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path

DIR = Path(__file__).with_name("exports")
KEEP_DAYS = 30
_lock = threading.Lock()


def _clean():
    cutoff = datetime.now() - timedelta(days=KEEP_DAYS)
    for p in DIR.glob("*.json"):
        try:
            if datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                p.unlink()
        except OSError:
            pass


def save(report: dict) -> str:
    DIR.mkdir(exist_ok=True)
    rid = datetime.now().strftime("%Y%m%d") + "-" + secrets.token_hex(4)
    report = {"id": rid, "created": datetime.now().isoformat(timespec="minutes"), **report}
    with _lock:
        _clean()
        (DIR / f"{rid}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return rid


def load(rid: str) -> dict | None:
    if not re.fullmatch(r"\d{8}-[0-9a-f]{8}", rid or ""):
        return None
    p = DIR / f"{rid}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def url(rid: str) -> str:
    return f"/print/{rid}"


# ---------------- dựng trang in ----------------
CSS = """
@page { size: A4 landscape; margin: 12mm; }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 12px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: #111; margin: 0; background: #f3f4f6; }
.page { max-width: 1120px; margin: 16px auto; background: #fff; padding: 22px 26px; border-radius: 10px; box-shadow: 0 1px 4px #0002; }
.bar { position: sticky; top: 0; background: #1d43a8; color: #fff; padding: 8px 16px; display: flex; gap: 10px; align-items: center; }
.bar button { font: inherit; padding: 6px 14px; border-radius: 7px; border: 0; cursor: pointer; }
.bar .p { background: #fff; color: #1d43a8; font-weight: 600; } .bar .c { background: #ffffff33; color: #fff; }
.bar span { opacity: .85; font-size: 12px; }
h1 { font-size: 19px; margin: 0; } .sub { color: #555; font-size: 11px; margin: 3px 0 10px; padding-bottom: 8px; border-bottom: 2px solid #111; }
.sum { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 12px; }
.sum div { border: 1px solid #bbb; border-radius: 8px; padding: 5px 10px; min-width: 110px; }
.sum b { display: block; font-size: 15px; } .sum span { color: #555; font-size: 11px; }
.note { color: #8a3d00; background: #fff1e0; border-radius: 6px; padding: 5px 9px; margin: 0 0 10px; font-size: 11px; }
h2 { font-size: 14px; margin: 14px 0 4px; break-after: avoid; } h2 small { color: #555; font-weight: 400; }
table { width: 100%; border-collapse: collapse; font-size: 11px; }
thead { display: table-header-group; } tr { break-inside: avoid; }
th, td { text-align: left; vertical-align: top; padding: 4px 6px; border-bottom: 1px solid #ccc; }
th { background: #eef0f4; font-weight: 600; white-space: nowrap; }
td.k { white-space: nowrap; font-weight: 600; }
.f { display: inline-block; border: 1px solid currentColor; border-radius: 5px; padding: 0 5px; margin: 0 3px 2px 0; color: #8a3d00; background: #fff1e0; }
.f.bad { color: #a11a12; background: #fde3e0; }
.empty { color: #555; font-style: italic; }
.foot { margin-top: 12px; color: #777; font-size: 10px; }
@media print { body { background: #fff; } .bar { display: none; } .page { margin: 0; padding: 0; box-shadow: none; max-width: none; } }
"""
_BAD = re.compile(r"QUÁ HẠN|CHƯA GIAO|chưa có commit|ĐÃ ĐÓNG|ĐẾN GIỜ NHẮC|KHÔNG TÌM THẤY|Không có commit")


def _cell(v, flags: bool = False, key: bool = False) -> str:
    if flags:
        xs = v if isinstance(v, list) else [x for x in str(v or "").split(";") if x.strip()]
        return "".join(f'<span class="f{" bad" if _BAD.search(x) else ""}">{html.escape(str(x).strip())}</span>' for x in xs)
    return html.escape("" if v is None else str(v))


def render(r: dict, auto: bool = False) -> str:
    e = html.escape
    when = datetime.fromisoformat(r["created"]).strftime("%d/%m/%Y %H:%M")
    sub = " · ".join(x for x in [r.get("by"), f"Tạo lúc {when}", r.get("subtitle")] if x)
    parts = [f"<h1>{e(r['title'])}</h1><div class='sub'>{e(sub)}</div>"]
    if r.get("summary"):
        parts.append("<div class='sum'>" + "".join(f"<div><b>{e(str(v))}</b><span>{e(str(k))}</span></div>"
                                                   for k, v in r["summary"]) + "</div>")
    if r.get("note"):
        parts.append(f"<div class='note'>{e(r['note'])}</div>")
    for s in r.get("sections", []):
        if s.get("heading"):
            parts.append(f"<h2>{e(s['heading'])} <small>({len(s['rows'])})</small></h2>")
        if not s["rows"]:
            parts.append("<p class='empty'>Không có dữ liệu.</p>")
            continue
        fc, kc = s.get("flags_col"), s.get("key_col")
        parts.append("<table><thead><tr>" + "".join(f"<th>{e(c)}</th>" for c in s["columns"]) + "</tr></thead><tbody>"
                     + "".join("<tr>" + "".join(f"<td{' class=k' if i == kc else ''}>{_cell(v, i == fc)}</td>"
                                                for i, v in enumerate(row)) + "</tr>" for row in s["rows"])
                     + "</tbody></table>")
    parts.append(f"<div class='foot'>{e(r.get('source') or 'Trợ lý Jira + Gitea')} · mã bản in {e(r['id'])}</div>")
    fname = re.sub(r'[\\/:*?"<>|]+', " ", r["title"])[:80] + " " + r["created"][:10]
    script = ("<script>document.getElementById('pp').onclick=()=>print();"
              "document.getElementById('cc').onclick=()=>{window.close();history.length>1&&history.back();};"
              + ("addEventListener('load',()=>setTimeout(print,300));" if auto else "") + "</script>")
    return ("<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<title>{e(fname)}</title><style>{CSS}</style></head><body>"
            "<div class='bar'><button class='p' id='pp'>In / Lưu PDF</button><button class='c' id='cc'>Đóng</button>"
            "<span>Trong hộp thoại in, chọn <b>Lưu dưới dạng PDF</b> (Save as PDF / Microsoft Print to PDF) để lưu file.</span></div>"
            f"<div class='page'>{''.join(parts)}</div>{script}</body></html>")
