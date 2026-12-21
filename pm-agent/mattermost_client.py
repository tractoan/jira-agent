"""Client Mattermost (API v4).

Hai cách xác thực:
  - MM_USER + MM_PASSWORD: đăng nhập như người dùng (POST /users/login), lấy token phiên; tự đăng nhập lại khi hết phiên.
  - MM_TOKEN: token của bot account / personal access token.
"""
from __future__ import annotations

import threading

import requests

import config


class MattermostError(Exception):
    pass


_session_token = {"value": ""}       # dùng chung cho mọi lần tạo client trong tiến trình -> không đăng nhập lại liên tục
_login_lock = threading.Lock()


class MattermostClient:
    def __init__(self):
        if not config.MM_CONFIGURED:
            raise MattermostError("Chưa cấu hình Mattermost: cần MM_URL và MM_USER + MM_PASSWORD (hoặc MM_TOKEN) trong .env")
        self.base = f"{config.MM_URL}/api/v4"
        self.s = requests.Session()
        self.s.headers.update({"Content-Type": "application/json"})
        self.s.verify = config.VERIFY_SSL
        self.s.trust_env = config.USE_SYSTEM_PROXY
        self._me = None
        self._user_cache: dict[str, dict] = {}
        if config.MM_TOKEN:
            self._set_token(config.MM_TOKEN)
        elif _session_token["value"]:
            self._set_token(_session_token["value"])
        else:
            self.login()

    def _set_token(self, token: str):
        self.s.headers["Authorization"] = f"Bearer {token}"

    def login(self):
        """Đăng nhập bằng tài khoản; token phiên nằm trong header 'Token' của phản hồi."""
        with _login_lock:
            r = self._raw("POST", "/users/login", json={"login_id": config.MM_USER, "password": config.MM_PASSWORD})
            if r.status_code >= 400:
                try:
                    msg = r.json().get("message", "")
                    err_id = r.json().get("id", "")
                except ValueError:
                    msg, err_id = r.text[:200], ""
                if "mfa" in err_id.lower():
                    msg += " (tài khoản bật MFA: hãy dùng một tài khoản riêng không bật MFA cho trợ lý)"
                raise MattermostError(f"Đăng nhập Mattermost bằng '{config.MM_USER}' thất bại ({r.status_code}): {msg}")
            token = r.headers.get("Token")
            if not token:
                raise MattermostError("Mattermost không trả về token phiên sau khi đăng nhập")
            _session_token["value"] = token
            self._set_token(token)
            self._me = r.json()

    def _raw(self, method: str, path: str, **kw):
        try:
            r = self.s.request(method, f"{self.base}{path}", timeout=(config.CONNECT_TIMEOUT, 30), **kw)
        except requests.exceptions.ConnectTimeout:
            raise MattermostError(f"Không kết nối được tới Mattermost ({config.MM_URL}): hết thời gian chờ. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        except requests.exceptions.ConnectionError as e:
            raise MattermostError(f"Không kết nối được tới Mattermost ({config.MM_URL}): {type(e).__name__}. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        return r

    def _req(self, method: str, path: str, **kw):
        r = self._raw(method, path, **kw)
        if r.status_code == 401 and not config.MM_TOKEN:   # phiên hết hạn -> đăng nhập lại một lần rồi thử lại
            self.login()
            r = self._raw(method, path, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text[:200])
            except ValueError:
                msg = r.text[:200]
            raise MattermostError(f"Mattermost {method} {path} -> {r.status_code}: {msg}")
        return r.json() if r.content else {}

    # ---------- người dùng ----------
    def me(self) -> dict:
        if self._me is None:
            self._me = self._req("GET", "/users/me")
        return self._me

    def user(self, username: str) -> dict:
        key = username.lower().lstrip("@")
        if key not in self._user_cache:
            self._user_cache[key] = self._req("GET", f"/users/username/{key}")
        return self._user_cache[key]

    def user_by_email(self, email: str) -> dict:
        return self._req("GET", f"/users/email/{email}")

    def list_users(self, limit: int = 5000) -> list[dict]:
        out, page = [], 0
        while len(out) < limit:
            batch = self._req("GET", "/users", params={"page": page, "per_page": 200, "active": "true"})
            out += batch
            if len(batch) < 200:
                break
            page += 1
        return [{"id": u["id"], "username": u["username"], "email": (u.get("email") or "").lower(),
                 "name": f"{u.get('first_name', '')} {u.get('last_name', '')}".strip(), "is_bot": u.get("is_bot", False)}
                for u in out]

    # ---------- kênh ----------
    def my_channels(self) -> list[dict]:
        """Các kênh bot là thành viên (chỉ đăng được vào những kênh này)."""
        out = []
        for t in self._req("GET", "/users/me/teams"):
            for c in self._req("GET", f"/users/me/teams/{t['id']}/channels"):
                if c.get("type") in ("O", "P"):
                    out.append({"id": c["id"], "team": t["name"], "name": c["name"],
                                "display_name": c.get("display_name", ""), "purpose": (c.get("purpose") or "")[:120],
                                "ref": f"{t['name']}/{c['name']}"})
        return out

    def channel_by_name(self, team: str, name: str) -> dict:
        return self._req("GET", f"/teams/name/{team}/channels/name/{name}")

    # ---------- gửi ----------
    def post(self, channel_id: str, message: str) -> dict:
        p = self._req("POST", "/posts", json={"channel_id": channel_id, "message": message})
        return {"post_id": p.get("id"), "channel_id": channel_id}

    def dm(self, username: str, message: str) -> dict:
        uid = self.user(username)["id"]
        ch = self._req("POST", "/channels/direct", json=[self.me()["id"], uid])
        return {**self.post(ch["id"], message), "to": username}
