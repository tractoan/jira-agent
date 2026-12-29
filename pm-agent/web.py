"""Giao diện web cho trợ lý Jira + Gitea (chỉ dùng thư viện chuẩn + requests).

    python web.py            # mở http://<máy chủ>:8000
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import traceback
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config
from agent import Agent
from directory import directory

WEB_HOST = config._get("WEB_HOST", "0.0.0.0")
WEB_PORT = int(config._get("WEB_PORT", "8000"))
WEB_PASSWORD = config._get("WEB_PASSWORD", "")
CONFIRM_TIMEOUT = 600  # giây chờ người dùng bấm Đồng ý/Huỷ
SESSION_TTL = 12 * 3600

STATIC = Path(__file__).with_name("static")
_secret = secrets.token_bytes(32)


class Session:
    """Một phiên chat: agent riêng + trạng thái để trình duyệt hỏi vòng (polling)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"          # idle | running | confirm
        self.logs: list[str] = []
        self.history: list[dict] = []  # [{role, text}]
        self.pending: dict | None = None
        self._decision = threading.Event()
        self._approved = False
        self.last_seen = time.time()
        self.agent = Agent(confirm=self._confirm, log=self._log)

    # Gọi từ luồng agent: chờ người dùng quyết định trên web
    def _confirm(self, name: str, args: dict) -> bool:
        with self.lock:
            self.pending = {"name": name, "args": args}
            self.state = "confirm"
            self._decision.clear()
        ok = self._decision.wait(CONFIRM_TIMEOUT) and self._approved
        with self.lock:
            self.logs.append(f"{'✔ Đã đồng ý' if ok else '✖ Đã huỷ'}: {name}")
            self.pending = None
            self.state = "running"
        return ok

    def decide(self, approved: bool):
        self._approved = approved
        self._decision.set()

    def _log(self, line: str):
        with self.lock:
            self.logs.append(line.strip())

    def ask(self, text: str) -> bool:
        if text.strip().lower().startswith("/confluence"):
            shown, reply = local_command(text)
            with self.lock:
                self.history += [{"role": "user", "text": shown}, {"role": "assistant", "text": reply}]
            return True
        with self.lock:
            if self.state != "idle":
                return False
            self.state = "running"
            self.logs = []
            self.history.append({"role": "user", "text": text})
        threading.Thread(target=self._run, args=(text,), daemon=True).start()
        return True

    def _run(self, text: str):
        try:
            reply = self.agent.ask(text)
        except Exception as e:
            traceback.print_exc()
            reply = f"**Lỗi:** {e}"
        with self.lock:
            self.history.append({"role": "assistant", "text": reply, "logs": list(self.logs)})
            self.state = "idle"

    def reset(self):
        with self.lock:
            if self.state != "idle":
                return False
            self.agent.reset()
            self.history, self.logs = [], []
            return True

    def snapshot(self) -> dict:
        with self.lock:
            return {"state": self.state, "logs": self.logs, "pending": self.pending, "history": self.history}


def local_command(text: str) -> tuple[str, str]:
    """Lệnh cấu hình Confluence gõ trong khung chat: xử lý tại máy, KHÔNG gửi qua LLM (mật khẩu không lọt ra ngoài).
    /confluence                     -> trạng thái
    /confluence url <link trang>    /confluence user <tài khoản>    /confluence password <mật khẩu>"""
    parts = text.strip().split(None, 2)
    sub = parts[1].lower() if len(parts) > 1 else ""
    val = parts[2].strip() if len(parts) > 2 else ""
    keys = {"url": "CONFLUENCE_PAGE", "link": "CONFLUENCE_PAGE", "page": "CONFLUENCE_PAGE",
            "user": "CONFLUENCE_USER", "password": "CONFLUENCE_PASSWORD", "pass": "CONFLUENCE_PASSWORD",
            "matkhau": "CONFLUENCE_PASSWORD"}
    if sub in keys and val:
        config.save_env(keys[sub], val)
        shown = f"/confluence {sub} " + ("••••••••" if keys[sub] == "CONFLUENCE_PASSWORD" else val)
        msg = {"CONFLUENCE_PAGE": f"Đã lưu trang lịch sprint: {val}", "CONFLUENCE_USER": f"Đã lưu tài khoản Confluence: {val}",
               "CONFLUENCE_PASSWORD": "Đã lưu mật khẩu Confluence vào `.env` trên máy này (không gửi qua LLM)."}[keys[sub]]
    else:
        shown = text.split()[0] + (" " + sub if sub else "")
        msg = ("**Cấu hình Confluence** (xử lý tại máy, không gửi qua LLM)\n"
               "- `/confluence url <link trang lịch sprint>`\n- `/confluence user <tài khoản>`\n"
               "- `/confluence password <mật khẩu>`")
    ok = bool(config.CONFLUENCE_PAGE and config.CONFLUENCE_USER and config.CONFLUENCE_PASSWORD)
    msg += (f"\n\nTrạng thái: trang `{config.CONFLUENCE_PAGE or '—'}`, tài khoản `{config.CONFLUENCE_USER or '—'}`, "
            f"mật khẩu {'đã đặt' if config.CONFLUENCE_PASSWORD else 'CHƯA đặt'}."
            + (" Gõ: *đồng bộ lịch sprint* để thử." if ok else ""))
    return shown, msg


SESSIONS: dict[str, Session] = {}
SESSIONS_LOCK = threading.Lock()


def _sign(value: str) -> str:
    return value + "." + hmac.new(_secret, value.encode(), hashlib.sha256).hexdigest()[:32]


def _unsign(token: str) -> str | None:
    value, _, _sig = token.rpartition(".")
    return value if value and hmac.compare_digest(_sign(value), token) else None


class Handler(BaseHTTPRequestHandler):
    server_version = "JiraGiteaAgent"

    def log_message(self, fmt, *args):
        if "/api/poll" not in (args[0] if args else ""):
            super().log_message(fmt, *args)

    # ---------- tiện ích ----------
    def _session_id(self) -> str | None:
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return _unsign(c["sid"].value) if "sid" in c else None

    def _session(self) -> Session | None:
        sid = self._session_id()
        if not sid:
            return None
        with SESSIONS_LOCK:
            now = time.time()
            for k in [k for k, s in SESSIONS.items() if now - s.last_seen > SESSION_TTL and s.state == "idle"]:
                del SESSIONS[k]
            s = SESSIONS.get(sid)
            if s:
                s.last_seen = now
            return s

    def _json(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def _new_session_cookie(self) -> dict:
        sid = secrets.token_urlsafe(24)
        with SESSIONS_LOCK:
            SESSIONS[sid] = Session()
        return {"Set-Cookie": f"sid={_sign(sid)}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}"}

    # ---------- định tuyến ----------
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = (STATIC / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/me":
            s = self._session()
            return self._json({"logged_in": bool(s), "need_password": bool(WEB_PASSWORD),
                               "project": config.JIRA_DEFAULT_PROJECT, "model": config.LLM_MODEL,
                               "jira_url": config.JIRA_URL, "directory": directory.status(),
                               "profile": {**__import__("roles").profile(), "scope": __import__("roles").scope_text()},
                               "ui": {"show_monitor": __import__("roles").show_monitor_tab(),
                                      "perf_warnings": config.perf_warnings()}})
        s = self._session()
        if not s:
            return self._json({"error": "Chưa đăng nhập"}, 401)
        if self.path == "/api/poll":
            return self._json(s.snapshot())
        if self.path.startswith("/export/"):         # file PDF do export_pdf / nút "Tải PDF" tạo
            import exports
            rid = re.sub(r"\.pdf$", "", self.path.split("?")[0].rsplit("/", 1)[-1])
            p, r = exports.pdf_path(rid), exports.load(rid)
            if not p or not r:
                return self._json({"error": "Không có file PDF này (đã quá 30 ngày hoặc sai mã)"}, 404)
            body = p.read_bytes()
            name = exports.filename(r)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/issue/transitions"):
            from urllib.parse import parse_qs, urlparse
            from tools import jira
            key = (parse_qs(urlparse(self.path).query).get("key") or [""])[0].upper()
            try:
                issue = jira.get_issue(key)
                try:
                    transitions, terr = jira.get_transitions(key), None
                except Exception as e:      # không lấy được bước chuyển -> các thao tác khác vẫn dùng được
                    transitions, terr = [], str(e)
                from tools import list_sprints
                try:
                    sprints = [{"id": x["id"], "name": x["name"], "state": x["state"], "end": (x.get("end") or "")[:10]}
                               for x in list_sprints(key.split("-")[0]) if "error" not in x]
                except Exception:
                    sprints = []
                return self._json({"key": key, "status": issue.get("status"), "assignee": issue.get("assignee"),
                                   "sprint": issue.get("sprint"), "sprints": sprints,
                                   "duedate": issue.get("duedate"), "transitions": transitions, "transitions_error": terr,
                                   "date_fields": {k: (v or {}).get("name") for k, v in jira.date_fields().items()},
                                   "mattermost": __import__("notify").enabled()})
            except Exception as e:
                return self._json({"error": str(e)}, 502)
        if self.path == "/api/scrum":
            import scheduler
            import tools
            try:
                cal = tools.sprint_calendar_show()
            except Exception as e:
                cal = {"error": str(e), "sprints": []}
            import value_streams as vsm
            vs = [{"name": v["name"], "code": v.get("code"), "pms": [tools._display(p) for p in v.get("pms", [])],
                   "projects": v.get("projects", []), "channel": v.get("channel")} for v in vsm.all_vs()]
            rules = [{"id": r["id"], "name": r.get("name"), "enabled": r.get("enabled", True),
                      "desc": scheduler.describe(r), "next": scheduler.next_runs(r, n=2),
                      "last": scheduler.last_runs(r["id"], 1)} for r in scheduler.rules()]
            return self._json({"calendar": cal, "vs": vs, "rules": rules,
                               "confluence": {"page": config.CONFLUENCE_PAGE, "user": config.CONFLUENCE_USER,
                                              "password_set": bool(config.CONFLUENCE_PASSWORD),
                                              "sync_time": config.CALENDAR_SYNC_TIME}})
        if self.path == "/api/notes":
            import notes
            try:
                import important
                return self._json({"due": [{"id": n["id"], "text": notes.fmt(n)} for n in notes.find("due")],
                                   "open": len(notes.find("open")),
                                   "important": [{"id": it["id"], "text": important.label(it), "jira": bool(it.get("key")),
                                                  "fired_at": it["remind"]["fired_at"]} for it in important.alerts()]})
            except ValueError as e:
                return self._json({"error": str(e)}, 500)
        if self.path == "/api/important":
            import important
            try:
                d = important.data()
            except ValueError as e:
                return self._json({"error": str(e)}, 500)
            items = [{"id": it["id"], "key": it.get("key"), "text": it.get("text"), "note": it.get("note"),
                      "manual": bool(it.get("manual")), "sources": it.get("sources", []), "added": it.get("added"),
                      "done": important.is_done(it), "flags": important.flags(it), **(it.get("snap") or {}),
                      "origin": important.source(it)["origin"], "source_label": important.source(it)["label"],
                      "due_state": important.due_state(it), "days_left": important.days_left(it),
                      **({"remind": {**it["remind"], "desc": important.describe_remind(it["remind"])}} if it.get("remind") else {})}
                     for it in d["items"]]
            rules = [{"id": r["id"], "name": r.get("name"), "desc": important.describe(r), "enabled": r.get("enabled", True),
                      "interval": r["interval"], "last_run": r.get("last_run"), "next": important.next_run(r),
                      "count": r.get("last_count"), "error": r.get("last_error"), "note": r.get("last_note"),
                      "excluded": d["excluded"].get(r["id"], [])}
                     for r in d["rules"]]
            vsl = __import__("value_streams").all_vs()
            choices = [{"value": p["key"], "label": p.get("name") or ""} for p in directory.data.get("projects", [])] + \
                      [{"value": "VS " + v["name"], "label": "value stream · " + ", ".join(v.get("projects", []))} for v in vsl]
            return self._json({"items": items, "rules": rules, "refreshed_at": d.get("refreshed_at"),
                               "loop": important.loop_status(), "choices": choices,
                               "repeats": important.REPEATS, "mattermost": __import__("notify").enabled(),
                               "soon_days": important.soon_days(), "due_states": important.DUE_STATES, "sorts": important.SORTS})
        if self.path.startswith("/api/report"):
            # Bảng giám sát chạy trực tiếp, không qua LLM -> nhanh và không tốn token
            from tools import monitor
            try:
                return self._json(monitor(max_issues=int(config._get("MONITOR_MAX_ISSUES", "500"))))
            except Exception as e:
                return self._json({"error": str(e)}, 500)
        self._json({"error": "Không tìm thấy"}, 404)

    def do_POST(self):
        data = self._body()
        if self.path == "/api/login":
            if WEB_PASSWORD and not hmac.compare_digest(str(data.get("password", "")), WEB_PASSWORD):
                time.sleep(1)
                return self._json({"error": "Sai mật khẩu"}, 401)
            return self._json({"ok": True}, headers=self._new_session_cookie())
        s = self._session()
        if not s:
            return self._json({"error": "Chưa đăng nhập"}, 401)
        if self.path == "/api/ask":
            text = str(data.get("text", "")).strip()
            if not text:
                return self._json({"error": "Nội dung trống"}, 400)
            if s.ask(text):
                return self._json({"ok": True})
            return self._json({"error": "Trợ lý đang xử lý yêu cầu trước"}, 409)
        if self.path == "/api/confirm":
            if s.state != "confirm":
                return self._json({"error": "Không có thao tác chờ xác nhận"}, 409)
            s.decide(bool(data.get("approved")))
            return self._json({"ok": True})
        if self.path == "/api/issue/action":
            import tools
            from roles import PolicyError
            try:
                return self._json(tools.run_direct(str(data.get("action")), dict(data.get("args") or {}),
                                                   execute=bool(data.get("execute"))))
            except tools.NoChange as e:
                return self._json({"unchanged": True, **e.payload})
            except tools.ResolveError as e:
                return self._json({"error": e.payload.get("error") or e.payload.get("message") or str(e.payload),
                                   "detail": e.payload}, 400)
            except PolicyError as e:
                return self._json({"error": str(e)}, 403)
            except Exception as e:
                return self._json({"error": str(e)}, 502)
        if self.path == "/api/scrum/sync":
            import tools
            try:
                return self._json(tools.sprint_calendar_sync())
            except Exception as e:
                return self._json({"error": str(e)}, 502)
        if self.path == "/api/scrum/confluence":
            for k, env in (("page", "CONFLUENCE_PAGE"), ("user", "CONFLUENCE_USER"), ("password", "CONFLUENCE_PASSWORD")):
                if str(data.get(k) or "").strip():
                    config.save_env(env, str(data[k]).strip())
            return self._json({"ok": True, "page": config.CONFLUENCE_PAGE, "user": config.CONFLUENCE_USER,
                               "password_set": bool(config.CONFLUENCE_PASSWORD)})
        if self.path == "/api/scrum/rule":
            import tools
            from roles import PolicyError
            rid, op = str(data.get("id")), data.get("op")
            try:
                if op == "preview":
                    return self._json(tools.schedule_preview(rid, data.get("sprint")))
                if op == "toggle":
                    args, _ = tools.prep_schedule_update({"id": rid, "enabled": bool(data.get("enabled"))})
                    return self._json(tools.apply_schedule_update(**args))
                if op == "send":
                    args, _ = tools.prep_schedule_send({"id": rid, "sprint": data.get("sprint")})
                    return self._json(tools.apply_schedule_send(**args))
                if op in ("add", "delete"):
                    # thêm / xoá từ tab Tự động hoá: execute=false trả nội dung xem trước, true thì lưu
                    if op == "add":
                        args, show = tools.prep_schedule_add(dict(data.get("rule") or {}))
                        apply = tools.apply_schedule_add
                    else:
                        args, show = tools.prep_schedule_update({"id": rid, "delete": True})
                        apply = tools.apply_schedule_update
                    if not data.get("execute"):
                        return self._json({"preview": show})
                    return self._json(apply(**args))
            except tools.NoChange as e:
                return self._json({"unchanged": True, **e.payload})
            except tools.ResolveError as e:
                return self._json({"error": e.payload.get("error") or str(e.payload)}, 400)
            except PolicyError as e:
                return self._json({"error": str(e)}, 403)
            except Exception as e:
                return self._json({"error": str(e)}, 502)
            return self._json({"error": "op không hợp lệ"}, 400)
        if self.path == "/api/important":
            import important
            import tools
            op, iid = data.get("op"), data.get("id")
            try:
                if op == "remove":
                    return self._json({"removed": important.remove([int(iid)])})
                if op == "done":
                    important.set_done(int(iid), bool(data.get("done", True)))
                    return self._json({"ok": True})
                if op == "refresh":
                    return self._json(tools.important_refresh(str(iid)) if iid else tools.important_refresh())
                if op == "rule_toggle":
                    return self._json(tools.important_watch(id=str(iid), enabled=bool(data.get("enabled"))))
                if op == "rule_delete":
                    return self._json(important.delete_rule(str(iid)))
                if op == "rule_restore":       # thêm lại các việc đã "Bỏ" mà quy tắc này đang chặn
                    return self._json(tools.important_watch(id=str(iid), restore_removed=True))
                if op == "remind_set":     # r: id (nhiệm vụ có sẵn) hoặc text (việc mới), date, time, repeat, every, note
                    r = data.get("rule") or {}
                    if r.get("id"):
                        it = {"id": int(r["id"])}
                    else:
                        it = important.add_text(str(r.get("text") or ""), (r.get("note") or "").strip() or None)
                    try:
                        it = important.set_remind(it["id"], (r.get("date") or "").strip() or None, (r.get("time") or "").strip() or None,
                                                  r.get("repeat") or "none", r.get("every"))
                    except ValueError:
                        if not r.get("id"):
                            important.remove([it["id"]])     # không để lại việc mới khi lịch nhắc sai
                        raise
                    return self._json({"item": important.fmt(it), "id": it["id"]})
                if op == "remind_off":
                    return self._json({"item": important.fmt(important.update_remind(int(iid), off=True))})
                if op == "remind_toggle":
                    return self._json({"item": important.fmt(important.update_remind(int(iid), enabled=bool(data.get("enabled"))))})
                if op == "ack":            # "Để sau": tắt cảnh báo lần này, vẫn nhắc ở lần tới
                    return self._json({"item": important.fmt(important.update_remind(int(iid), ack=True))})
                if op == "rule_preview":     # xem trước: hiểu điều kiện thế nào, JQL, số việc khớp (không lưu)
                    r = data.get("rule") or {}
                    return self._json(tools.important_watch_preview(
                        project=(r.get("project") or "").strip() or None, jql=(r.get("jql") or "").strip() or None,
                        only_open=r.get("only_open", True) is not False))
                if op == "rule_add":
                    r = data.get("rule") or {}
                    return self._json(tools.important_watch(
                        project=(r.get("project") or "").strip() or None, jql=(r.get("jql") or "").strip() or None,
                        interval_minutes=int(r.get("interval") or 10), name=(r.get("name") or "").strip() or None,
                        only_open=r.get("only_open", True) is not False))
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            except tools.ResolveError as e:      # kèm ứng viên (project / VS gần giống) và phần điều kiện đã hiểu
                return self._json({"error": e.payload.get("error") or str(e.payload),
                                   **{k: e.payload[k] for k in ("candidates", "understood", "options", "phrase") if e.payload.get(k)}}, 400)
            except Exception as e:
                return self._json({"error": str(e)}, 502)
            return self._json({"error": "op không hợp lệ"}, 400)
        if self.path == "/api/pdf":                  # nút "Tải PDF" trên các tab: giao diện gửi đúng bảng đang hiển thị
            import exports
            try:
                rid = exports.save({**(data.get("report") or {}), "by": __import__("tools")._report_by()})
                return self._json({"url": exports.url(rid), "id": rid})
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                return self._json({"error": str(e)}, 500)
        if self.path == "/api/notes/done":
            import notes
            try:
                notes.update(int(data.get("id")), done=True)
                return self._json({"ok": True})
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/sync":
            msg = directory.sync(force=True)
            return self._json({"message": msg, "directory": directory.status()}, 200 if not directory.last_sync_error else 502)
        if self.path == "/api/reset":
            return self._json({"ok": s.reset()})
        if self.path == "/api/logout":
            sid = self._session_id()
            with SESSIONS_LOCK:
                SESSIONS.pop(sid, None)
            return self._json({"ok": True}, headers={"Set-Cookie": "sid=; Path=/; Max-Age=0"})
        self._json({"error": "Không tìm thấy"}, 404)


def main():
    if config.python_warning():
        print(config.python_warning())
    if not WEB_PASSWORD:
        print("⚠ Chưa đặt WEB_PASSWORD trong .env — ai truy cập được máy này cũng dùng được trợ lý.")
    directory.start_background_sync()
    __import__("notes").start_reminder_loop()
    __import__("important").start_loop()       # quy tắc tự cập nhật nhiệm vụ quan trọng
    __import__("scheduler").start_loop()       # lập lịch nhiệm vụ + đồng bộ lịch sprint hằng ngày
    print(f"Trợ lý Jira + Gitea: http://{'localhost' if WEB_HOST == '0.0.0.0' else WEB_HOST}:{WEB_PORT}")
    ThreadingHTTPServer((WEB_HOST, WEB_PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
