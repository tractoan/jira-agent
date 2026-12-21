"""Client tối giản cho Gitea (REST API v1)."""
from __future__ import annotations

import re

import requests

import config


class GiteaError(Exception):
    pass


class GiteaClient:
    def __init__(self):
        self.base = f"{config.GITEA_URL}/api/v1"
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"token {config.GITEA_TOKEN}", "Accept": "application/json"})
        self.s.verify = config.VERIFY_SSL
        self.s.trust_env = config.USE_SYSTEM_PROXY
        self._repos_cache: list[str] | None = None

    def _get(self, path: str, params: dict | None = None):
        try:
            r = self.s.get(f"{self.base}{path}", params=params, timeout=(config.CONNECT_TIMEOUT, 60))
        except requests.exceptions.ConnectTimeout:
            raise GiteaError(f"Không kết nối được tới Gitea ({config.GITEA_URL}): hết thời gian chờ. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        except requests.exceptions.ConnectionError as e:
            raise GiteaError(f"Không kết nối được tới Gitea ({config.GITEA_URL}): {type(e).__name__}. "
                             "Kiểm tra URL/cổng, VPN, firewall, proxy (chạy: py check_connections.py)") from None
        if r.status_code >= 400:
            raise GiteaError(f"Gitea GET {path} -> {r.status_code}: {r.text[:300]}")
        return r.json()

    def _paged(self, path: str, params: dict | None = None, limit: int = 200) -> list:
        out, page = [], 1
        params = dict(params or {})
        while len(out) < limit:
            params.update({"page": page, "limit": min(50, limit - len(out))})
            batch = self._get(path, params)
            if isinstance(batch, dict):          # /repos/search trả {"data": [...]}
                batch = batch.get("data", [])
            if not batch:
                break
            out.extend(batch)
            if len(batch) < params["limit"]:
                break
            page += 1
        return out[:limit]

    # ---------- Repo ----------
    def repos(self) -> list[str]:
        """Repo cần giám sát: GITEA_REPOS trong .env > danh bạ (repo có monitor=true) > hỏi Gitea."""
        if config.GITEA_REPOS:
            return config.GITEA_REPOS
        from directory import directory
        if directory.data.get("repos"):
            return directory.repos_for()
        if self._repos_cache is None:
            data = self._paged("/repos/search", limit=500)
            self._repos_cache = [r["full_name"] for r in data]
        return self._repos_cache

    # ---------- Commit / branch / PR ----------
    def commits(self, repo: str, branch: str | None = None, limit: int = 50) -> list[dict]:
        params = {"sha": branch} if branch else {}
        # stat/verification/files=false giúp Gitea trả nhanh hơn (bản cũ bỏ qua tham số lạ)
        params.update({"stat": "false", "verification": "false", "files": "false"})
        data = self._paged(f"/repos/{repo}/commits", params, limit=limit)
        return [self._slim_commit(repo, c) for c in data]

    def branches(self, repo: str) -> list[dict]:
        data = self._paged(f"/repos/{repo}/branches", limit=300)
        return [{"repo": repo, "name": b["name"], "last_commit": b["commit"]["timestamp"] if b.get("commit") else None,
                 "last_author": ((b.get("commit") or {}).get("author") or {}).get("username")} for b in data]

    def pulls(self, repo: str, state: str = "all", limit: int = 100) -> list[dict]:
        data = self._paged(f"/repos/{repo}/pulls", {"state": state, "sort": "recentupdate"}, limit=limit)
        return [{
            "repo": repo, "number": p["number"], "title": p["title"], "state": p["state"],
            "merged": p.get("merged", False), "author": (p.get("user") or {}).get("login"),
            "head": (p.get("head") or {}).get("ref"), "base": (p.get("base") or {}).get("ref"),
            "updated": p.get("updated_at"), "url": p.get("html_url"),
        } for p in data]

    # ---------- Tìm hoạt động theo mã issue Jira ----------
    def activity_for_keys(self, keys: list[str], repos: list[str] | None = None) -> dict[str, dict]:
        """Quét commit (mọi branch qua branch head + nhánh mặc định), branch và PR có nhắc tới mã issue."""
        repos = repos or self.repos()
        pats = {k: re.compile(rf"(?<![A-Za-z0-9]){re.escape(k)}(?![0-9])", re.I) for k in keys}
        result = {k: {"commits": [], "branches": [], "pulls": []} for k in keys}

        for repo in repos:
            try:
                brs = self.branches(repo)
                prs = self.pulls(repo)
                commits = self.commits(repo, limit=config.COMMIT_SCAN_LIMIT)
                # Commit trên các nhánh tính năng có tên chứa mã issue
                for b in brs:
                    if any(p.search(b["name"]) for p in pats.values()):
                        commits += self.commits(repo, branch=b["name"], limit=30)
            except GiteaError as e:
                for k in keys:
                    result[k].setdefault("errors", []).append(str(e))
                continue

            seen = set()
            for k, p in pats.items():
                for b in brs:
                    if p.search(b["name"]):
                        result[k]["branches"].append(b)
                for pr in prs:
                    if p.search(pr["title"]) or p.search(pr["head"] or ""):
                        result[k]["pulls"].append(pr)
                for c in commits:
                    if p.search(c["message"]) and (k, c["sha"]) not in seen:
                        seen.add((k, c["sha"]))
                        result[k]["commits"].append(c)

        for v in result.values():
            v["commits"].sort(key=lambda c: c["date"] or "", reverse=True)
        return result

    @staticmethod
    def _slim_commit(repo: str, c: dict) -> dict:
        inner = c.get("commit") or {}
        return {
            "repo": repo,
            "sha": c["sha"][:10],
            "message": (inner.get("message") or "").strip()[:300],
            "author": (c.get("author") or {}).get("login") or (inner.get("author") or {}).get("name"),
            "date": (inner.get("author") or {}).get("date") or c.get("created"),
            "url": c.get("html_url"),
        }
