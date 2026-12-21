"""Client Confluence Server/Data Center (REST API, Basic auth): đọc trang, bảng, ảnh đính kèm."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote_plus, urlparse

import requests

import config


class ConfluenceError(Exception):
    pass


def base_url() -> str:
    if config.CONFLUENCE_URL:
        return config.CONFLUENCE_URL.rstrip("/")
    page = config.CONFLUENCE_PAGE or ""
    m = re.match(r"(https?://[^/]+(?:/confluence)?)(?=/(?:display|pages|spaces|rest|download)/)", page)
    if m:
        return m.group(1)
    u = urlparse(page)
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""


class ConfluenceClient:
    def __init__(self):
        if not (config.CONFLUENCE_PAGE and config.CONFLUENCE_USER and config.CONFLUENCE_PASSWORD):
            raise ConfluenceError("Chưa cấu hình Confluence: cần CONFLUENCE_PAGE, CONFLUENCE_USER, CONFLUENCE_PASSWORD "
                                  "(trong .env, hoặc gõ /confluence trong khung chat)")
        self.base = base_url()
        if not self.base:
            raise ConfluenceError("Không xác định được địa chỉ Confluence; đặt CONFLUENCE_URL")
        self.s = requests.Session()
        self.s.auth = (config.CONFLUENCE_USER, config.CONFLUENCE_PASSWORD)
        self.s.headers["Accept"] = "application/json"
        self.s.verify = config.VERIFY_SSL
        self.s.trust_env = config.USE_SYSTEM_PROXY

    def _get(self, path: str, raw: bool = False, **kw):
        url = path if path.startswith("http") else f"{self.base}{path}"
        try:
            r = self.s.get(url, timeout=(config.CONNECT_TIMEOUT, 60), **kw)
        except requests.exceptions.ConnectionError as e:
            raise ConfluenceError(f"Không kết nối được tới Confluence ({self.base}): {type(e).__name__}") from None
        if r.status_code == 401:
            raise ConfluenceError("Confluence từ chối đăng nhập (401): sai user/mật khẩu, hoặc tài khoản cần nhập CAPTCHA trên web")
        if r.status_code >= 400:
            raise ConfluenceError(f"Confluence GET {path} -> {r.status_code}: {r.text[:200]}")
        return r if raw else r.json()

    def page_id(self, page: str | None = None) -> str:
        """Nhận pageId, hoặc link dạng ...?pageId=123, /pages/123/..., /display/SPACE/Tieu+de."""
        page = (page or config.CONFLUENCE_PAGE).strip()
        if page.isdigit():
            return page
        u = urlparse(page)
        q = parse_qs(u.query)
        if q.get("pageId"):
            return q["pageId"][0]
        m = re.search(r"/pages/(\d+)", u.path)
        if m:
            return m.group(1)
        m = re.search(r"/display/([^/]+)/([^/?#]+)", u.path)
        if m:
            data = self._get("/rest/api/content", params={"spaceKey": m.group(1), "title": unquote_plus(m.group(2)),
                                                          "type": "page"})
            if data.get("results"):
                return data["results"][0]["id"]
            raise ConfluenceError(f"Không thấy trang '{unquote_plus(m.group(2))}' trong space {m.group(1)}")
        raise ConfluenceError(f"Không hiểu link trang Confluence: {page}")

    def page(self, page: str | None = None) -> dict:
        pid = self.page_id(page)
        d = self._get(f"/rest/api/content/{pid}", params={"expand": "body.storage,version"})
        return {"id": pid, "title": d.get("title"), "version": (d.get("version") or {}).get("number"),
                "html": ((d.get("body") or {}).get("storage") or {}).get("value", "")}

    def attachments(self, page_id: str) -> list[dict]:
        d = self._get(f"/rest/api/content/{page_id}/child/attachment", params={"limit": 200})
        return [{"title": a["title"], "media": (a.get("metadata") or {}).get("mediaType", ""),
                 "download": (a.get("_links") or {}).get("download", "")} for a in d.get("results", [])]

    def download(self, link: str) -> bytes:
        return self._get(link, raw=True).content

    def page_images(self, page: dict) -> list[tuple[str, bytes, str]]:
        """Ảnh trong trang (theo thứ tự xuất hiện): [(tên, bytes, mime)]."""
        names = re.findall(r'<ri:attachment\s+ri:filename="([^"]+)"', page["html"])
        urls = re.findall(r'<ri:url\s+ri:value="([^"]+)"', page["html"])
        atts = {a["title"]: a for a in self.attachments(page["id"])}
        out = []
        for n in names:
            a = atts.get(n)
            if a and a["media"].startswith("image/"):
                out.append((n, self.download(a["download"]), a["media"]))
        for u in urls:
            if re.search(r"\.(png|jpe?g|gif|webp)(\?|$)", u, re.I):
                out.append((u.rsplit("/", 1)[-1], self.download(u), "image/" + u.rsplit(".", 1)[-1].split("?")[0].lower()
                            .replace("jpg", "jpeg")))
        return out
