"""Client Gitea tối giản cho ci-checker: chỉ gắn trạng thái kiểm tra lên commit."""
from __future__ import annotations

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

    def set_commit_status(self, repo: str, sha: str, state: str, description: str,
                          target_url: str = "", context: str = "jira-check") -> None:
        """state: pending | success | warning | failure | error. Hiện trong Gitea và trang PR."""
        if not config.GITEA_TOKEN:
            raise GiteaError("Chưa có GITEA_TOKEN, bỏ qua gắn trạng thái commit")
        r = self.s.post(f"{self.base}/repos/{repo}/statuses/{sha}", timeout=30, json={
            "state": state, "description": description[:140], "target_url": target_url, "context": context})
        if r.status_code >= 400:
            raise GiteaError(f"Gitea set status -> {r.status_code}: {r.text[:300]}")
