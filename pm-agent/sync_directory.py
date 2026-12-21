"""Đồng bộ danh bạ từ Jira + danh sách repo từ Gitea vào directory.cache.json (không đụng tới directory.json bạn tự sửa).

Thường KHÔNG cần chạy tay: web.py tự đồng bộ khi khởi động và mỗi DIRECTORY_SYNC_HOURS giờ,
và tự đồng bộ ngay khi gặp tên không có trong danh bạ (người mới).

    py sync_directory.py                                       # đồng bộ ngay theo cấu hình .env
    py sync_directory.py --group "jira-backend=Backend"        # thêm nhóm từ group Jira (ghi đè cấu hình)
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime

from jira_client import JiraClient, JiraError


def fetch_from_jira(projects: list[str] | None = None, groups: list[str] | None = None) -> dict:
    """projects: danh sách key (rỗng = tất cả). groups: ["group_jira=Tên nhóm", ...]"""
    jira = JiraClient()
    wanted = {k.strip().upper() for k in (projects or []) if k.strip()}
    plist = [p for p in jira.list_projects() if not wanted or p["key"] in wanted]

    members: dict[str, dict] = {}
    proj_members: dict[str, set] = {}
    warnings = []
    for p in plist:
        try:
            users = jira.assignable_users(p["key"])
        except JiraError as e:
            warnings.append(f"{p['key']}: {e}")
            continue
        proj_members[p["key"]] = {u["name"] for u in users}
        for u in users:
            m = members.setdefault(u["name"], {"username": u["name"], "projects": []})
            m.update(display_name=u.get("displayName") or "", email=u.get("email") or "", active=u.get("active", True))
            m["projects"].append(p["key"])

    products = []
    for p in plist:   # Component của project = sản phẩm
        try:
            for c in jira.project_components(p["key"]):
                products.append({"id": f"{p['key']}/{c['name']}", "name": c["name"], "project": p["key"],
                                 "component": c["name"], "description": c["description"][:200], "owner": c["lead"]})
        except JiraError as e:
            warnings.append(f"component {p['key']}: {e}")

    teams = []
    for spec in groups or []:
        grp, _, name = spec.partition("=")
        grp, name = grp.strip(), (name or grp).strip()
        try:
            us = jira.group_members(grp)
        except JiraError as e:
            warnings.append(f"group {grp}: {e}")
            continue
        teams.append({"name": name, "source": f"jira-group:{grp}", "members": sorted(set(us)),
                      "projects": sorted(k for k, ps in proj_members.items() if us and len(ps & set(us)) >= len(us) / 2)})

    if not plist and warnings:
        raise JiraError("; ".join(warnings))
    return {
        "synced_at": datetime.now().isoformat(timespec="minutes"),
        "projects": [{"key": p["key"], "name": p["name"], "lead": p.get("lead", "")} for p in plist],
        "members": sorted(members.values(), key=lambda m: m["username"]),
        "teams": teams,
        "products": products,
        "warnings": warnings,
    }


def fetch_gitea_repos(project_keys: list[str]) -> list[dict]:
    """Mọi repo token Gitea truy cập được. Tự đoán project Jira nếu tên/mô tả repo chứa mã project."""
    from gitea_client import GiteaClient
    g = GiteaClient()
    data = g._paged("/repos/search", limit=2000)
    out = []
    for r in data:
        text = f"{r.get('full_name', '')} {r.get('description', '')}"
        guess = sorted(k for k in project_keys
                       if re.search(rf"(?<![A-Za-z0-9]){re.escape(k)}(?![A-Za-z0-9])", text, re.I))
        out.append({
            "full_name": r["full_name"],
            "name": r.get("name", ""),
            "owner": (r.get("owner") or {}).get("login", ""),
            "description": (r.get("description") or "")[:200],
            "default_branch": r.get("default_branch", ""),
            "archived": r.get("archived", False),
            "updated": r.get("updated_at", ""),
            "url": r.get("html_url", ""),
            "projects": guess,
        })
    return sorted(out, key=lambda r: r["full_name"].lower())


def fetch_mattermost(members: list[dict]) -> tuple[list[dict], dict]:
    """Kênh bot tham gia + ánh xạ thành viên Jira -> username Mattermost (theo email, rồi theo username)."""
    from mattermost_client import MattermostClient
    mm = MattermostClient()
    users = [u for u in mm.list_users() if not u["is_bot"]]
    by_email = {u["email"]: u["username"] for u in users if u["email"]}
    by_name = {u["username"].lower(): u["username"] for u in users}
    mapping = {}
    for m in members:
        mu = by_email.get((m.get("email") or "").lower()) or by_name.get(m["username"].lower())
        if mu:
            mapping[m["username"]] = mu
    return mm.my_channels(), mapping


def fetch_all(projects: list[str] | None = None, groups: list[str] | None = None) -> dict:
    import config
    cache = fetch_from_jira(projects, groups)
    try:
        cache["repos"] = fetch_gitea_repos([p["key"] for p in cache["projects"]])
    except Exception as e:
        cache["repos"] = []
        cache["warnings"].append(f"Gitea: {e}")
    cache["channels"] = []
    if config.MM_CONFIGURED:
        try:
            cache["channels"], mapping = fetch_mattermost(cache["members"])
            for m in cache["members"]:
                if m["username"] in mapping:
                    m["mattermost"] = mapping[m["username"]]
        except Exception as e:
            cache["warnings"].append(f"Mattermost: {e}")
    return cache


def main():
    import config
    from directory import directory
    ap = argparse.ArgumentParser()
    ap.add_argument("--projects", default=None, help="Ghi đè DIRECTORY_SYNC_PROJECTS, vd ABC,XYZ")
    ap.add_argument("--group", action="append", default=None, help="Ghi đè DIRECTORY_SYNC_GROUPS: group_Jira=Tên nhóm")
    a = ap.parse_args()
    if a.projects is not None:
        config.DIRECTORY_SYNC_PROJECTS = [x for x in a.projects.split(",") if x.strip()]
    if a.group is not None:
        config.DIRECTORY_SYNC_GROUPS = a.group
    print(directory.sync(force=True))
    if not directory.path.exists():
        print("Gợi ý: tạo directory.json (xem directory.example.json) để thêm biệt danh, tài khoản Gitea, nhóm.")


if __name__ == "__main__":
    main()
