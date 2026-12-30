"""Xuất báo cáo ra FILE PDF (tải về) bằng thư viện reportlab.

Dùng cho: công cụ export_pdf trong chat ("xuất pdf các nhiệm vụ còn tồn tại của project VS1") và nút "Tải PDF" trên các
tab Nhiệm vụ quan trọng / Giám sát / Scrum. Mỗi bản lưu exports/<id>.json + exports/<id>.pdf (giữ KEEP_DAYS ngày),
tải tại /export/<id>.pdf.

Báo cáo: {"title", "subtitle", "by", "summary": [[nhãn, giá trị]], "note", "source",
          "sections": [{"heading", "columns": [...], "rows": [[...]], "flags_col", "key_col"}]}
Ô của cột cảnh báo là danh sách chuỗi (hoặc chuỗi cách nhau bởi ';').

Font: cần font TrueType có tiếng Việt. Tự tìm Segoe UI / Arial / Tahoma (Windows), DejaVu / Noto / Liberation (Linux);
hoặc đặt PDF_FONT, PDF_FONT_BOLD (đường dẫn file .ttf) trong .env.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

DIR = Path(__file__).with_name("exports")
KEEP_DAYS = 30
MAX_ROWS = 5000
_lock = threading.Lock()

# ---------------- màu & kiểu ----------------
ACCENT = "#1F3A93"       # xanh đậm: dải tiêu đề, hàng tiêu đề bảng
ACCENT_SOFT = "#E8EDFA"
INK, MUTED, LINE, ZEBRA = "#1D2330", "#5B6474", "#D5DAE3", "#F6F8FB"
BAD, BAD_BG, WARN, WARN_BG, OK, OK_BG = "#B42318", "#FDECEA", "#B4560F", "#FFF4E8", "#1F7A4A", "#E9F6EF"
_BAD = re.compile(r"QUÁ HẠN|CHƯA GIAO|chưa có commit|ĐÃ ĐÓNG|ĐẾN GIỜ NHẮC|KHÔNG TÌM THẤY|Không có commit", re.I)
_DONE = re.compile(r"\b(done|closed|resolved|xong|hoàn thành)\b", re.I)
_DOING = re.compile(r"progress|review|testing|đang|doing", re.I)

# Độ rộng tương đối theo tên cột (cột lạ = 1)
_WEIGHTS = {"#": .35, "id": .45, "mã": .8, "issue": .8, "tiêu đề": 3.0, "nhiệm vụ": 3.0, "loại": .7, "trạng thái": 1.05,
            "người làm": 1.35, "ưu tiên": .75, "hạn": 1.25, "sprint": 1.1, "cảnh báo": 2.6, "commit": .9, "pr": .9,
            "nguồn / nhắc": 1.6, "ghi chú": 1.6, "pi": .45, "iteration": .8, "bắt đầu": 1.25, "kết thúc": 1.25,
            "vs": 1, "pm": 1.6, "team lead": 1.6, "project": .9, "kênh": 1.1, "số việc": .6, "nguồn": 1.25,
            "comment mới nhất": 2.8}


# ---------------- lưu trữ ----------------
def _clean():
    cutoff = datetime.now() - timedelta(days=KEEP_DAYS)
    for p in list(DIR.glob("*.json")) + list(DIR.glob("*.pdf")):
        try:
            if datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                p.unlink()
        except OSError:
            pass


def _valid_id(rid: str) -> bool:
    return bool(re.fullmatch(r"\d{8}-[0-9a-f]{8}", rid or ""))


def normalize(report: dict) -> dict:
    """Kiểm tra / chuẩn hoá báo cáo (kể cả báo cáo do giao diện web gửi lên)."""
    if not isinstance(report, dict) or not str(report.get("title") or "").strip():
        raise ValueError("Báo cáo cần có tiêu đề")
    out = {k: str(report[k])[:2000] for k in ("title", "subtitle", "by", "note", "source") if report.get(k)}
    out["summary"] = [[str(a)[:60], str(b)[:40]] for a, b in (report.get("summary") or [])[:12]]
    secs, total = [], 0
    for s in (report.get("sections") or [])[:200]:
        cols = [str(c)[:60] for c in (s.get("columns") or [])][:14]
        if not cols:
            continue
        rows = []
        for r in (s.get("rows") or []):
            r = list(r)[:len(cols)] + [""] * max(0, len(cols) - len(r))
            rows.append([c if isinstance(c, list) else ("" if c is None else str(c)[:3000]) for c in r])
        total += len(rows)
        if total > MAX_ROWS:
            raise ValueError(f"Báo cáo quá lớn (> {MAX_ROWS} dòng); thu hẹp phạm vi")
        secs.append({"heading": str(s["heading"])[:200] if s.get("heading") else None, "columns": cols, "rows": rows,
                     "flags_col": s.get("flags_col") if isinstance(s.get("flags_col"), int) else None,
                     "key_col": s.get("key_col") if isinstance(s.get("key_col"), int) else None})
    out["sections"] = secs
    return out


def save(report: dict) -> str:
    """Lưu báo cáo và tạo file PDF; trả mã bản in."""
    report = normalize(report)
    DIR.mkdir(exist_ok=True)
    rid = datetime.now().strftime("%Y%m%d") + "-" + secrets.token_hex(4)
    report = {"id": rid, "created": datetime.now().isoformat(timespec="minutes"), **report}
    pdf = render_pdf(report)
    with _lock:
        _clean()
        (DIR / f"{rid}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        (DIR / f"{rid}.pdf").write_bytes(pdf)
    return rid


def load(rid: str) -> dict | None:
    if not _valid_id(rid):
        return None
    p = DIR / f"{rid}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def pdf_path(rid: str) -> Path | None:
    p = DIR / f"{rid}.pdf"
    return p if _valid_id(rid) and p.exists() else None


def url(rid: str) -> str:
    return f"/export/{rid}.pdf"


def filename(report: dict) -> str:
    """Tên file tải về, KHÔNG DẤU để mọi trình duyệt đều giữ đúng tên: 'Danh sach viec - project VS1 2026-12-23.pdf'.
    (Tiêu đề bên trong PDF vẫn có dấu.)"""
    import unicodedata
    name = (report.get("title") or "bao-cao").replace("—", "-").replace("đ", "d").replace("Đ", "D")
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r'[\\/:*?"<>|\r\n;]+', " ", name)
    return re.sub(r"\s+", " ", name).strip()[:90] + " " + (report.get("created") or "")[:10] + ".pdf"


# ---------------- font ----------------
_FONT = None


def _font_candidates() -> list[tuple[str, str]]:
    try:
        import config
        get = config._get
    except BaseException:       # chưa có .env (vd lúc cai-offline.bat kiểm tra) -> chỉ đọc biến môi trường
        get = lambda k, d="": os.environ.get(k, d)
    env = (get("PDF_FONT", "") or "").strip(), (get("PDF_FONT_BOLD", "") or "").strip()
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    cands = [env] if env[0] else []
    cands += [(str(win / a), str(win / b)) for a, b in (("segoeui.ttf", "segoeuib.ttf"), ("arial.ttf", "arialbd.ttf"),
                                                        ("tahoma.ttf", "tahomabd.ttf"), ("calibri.ttf", "calibrib.ttf"))]
    for base in ("/usr/share/fonts/truetype", "/usr/share/fonts", "/Library/Fonts", "/System/Library/Fonts/Supplemental"):
        cands += [(f"{base}/dejavu/DejaVuSans.ttf", f"{base}/dejavu/DejaVuSans-Bold.ttf"),
                  (f"{base}/noto/NotoSans-Regular.ttf", f"{base}/noto/NotoSans-Bold.ttf"),
                  (f"{base}/liberation/LiberationSans-Regular.ttf", f"{base}/liberation/LiberationSans-Bold.ttf"),
                  (f"{base}/Arial.ttf", f"{base}/Arial Bold.ttf")]
    return cands


def fonts() -> tuple[str, str]:
    """Đăng ký font TrueType có tiếng Việt với reportlab; trả (tên thường, tên đậm)."""
    global _FONT
    if _FONT:
        return _FONT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for reg, bold in _font_candidates():
        if reg and Path(reg).is_file():
            try:
                pdfmetrics.registerFont(TTFont("VN", reg))
                pdfmetrics.registerFont(TTFont("VN-Bold", bold if bold and Path(bold).is_file() else reg))
                from reportlab.lib.fonts import addMapping
                addMapping("VN", 0, 0, "VN")
                addMapping("VN", 1, 0, "VN-Bold")
                addMapping("VN", 0, 1, "VN")
                addMapping("VN", 1, 1, "VN-Bold")
                _FONT = ("VN", "VN-Bold")
                return _FONT
            except Exception:
                continue
    raise RuntimeError("Không tìm thấy font TrueType có tiếng Việt để tạo PDF. Đặt PDF_FONT=đường dẫn .ttf "
                       "(và PDF_FONT_BOLD) trong .env, vd C:\\Windows\\Fonts\\arial.ttf")


def check() -> dict:
    """Tình trạng tạo PDF (thư viện + font) cho check_connections / giao diện."""
    try:
        import reportlab
    except ImportError:
        return {"ok": False, "error": "Chưa cài reportlab: chạy  py -m pip install -r requirements.txt"}
    try:
        f = fonts()
        from reportlab.pdfbase import pdfmetrics
        return {"ok": True, "reportlab": reportlab.Version, "font": pdfmetrics.getFont(f[0]).face.filename}
    except Exception as e:
        return {"ok": False, "reportlab": reportlab.Version, "error": str(e)}


# ---------------- dựng PDF ----------------
def _txt(v) -> str:
    return escape("" if v is None else str(v)).replace("\n", "<br/>")


def render_pdf(r: dict) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_RIGHT
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas as rl_canvas
        from reportlab.platypus import (CondPageBreak, KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer,
                                        Table, TableStyle)
    except ImportError:
        raise RuntimeError("Chưa cài thư viện reportlab để tạo PDF: chạy  py -m pip install -r requirements.txt") from None
    import io

    reg, bold = fonts()
    C = colors.HexColor
    page = landscape(A4)
    margin = 14 * mm
    width = page[0] - 2 * margin
    created = datetime.fromisoformat(r["created"]).strftime("%d/%m/%Y %H:%M") if r.get("created") else ""

    st = lambda name, **kw: ParagraphStyle(name, fontName=kw.pop("font", reg), textColor=C(kw.pop("color", INK)), **kw)
    S = {
        "title": st("t", font=bold, fontSize=19, leading=23, color="#FFFFFF"),
        "sub": st("s", fontSize=9.5, leading=13, color="#DCE3F7"),
        "meta": st("m", fontSize=8.5, leading=11, color="#DCE3F7", alignment=TA_RIGHT),
        "kpi_n": st("kn", font=bold, fontSize=17, leading=20),
        "kpi_l": st("kl", fontSize=8, leading=10, color=MUTED),
        "note": st("n", fontSize=9, leading=12, color=WARN),
        "h": st("h", font=bold, fontSize=11.5, leading=14, color=ACCENT),
        "th": st("th", font=bold, fontSize=8.5, leading=10.5, color="#FFFFFF"),
        "td": st("td", fontSize=8.5, leading=11),
        "key": st("k", font=bold, fontSize=8.5, leading=11, color=ACCENT),
        "empty": st("e", fontSize=9, leading=12, color=MUTED),
    }

    story = []
    # --- khối tiêu đề (trang đầu) ---
    right = [Paragraph(_txt(x), S["meta"]) for x in (r.get("by"), f"Tạo lúc {created}" if created else None) if x]
    head = Table([[[Paragraph(_txt(r["title"]), S["title"])] + ([Spacer(1, 3), Paragraph(_txt(r["subtitle"]), S["sub"])]
                                                               if r.get("subtitle") else []), right]],
                 colWidths=[width * .72, width * .28])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(ACCENT)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
    story += [head, Spacer(1, 8)]

    # --- ô số liệu ---
    if r.get("summary"):
        cells, styles = [], []
        n = len(r["summary"])
        for i, (label, val) in enumerate(r["summary"]):
            hot = bool(re.search(r"quá hạn|cảnh báo|chưa giao|đến giờ|đứng yên", label, re.I)) and str(val).strip() not in ("0", "0%")
            good = bool(re.search(r"đã xong|% xong", label, re.I))
            color, bg = (BAD, BAD_BG) if hot else (OK, OK_BG) if good else (ACCENT, ACCENT_SOFT)
            cells.append([Paragraph(_txt(val), ParagraphStyle(f"kn{i}", parent=S["kpi_n"], textColor=C(color))),
                          Paragraph(_txt(label), S["kpi_l"])])
            styles += [("BACKGROUND", (i, 0), (i, 0), C(bg)), ("LINEBEFORE", (i, 0), (i, 0), 3, C(color))]
        gap = 4
        kpi = Table([cells], colWidths=[(width - gap * (n - 1)) / n] * n)
        kpi.setStyle(TableStyle(styles + [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                                          ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story += [kpi, Spacer(1, 8)]

    if r.get("note"):
        nt = Table([[Paragraph("⚠ " + _txt(r["note"]), S["note"])]], colWidths=[width])
        nt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(WARN_BG)), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                                ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story += [nt, Spacer(1, 8)]

    # --- các bảng ---
    def flags_par(v):
        xs = v if isinstance(v, list) else [x for x in str(v or "").split(";")]
        xs = [str(x).strip() for x in xs if str(x).strip()]
        return Paragraph("<br/>".join(f'<font color="{BAD if _BAD.search(x) else WARN}">● {_txt(x)}</font>' for x in xs), S["td"])

    def cell(v, col: str, i: int, sec: dict):
        if i == sec.get("flags_col"):
            return flags_par(v)
        v = ", ".join(map(str, v)) if isinstance(v, list) else v
        if i == sec.get("key_col"):
            return Paragraph(_txt(v), S["key"])
        c = col.lower()
        if c == "trạng thái" and v:
            color = OK if _DONE.search(str(v)) else ACCENT if _DOING.search(str(v)) else MUTED
            return Paragraph(f'<font color="{color}">{_txt(v)}</font>', S["td"])
        if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):     # ngày ISO -> dd/mm/yyyy (không xuống dòng giữa ngày)
            late = c == "hạn" and str(v) < datetime.now().date().isoformat() and sec.get("flags_col") is not None
            d = f"{v[8:10]}/{v[5:7]}/{v[:4]}"
            return Paragraph(f'<font color="{BAD}">{d}</font>' if late else d, S["td"])
        return Paragraph(_txt(v), S["td"])

    for sec in r.get("sections", []):
        block = []
        if sec.get("heading"):
            story.append(CondPageBreak(32 * mm))     # không để tiêu đề nhóm nằm lẻ cuối trang
            h = Table([[Paragraph(f'{_txt(sec["heading"])}  <font color="{MUTED}" size="9">({len(sec["rows"])})</font>', S["h"])]],
                      colWidths=[width])
            h.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.2, C(ACCENT)), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
            block += [h, Spacer(1, 4)]
        if not sec["rows"]:
            story += block + [Paragraph("Không có dữ liệu.", S["empty"]), Spacer(1, 8)]
            continue
        cols = sec["columns"]
        w = [_WEIGHTS.get(c.lower(), 1.0) for c in cols]
        widths = [width * x / sum(w) for x in w]
        data = [[Paragraph(_txt(c), S["th"]) for c in cols]] + \
               [[cell(v, cols[i], i, sec) for i, v in enumerate(row)] for row in sec["rows"]]
        t = LongTable(data, colWidths=widths, repeatRows=1)
        ts = [("BACKGROUND", (0, 0), (-1, 0), C(ACCENT)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("LINEBELOW", (0, 1), (-1, -1), .4, C(LINE)), ("LEFTPADDING", (0, 0), (-1, -1), 5),
              ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        ts += [("BACKGROUND", (0, i), (-1, i), C(ZEBRA)) for i in range(2, len(data), 2)]
        t.setStyle(TableStyle(ts))
        # tiêu đề nhóm đi cùng vài dòng đầu của bảng, không đứng lẻ cuối trang
        story += ([KeepTogether(block + [t])] if len(data) <= 8 else block + [t]) + [Spacer(1, 10)]

    # --- đầu / chân trang, "Trang x / y" ---
    title, source = r["title"], r.get("source") or "Trợ lý Jira + Gitea"

    class Numbered(rl_canvas.Canvas):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._pages)
            for p in self._pages:
                self.__dict__.update(p)
                self._decorate(n)
                super().showPage()
            super().save()

        def _decorate(self, total: int):
            self.saveState()
            self.setStrokeColor(C(LINE))
            self.setLineWidth(.6)
            self.line(margin, 10 * mm, page[0] - margin, 10 * mm)
            self.setFont(reg, 7.5)
            self.setFillColor(C(MUTED))
            src = source if len(source) <= 150 else source[:147] + "…"
            self.drawString(margin, 6.2 * mm, src)
            self.drawRightString(page[0] - margin, 6.2 * mm, f"Trang {self._pageNumber} / {total}")
            if self._pageNumber > 1:     # đầu trang thu gọn từ trang 2
                self.setFont(bold, 9)
                self.setFillColor(C(ACCENT))
                self.drawString(margin, page[1] - 8.5 * mm, title[:120])
                self.setFont(reg, 7.5)
                self.setFillColor(C(MUTED))
                self.drawRightString(page[0] - margin, page[1] - 8.5 * mm, created)
                self.line(margin, page[1] - 10 * mm, page[0] - margin, page[1] - 10 * mm)
            self.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=margin, rightMargin=margin, topMargin=13 * mm,
                            bottomMargin=14 * mm, title=title, author=r.get("by") or "", subject=r.get("subtitle") or "",
                            creator="Trợ lý Jira + Gitea")
    doc.build(story, canvasmaker=Numbered)
    return buf.getvalue()
