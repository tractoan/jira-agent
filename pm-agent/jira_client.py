"""Client tối giản cho Jira Server 7.10.2 (REST API v2)."""
from __future__ import annotations

import re
from datetime import datetime

import time

import requests

import config

START_NAMES = ("start date", "startdate", "start", "begin date", "planned start", "target start", "baseline start",
               "ngày bắt đầu", "ngay bat dau", "bắt đầu")
END_NAMES = ("end date", "enddate", "end", "finish date", "planned end", "target end", "baseline end",
             "ngày kết thúc", "ngay ket thuc", "kết thúc")


class JiraError(Exception):
    """missing_projects: các mã project Jira báo 'does not exist for the field project' (không có / không có quyền xem)."""
    missing_projects: list = []


_MISSING_PROJECT = re.compile(r"""The value ['"]([^'"]+)['"] does not exist for the field ['"]?project['"]?""", re.I)


class JiraClient:
    def __init__(self):
        self.base = f"{config.JIRA_URL}/rest/api/2"
        self.s = requests.Session()
        self.s.auth = (config.JIRA_USER, config.JIRA_PASSWORD)
        self.s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self.s.verify = config.VERIFY_SSL
        self.s.trust_env = config.USE_SYSTEM_PROXY

    # ---------- Sprint (Jira Software) ----------
    _sprint_field_cache = None

    def sprint_field(self) -> str | None:
        """ID trường Sprint (custom field của Jira Software, kiểu com.pyxis.greenhopper.jira:gh-sprint)."""
        if JiraClient._sprint_field_cache is None:
            fid = config.JIRA_SPRINT_FIELD or ""
            if not fid:
                try:
                    allf = self.fields()
                    f = (next((x for x in allf if x["plugin"] == "com.pyxis.greenhopper.jira:gh-sprint"), None)
                         or next((x for x in allf if x["custom"] and x["name"].strip().lower() == "sprint"), None))
                    fid = f["id"] if f else ""
                except Exception:
                    fid = ""
            JiraClient._sprint_field_cache = fid
        return JiraClient._sprint_field_cache or None

    @staticmethod
    def parse_sprints(value) -> list[dict]:
        """Giá trị trường Sprint -> [{id, name, state, start, end}] (state: active / future / closed)."""
        out = []
        for v in value or []:
            if isinstance(v, dict):
                d = {k: v.get(k) for k in ("id", "name", "state", "startDate", "endDate", "completeDate")}
            else:
                body = re.search(r"\[(.*)\]\s*$", str(v), re.S)
                d = dict(re.findall(r"(\w+)=(.*?)(?=,\w+=|$)", body.group(1), re.S)) if body else {}
            if not d.get("id"):
                continue
            clean = lambda x: None if x in (None, "", "<null>") else x
            out.append({"id": int(d["id"]), "name": d.get("name"), "state": (d.get("state") or "").lower(),
                        "start": clean(d.get("startDate")), "end": clean(d.get("endDate")),
                        "complete": clean(d.get("completeDate"))})
        return out

    @staticmethod
    def current_sprint(sprints: list[dict]) -> dict | None:
        """Sprint 'hiện tại' của issue: đang chạy > sắp tới sớm nhất > đã đóng gần nhất."""
        for st in ("active", "future"):
            xs = [x for x in sprints if x["state"] == st]
            if xs:
                return sorted(xs, key=lambda x: x["id"])[0 if st == "future" else -1]
        return sorted(sprints, key=lambda x: x["id"])[-1] if sprints else None

    # ---------- Jira Software Agile API ----------
    def _agile(self, method: str, path: str, **kw):
        saved = self.base
        self.base = f"{config.JIRA_URL}/rest/agile/1.0"
        try:
            return self._req(method, path, **kw)
        finally:
            self.base = saved

    def boards(self, project: str | None = None) -> list[dict]:
        out, start = [], 0
        while True:
            params = {"startAt": start, "maxResults": 50, **({"projectKeyOrId": project} if project else {})}
            data = self._agile("GET", "/board", params=params)
            out += [{"id": b["id"], "name": b["name"], "type": b.get("type")} for b in data.get("values", [])]
            if data.get("isLast", True) or not data.get("values"):
                return out
            start += len(data["values"])

    def board_sprints(self, board_id: int, state: str = "active,future") -> list[dict]:
        try:
            data = self._agile("GET", f"/board/{board_id}/sprint", params={"state": state, "maxResults": 50})
        except JiraError:          # board Kanban không có sprint
            return []
        return [{"id": x["id"], "name": x["name"], "state": x.get("state", "").lower(), "start": x.get("startDate"),
                 "end": x.get("endDate"), "board": board_id, "goal": x.get("goal")} for x in data.get("values", [])]

    def project_sprints(self, project: str, state: str = "active,future") -> list[dict]:
        seen, out = set(), []
        for b in self.boards(project):
            if b.get("type") not in (None, "scrum"):
                continue
            for sp in self.board_sprints(b["id"], state):
                if sp["id"] not in seen:
                    seen.add(sp["id"])
                    out.append({**sp, "board_name": b["name"]})
        return out

    def move_to_sprint(self, sprint_id: int, keys: list[str]) -> dict:
        for i in range(0, len(keys), 50):
            self._agile("POST", f"/sprint/{sprint_id}/issue", json={"issues": keys[i:i + 50]})
        return {"sprint": sprint_id, "moved": keys}

    def move_to_backlog(self, keys: list[str]) -> dict:
        for i in range(0, len(keys), 50):
            self._agile("POST", "/backlog/issue", json={"issues": keys[i:i + 50]})
        return {"backlog": True, "moved": keys}

    # ---------- trường Program Increment ----------
    _pi_field_cache = None
    _meta_cache: dict = {}
    PI_NAMES = ("program increment", "program increments", "pi")

    def pi_field(self) -> dict | None:
        """{id, name, type, plugin} của trường Program Increment; None nếu Jira không có."""
        if JiraClient._pi_field_cache is not None:
            return JiraClient._pi_field_cache or None
        try:
            allf = [f for f in self.fields() if f["custom"]]
        except Exception:
            return None
        cfg = (config.JIRA_PI_FIELD or "").strip().lower()
        if cfg:
            f = next((x for x in allf if x["id"].lower() == cfg or x["name"].strip().lower() == cfg), None)
        else:
            f = next((x for n in self.PI_NAMES for x in allf if x["name"].strip().lower() == n), None)
        JiraClient._pi_field_cache = f or {}
        return f

    def _field_meta(self, project: str, issuetype: str | None = None, key: str | None = None) -> dict:
        """Mô tả trường trên màn hình tạo (createmeta) hoặc sửa (editmeta), cache 10 phút."""
        ck = (key or project, issuetype or "")
        hit = JiraClient._meta_cache.get(ck)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        if key:
            fields = self._req("GET", f"/issue/{key}/editmeta").get("fields", {})
        else:
            data = self._req("GET", "/issue/createmeta", params={"projectKeys": project, "expand": "projects.issuetypes.fields"})
            types = (data.get("projects") or [{}])[0].get("issuetypes", [])
            it = next((t for t in types if t["name"].lower() == (issuetype or "Task").lower()), types[0] if types else {})
            fields = it.get("fields", {})
        JiraClient._meta_cache[ck] = (time.time(), fields)
        return fields

    @staticmethod
    def _opt_label(v: dict) -> str:
        return str(v.get("value") or v.get("name") or v.get("id"))

    def pi_meta(self, project: str, issuetype: str | None = None, key: str | None = None) -> dict | None:
        """{field, required, on_screen, options[{id,value}]}. options lấy từ màn hình tạo/sửa;
        trường không có trên màn hình thì lấy các giá trị đang dùng trong issue gần đây của project."""
        f = self.pi_field()
        if not f:
            return None
        try:
            fm = self._field_meta(project, issuetype, key).get(f["id"])
        except Exception:
            fm = None
        opts = [{"id": str(v.get("id")), "value": self._opt_label(v)}
                for v in ((fm or {}).get("allowedValues") or []) if not v.get("disabled") and not v.get("archived")]
        if not opts:
            opts = self.pi_used_values(project, f)
        return {"field": f, "required": bool(fm and fm.get("required")), "on_screen": fm is not None,
                "kind": ((fm or {}).get("schema") or {}).get("type") or f.get("type"),
                "items": ((fm or {}).get("schema") or {}).get("items"), "options": opts}

    def pi_used_values(self, project: str, f: dict | None = None) -> list[dict]:
        """Các giá trị Program Increment đã gán cho issue gần đây (khi Jira không cho xem danh sách lựa chọn)."""
        f = f or self.pi_field()
        if not f:
            return []
        num = f["id"].split("_")[-1]
        try:
            data = self._req("POST", "/search", json={"jql": f'project = "{project}" AND cf[{num}] is not EMPTY ORDER BY created DESC',
                                                      "fields": [f["id"]], "maxResults": 200})
        except Exception:
            return []
        seen = {}
        for i in data.get("issues", []):
            v = i["fields"].get(f["id"])
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, dict):
                    seen.setdefault(str(x.get("id") or self._opt_label(x)), self._opt_label(x))
                elif x:
                    seen.setdefault(str(x), str(x))
        return [{"id": k, "value": v} for k, v in seen.items()]

    @staticmethod
    def pi_value(opt: dict, meta: dict):
        """Giá trị gửi lên Jira theo kiểu trường: chọn một / chọn nhiều / version / chữ."""
        kind, items = meta.get("kind"), meta.get("items")
        if kind == "array":
            return [opt["value"]] if items == "string" else [{"id": opt["id"]}]
        if kind == "string":
            return opt["value"]
        if kind:                                   # option, version, option-with-child...
            return {"id": opt["id"]}
        # không rõ kiểu (trường không có trên màn hình): có id số riêng -> chọn theo id, còn lại gửi chữ
        return {"id": opt["id"]} if opt["id"].isdigit() and opt["id"] != opt["value"] else opt["value"]

    def is_pi_error(self, err: Exception) -> bool:
        f = self.pi_field()
        msg = str(err).lower()
        return bool(f) and (f["id"].lower() in msg or f["name"].lower() in msg)

    # ---------- trường ngày bắt đầu / kết thúc ----------
    _date_fields_cache = None

    _values_cache: dict = {}

    def jql_values(self, projects: list[str] | None = None) -> list[dict]:
        """Danh mục giá trị THẬT dùng được trong JQL của project (cache 10 phút), để đổi điều kiện gõ tự nhiên
        thành JQL: loại issue, trạng thái, component, phiên bản, độ ưu tiên, giá trị của trường tuỳ chỉnh dạng chọn.
        Mỗi mục: {kind (nhãn loại), value, jql}. Bước nào lỗi (thiếu quyền...) thì bỏ qua bước đó."""
        ck = tuple(sorted(projects or []))
        hit = JiraClient._values_cache.get(ck)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        q = lambda v: '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'
        out, seen = [], set()

        def add(kind, value, field):
            value = str(value or "").strip()
            k = (kind, value.lower())
            if value and k not in seen:
                seen.add(k)
                out.append({"kind": kind, "value": value, "jql": f"{field} = {q(value)}"})

        def safe(fn):
            try:
                fn()
            except Exception:
                pass
        for pk in (projects or []):
            safe(lambda: [add("loại", t.get("name"), "issuetype") for t in self._req("GET", f"/project/{pk}").get("issueTypes", [])])
            safe(lambda: [add("trạng thái", st.get("name"), "status")
                          for it in self._req("GET", f"/project/{pk}/statuses") for st in it.get("statuses", [])])
            safe(lambda: [add("component", c.get("name"), "component") for c in self._req("GET", f"/project/{pk}/components")])
            safe(lambda: [add("phiên bản", v.get("name"), "fixVersion") for v in self._req("GET", f"/project/{pk}/versions")
                          if not v.get("archived")])

            def custom():      # trường tuỳ chỉnh dạng chọn (select / multi-select / radio / checkbox) trên màn hình tạo
                data = self._req("GET", "/issue/createmeta", params={"projectKeys": pk, "expand": "projects.issuetypes.fields"})
                for it in (data.get("projects") or [{}])[0].get("issuetypes", []):
                    for fid, f in (it.get("fields") or {}).items():
                        if not fid.startswith("customfield_") or not f.get("allowedValues"):
                            continue
                        for v in f["allowedValues"]:
                            if isinstance(v, dict) and not v.get("disabled") and (v.get("value") or v.get("name")):
                                add(f.get("name") or fid, v.get("value") or v.get("name"), f"cf[{fid.split('_', 1)[1]}]")
            safe(custom)
        if not projects:
            safe(lambda: [add("loại", t.get("name"), "issuetype") for t in self._req("GET", "/issuetype")])
            safe(lambda: [add("trạng thái", t.get("name"), "status") for t in self._req("GET", "/status")])
        safe(lambda: [add("ưu tiên", t.get("name"), "priority") for t in self._req("GET", "/priority")])
        JiraClient._values_cache[ck] = (time.time(), out)
        return out

    def fields(self) -> list[dict]:
        return [{"id": f["id"], "name": f["name"], "custom": f.get("custom", False),
                 "type": (f.get("schema") or {}).get("type"), "plugin": (f.get("schema") or {}).get("custom", "")}
                for f in self._req("GET", "/field")]

    def date_fields(self) -> dict:
        """{'start': {id,name,type}|None, 'end': {id,name,type}|None}. Cấu hình .env > tự dò theo tên trường."""
        if JiraClient._date_fields_cache is not None:
            return JiraClient._date_fields_cache
        allf = []
        try:
            allf = [f for f in self.fields() if f["type"] in ("date", "datetime")]
        except Exception:
            pass

        def pick(cfg, names):
            if cfg:
                if cfg == "duedate":
                    return {"id": "duedate", "name": "Due Date", "type": "date"}
                f = next((x for x in allf if x["id"] == cfg or x["name"].lower() == cfg.lower()), None)
                return f or {"id": cfg, "name": cfg, "type": "date"}
            if not config.JIRA_DATE_FIELDS_AUTO:
                return None
            for n in names:   # khớp tên chính xác trước, theo thứ tự ưu tiên
                f = next((x for x in allf if x["custom"] and x["name"].strip().lower() == n), None)
                if f:
                    return f
            return None
        JiraClient._date_fields_cache = {"start": pick(config.JIRA_START_DATE_FIELD, START_NAMES),
                                         "end": pick(config.JIRA_END_DATE_FIELD, END_NAMES)}
        return JiraClient._date_fields_cache

    @staticmethod
    def date_value(day: str, ftype: str | None) -> str:
        """Trường 'date' nhận YYYY-MM-DD; trường 'datetime' cần thêm giờ + múi giờ."""
        if ftype == "datetime":
            off = datetime.now().astimezone().strftime("%z")
            return f"{day}T00:00:00.000{off}"
        return day

    def apply_dates(self, fields: dict, start_date: str | None, end_date: str | None) -> None:
        """Ghi ngày bắt đầu/kết thúc: Due Date luôn = ngày kết thúc; thêm vào custom field nếu Jira có."""
        df = self.date_fields()
        if end_date:
            fields["duedate"] = end_date
            if df["end"] and df["end"]["id"] != "duedate":
                fields[df["end"]["id"]] = self.date_value(end_date, df["end"]["type"])
        if start_date and df["start"]:
            fields[df["start"]["id"]] = self.date_value(start_date, df["start"]["type"])

    def _req(self, method: str, path: str, **kw):
        try:
            r = self.s.request(method, f"{self.base}{path}", timeout=(config.CONNECT_TIMEOUT, 60), **kw)
        except requests.exceptions.ConnectTimeout:
            raise JiraError(f"Không kết nối được tới Jira ({config.JIRA_URL}): hết thời gian chờ. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        except requests.exceptions.ConnectionError as e:
            raise JiraError(f"Không kết nối được tới Jira ({config.JIRA_URL}): {type(e).__name__}. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        if r.status_code >= 400:
            try:
                body = r.json()
                msg = "; ".join(body.get("errorMessages", [])) or str(body.get("errors", body))
            except ValueError:
                msg = r.text[:500]
            missing = _MISSING_PROJECT.findall(msg)
            if missing:
                msg += (f" — Jira không có project {', '.join(missing)}, hoặc tài khoản Jira '{config.JIRA_USER}' không có quyền "
                        "xem project này. Kiểm tra lại mã project (danh bạ, value stream, quy tắc tự cập nhật).")
            err = JiraError(f"Jira {method} {path} -> {r.status_code}: {msg}")
            err.missing_projects = missing
            raise err
        return r.json() if r.content else {}

    _visible_cache = None

    def visible_projects(self) -> list[dict]:
        """Các project tài khoản này XEM ĐƯỢC (GET /project), cache 10 phút. Rỗng = không lấy được (không kết luận)."""
        hit = JiraClient._visible_cache
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        out = [{"key": p["key"], "name": p.get("name") or ""} for p in self._req("GET", "/project")]
        JiraClient._visible_cache = (time.time(), out)
        return out

    def project_by_key(self, key: str) -> dict | None:
        """Tra một mã project (Jira trả cả project đã đổi mã nếu dùng mã cũ). Không có / không có quyền: None."""
        try:
            p = self._req("GET", f"/project/{key}")
            return {"key": p["key"], "name": p.get("name") or ""} if p.get("key") else None
        except JiraError:
            return None

    # ---------- Đọc ----------
    def search(self, jql: str, max_results: int = 50, with_comment: bool = False) -> list[dict]:
        """Tìm theo JQL, tự lấy nhiều trang (Jira trả tối đa ~100 issue mỗi trang).
        with_comment=True: lấy thêm comment mới nhất của từng issue (last_comment) — nặng hơn, chỉ dùng khi cần."""
        out, start = [], 0
        sf = self.sprint_field()
        while len(out) < max_results:
            data = self._req("POST", "/search", json={
                "jql": jql, "startAt": start, "maxResults": min(100, max_results - len(out)),
                "fields": ["summary", "status", "assignee", "priority", "duedate", "updated", "issuetype", "project",
                           "components", "labels"] + ([sf] if sf else []) + (["comment"] if with_comment else []),
            })
            batch = data.get("issues", [])
            out += [{**self._slim(i, sf), **({"last_comment": self.last_comment(i)} if with_comment else {})} for i in batch]
            self.last_total = data.get("total", len(out))
            start += len(batch)
            if not batch or start >= self.last_total:
                break
        return out

    def get_issue(self, key: str) -> dict:
        sf = self.sprint_field()
        i = self._req("GET", f"/issue/{key}", params={"fields": "summary,status,assignee,priority,duedate,updated,description,"
                                                                "comment,issuetype,reporter,components,labels" + (f",{sf}" if sf else "")})
        out = self._slim(i, sf)
        f = i["fields"]
        out["description"] = (f.get("description") or "")[:2000]
        out["reporter"] = (f.get("reporter") or {}).get("name")
        out["comments"] = [
            {"author": c["author"]["name"], "author_name": c["author"].get("displayName"), "created": c["created"],
             "body": c["body"][:500]}
            for c in (f.get("comment") or {}).get("comments", [])[-5:]
        ]
        out["last_comment"] = self.last_comment(i)
        return out

    @staticmethod
    def last_comment(i: dict) -> dict | None:
        """Comment mới nhất của issue (theo thời điểm tạo): người viết, thời điểm (YYYY-MM-DDTHH:MM), nội dung rút gọn."""
        cs = ((i.get("fields") or {}).get("comment") or {}).get("comments") or []
        if not cs:
            return None
        c = max(cs, key=lambda x: x.get("created") or "")
        a = c.get("author") or {}
        body = " ".join((c.get("body") or "").split())
        return {"author": a.get("name"), "author_name": a.get("displayName") or a.get("name"),
                "created": (c.get("created") or "")[:16], "body": body[:600] + ("…" if len(body) > 600 else "")}

    def find_users(self, query: str) -> list[dict]:
        # Jira 7.x dùng tham số `username` (khớp theo username, tên hiển thị, email)
        users = self._req("GET", "/user/search", params={"username": query, "maxResults": 10})
        return [{"name": u["name"], "displayName": u.get("displayName"), "email": u.get("emailAddress")} for u in users]

    def assignable_users(self, project: str, max_results: int = 1000) -> list[dict]:
        users = self._req("GET", "/user/assignable/search", params={"project": project, "maxResults": max_results})
        return [{"name": u["name"], "displayName": u.get("displayName"), "email": u.get("emailAddress"),
                 "active": u.get("active", True)} for u in users]

    def project_components(self, project: str) -> list[dict]:
        return [{"name": c["name"], "description": c.get("description", ""), "lead": (c.get("lead") or {}).get("name", "")}
                for c in self._req("GET", f"/project/{project}/components")]

    def group_members(self, group: str) -> list[str]:
        out, start = [], 0
        while True:
            data = self._req("GET", "/group/member", params={"groupname": group, "startAt": start, "maxResults": 50})
            out += [u["name"] for u in data.get("values", [])]
            if data.get("isLast", True):
                return out
            start += 50

    def list_projects(self) -> list[dict]:
        return [{"key": p["key"], "name": p["name"], "lead": (p.get("lead") or {}).get("name", "")}
                for p in self._req("GET", "/project", params={"expand": "lead"})]

    def get_transitions(self, key: str) -> list[dict]:
        data = self._req("GET", f"/issue/{key}/transitions")
        return [{"id": t["id"], "name": t["name"], "to": t["to"]["name"],
                 "category": ((t["to"].get("statusCategory") or {}).get("key"))} for t in data.get("transitions", [])]

    # ---------- Ghi ----------
    def create_issue(self, project: str, summary: str, description: str = "", issuetype: str = "Task",
                     assignee: str | None = None, priority: str | None = None, duedate: str | None = None,
                     labels: list[str] | None = None, components: list[str] | None = None,
                     start_date: str | None = None, extra_fields: dict | None = None) -> dict:
        fields = {
            "project": {"key": project},
            "summary": summary,
            "description": description,
            "issuetype": {"name": issuetype},
        }
        if assignee:
            fields["assignee"] = {"name": assignee}   # Jira Server dùng `name`, không phải accountId
        if priority:
            fields["priority"] = {"name": priority}
        self.apply_dates(fields, start_date, duedate)   # Due Date + trường Start/End date (nếu có)
        if labels:
            fields["labels"] = labels
        if components:
            fields["components"] = [{"name": c} for c in components]
        fields.update(extra_fields or {})
        res, warn = self._write_with_date_fallback("POST", "/issue", fields)
        return {"key": res["key"], "url": f"{config.JIRA_URL}/browse/{res['key']}", **({"warning": warn} if warn else {})}

    def _write_with_date_fallback(self, method: str, path: str, fields: dict):
        """Trường ngày chưa có trên màn hình Create/Edit -> Jira từ chối cả issue. Bỏ trường đó, ghi lại, báo rõ."""
        try:
            return self._req(method, path, json={"fields": fields}), None
        except JiraError as e:
            df = self.date_fields()
            custom = [f["id"] for f in (df["start"], df["end"]) if f and f["id"] != "duedate" and f["id"] in fields]
            if not custom or not any(c in str(e) for c in custom):
                raise
            names = ", ".join(f["name"] for f in (df["start"], df["end"]) if f and f["id"] in custom)
            res = self._req(method, path, json={"fields": {k: v for k, v in fields.items() if k not in custom}})
            return res, (f"Không ghi được trường {names} (Jira báo: chưa có trên màn hình tạo/sửa issue, hoặc không có "
                         f"quyền). Đã ghi Due Date. Nhờ admin thêm trường này vào Screen của project.")

    def assign(self, key: str, assignee: str) -> dict:
        self._req("PUT", f"/issue/{key}/assignee", json={"name": assignee})
        return {"key": key, "assignee": assignee}

    def update_fields(self, key: str, fields: dict) -> dict:
        fields = dict(fields)
        start, end = fields.pop("start_date", None), fields.pop("duedate", None)
        fields.update(fields.pop("extra_fields", None) or {})
        self.apply_dates(fields, start, end)
        _, warn = self._write_with_date_fallback("PUT", f"/issue/{key}", fields)
        return {"key": key, "updated": list(fields), **({"warning": warn} if warn else {})}

    def transition(self, key: str, to_status: str) -> dict:
        trans = self.get_transitions(key)
        match = next((t for t in trans if to_status.lower() in (t["name"].lower(), t["to"].lower())), None)
        if not match:
            raise JiraError(f"Không chuyển được {key} sang '{to_status}'. Các bước hợp lệ: {[t['to'] for t in trans]}")
        self._req("POST", f"/issue/{key}/transitions", json={"transition": {"id": match["id"]}})
        return {"key": key, "status": match["to"], "status_category": match.get("category")}

    def add_comment(self, key: str, body: str) -> dict:
        res = self._req("POST", f"/issue/{key}/comment", json={"body": body})
        return {"key": key, "comment_id": res.get("id")}

    # ---------- Tiện ích ----------
    @staticmethod
    def _slim(i: dict, sprint_field: str | None = None) -> dict:
        f = i["fields"]
        sprints = JiraClient.parse_sprints(f.get(sprint_field)) if sprint_field else []
        cur = JiraClient.current_sprint(sprints)
        return {
            "key": i["key"],
            "summary": f.get("summary"),
            "type": (f.get("issuetype") or {}).get("name"),
            "status": (f.get("status") or {}).get("name"),
            "status_category": ((f.get("status") or {}).get("statusCategory") or {}).get("key"),  # new / indeterminate / done
            "assignee": (f.get("assignee") or {}).get("name"),
            "priority": (f.get("priority") or {}).get("name"),
            "duedate": f.get("duedate"),
            "updated": f.get("updated"),
            "components": [c.get("name") for c in (f.get("components") or [])],
            "labels": f.get("labels") or [],
            **({"sprint": cur, "sprint_count": len(sprints)} if cur else {}),
        }
