"""Client tối giản cho Jira Server 7.10.2 (REST API v2)."""
from __future__ import annotations

import requests

import config


class JiraError(Exception):
    pass


class JiraClient:
    def __init__(self):
        self.base = f"{config.JIRA_URL}/rest/api/2"
        self.s = requests.Session()
        self.s.auth = (config.JIRA_USER, config.JIRA_PASSWORD)
        self.s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self.s.verify = config.VERIFY_SSL

    def _req(self, method: str, path: str, **kw):
        r = self.s.request(method, f"{self.base}{path}", timeout=60, **kw)
        if r.status_code >= 400:
            try:
                body = r.json()
                msg = "; ".join(body.get("errorMessages", [])) or str(body.get("errors", body))
            except ValueError:
                msg = r.text[:500]
            raise JiraError(f"Jira {method} {path} -> {r.status_code}: {msg}")
        return r.json() if r.content else {}

    # ---------- Đọc ----------
    def search(self, jql: str, max_results: int = 50) -> list[dict]:
        data = self._req("POST", "/search", json={
            "jql": jql,
            "maxResults": max_results,
            "fields": ["summary", "status", "assignee", "priority", "duedate", "updated", "issuetype", "project"],
        })
        return [self._slim(i) for i in data.get("issues", [])]

    def get_issue(self, key: str) -> dict:
        i = self._req("GET", f"/issue/{key}", params={"fields": "summary,status,assignee,priority,duedate,updated,description,comment,issuetype,reporter"})
        out = self._slim(i)
        f = i["fields"]
        out["description"] = (f.get("description") or "")[:2000]
        out["reporter"] = (f.get("reporter") or {}).get("name")
        out["comments"] = [
            {"author": c["author"]["name"], "created": c["created"], "body": c["body"][:500]}
            for c in (f.get("comment") or {}).get("comments", [])[-5:]
        ]
        return out

    def find_users(self, query: str) -> list[dict]:
        # Jira 7.x dùng tham số `username` (khớp theo username, tên hiển thị, email)
        users = self._req("GET", "/user/search", params={"username": query, "maxResults": 10})
        return [{"name": u["name"], "displayName": u.get("displayName"), "email": u.get("emailAddress")} for u in users]

    def list_projects(self) -> list[dict]:
        return [{"key": p["key"], "name": p["name"]} for p in self._req("GET", "/project")]

    def get_transitions(self, key: str) -> list[dict]:
        data = self._req("GET", f"/issue/{key}/transitions")
        return [{"id": t["id"], "name": t["name"], "to": t["to"]["name"]} for t in data.get("transitions", [])]

    # ---------- Ghi ----------
    def create_issue(self, project: str, summary: str, description: str = "", issuetype: str = "Task",
                     assignee: str | None = None, priority: str | None = None, duedate: str | None = None,
                     labels: list[str] | None = None) -> dict:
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
        if duedate:
            fields["duedate"] = duedate              # YYYY-MM-DD
        if labels:
            fields["labels"] = labels
        res = self._req("POST", "/issue", json={"fields": fields})
        return {"key": res["key"], "url": f"{config.JIRA_URL}/browse/{res['key']}"}

    def assign(self, key: str, assignee: str) -> dict:
        self._req("PUT", f"/issue/{key}/assignee", json={"name": assignee})
        return {"key": key, "assignee": assignee}

    def update_fields(self, key: str, fields: dict) -> dict:
        self._req("PUT", f"/issue/{key}", json={"fields": fields})
        return {"key": key, "updated": list(fields)}

    def transition(self, key: str, to_status: str) -> dict:
        trans = self.get_transitions(key)
        match = next((t for t in trans if to_status.lower() in (t["name"].lower(), t["to"].lower())), None)
        if not match:
            raise JiraError(f"Không chuyển được {key} sang '{to_status}'. Các bước hợp lệ: {[t['to'] for t in trans]}")
        self._req("POST", f"/issue/{key}/transitions", json={"transition": {"id": match["id"]}})
        return {"key": key, "status": match["to"]}

    def add_comment(self, key: str, body: str) -> dict:
        res = self._req("POST", f"/issue/{key}/comment", json={"body": body})
        return {"key": key, "comment_id": res.get("id")}

    # ---------- Tiện ích ----------
    @staticmethod
    def _slim(i: dict) -> dict:
        f = i["fields"]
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
        }
