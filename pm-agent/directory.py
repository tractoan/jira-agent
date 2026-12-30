"""Danh bạ project / nhóm / thành viên + khớp tên thông minh (bỏ dấu, biệt danh, gõ sai nhẹ).

Hai nguồn, ghép lại khi đọc:
  directory.cache.json  - TỰ ĐỘNG lấy từ Jira (đừng sửa tay, sẽ bị ghi đè)
  directory.json        - BẠN tự sửa: biệt danh, tài khoản Gitea, nhóm. Chỉ cần ghi phần muốn bổ sung, vd:
{
  "projects": [{"key": "ABC", "name": "Hệ thống bán hàng", "aliases": ["bán hàng", "web shop"]}],
  "teams":    [{"name": "Backend", "aliases": ["BE", "nhóm server"], "members": ["nam", "lan"], "projects": ["ABC"]}],
  "members":  [{"username": "nam", "display_name": "Nguyễn Văn Nam", "email": "nam@corp.vn",
                "gitea": "anv", "aliases": ["Nam BE"], "active": true}]
}
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

PATH = Path(__file__).with_name("directory.json")
CACHE_PATH = Path(__file__).with_name("directory.cache.json")

# Từ xưng hô / từ đệm thường gặp trong prompt, bỏ đi trước khi so khớp
_FILLER_PROJECT = {"du", "an", "duan", "project", "nhom", "team", "doi", "cho", "cua", "phong", "ben"}
_FILLER = {"anh", "chi", "em", "ban", "a", "c", "e", "co", "chu", "thay", "ong", "ba", "mr", "ms", "mrs", "sep",
           "cho", "giao", "cua", "nhom", "team", "doi", "project", "phong", "ben", "voi"}


def norm(s: str) -> str:
    """'Chị Nguyễn Thị Lan' -> 'chi nguyen thi lan'"""
    s = unicodedata.normalize("NFD", (s or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _tokens(s: str, filler: set = _FILLER) -> list[str]:
    return [w for w in norm(s).split() if w not in filler]


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    except (ValueError, OSError) as e:
        print(f"[!] Không đọc được {path.name}: {e}")
        return {}


def _overlay(auto: list[dict], manual: list[dict], key: str) -> list[dict]:
    """Ghép theo khoá: dữ liệu tự động làm nền, trường bạn tự ghi (khác rỗng) được ưu tiên."""
    out = {x[key]: dict(x) for x in auto if x.get(key)}
    for m in manual:
        if not m.get(key):
            continue
        cur = out.setdefault(m[key], {})
        cur.update({k: v for k, v in m.items() if v not in (None, "", [])})
    return list(out.values())


# Từ quá chung, không dùng để tự gắn repo với sản phẩm
_GENERIC = {"app", "web", "api", "service", "services", "core", "server", "client", "backend", "frontend", "mobile",
            "module", "system", "portal", "lib", "common", "main", "the", "and", "he", "thong", "ung", "dung", "san", "pham"}


def product_id(p: dict) -> str:
    return p.get("id") or f"{(p.get('project') or '').upper()}/{p.get('component') or p.get('name') or ''}"


def product_label(p: dict) -> str:
    """Nhãn Jira cho sản phẩm không có component (label không chứa dấu cách).
    Ưu tiên nhãn đã lưu khi tạo (không đổi khi đổi tên), rồi tới ký hiệu, cuối cùng là tên không dấu."""
    if p.get("label"):
        return p["label"]
    if p.get("code"):
        return "sp-" + norm(p["code"]).replace(" ", "-")
    return "sp-" + norm(p.get("name", "")).replace(" ", "-")


class Directory:
    def __init__(self, path: Path = PATH, cache_path: Path = CACHE_PATH):
        self.path = path
        self.cache_path = cache_path
        self.data = {"projects": [], "teams": [], "members": [], "repos": [], "products": [], "channels": [],
                     "value_streams": []}
        self._lock = threading.Lock()
        self._last_sync_try = 0.0
        self.last_sync_error = ""
        self.reload()

    def reload(self):
        auto, manual = _read(self.cache_path), _read(self.path)
        for src in (auto, manual):
            for p in src.get("products", []):
                p["id"] = product_id(p)
        jira_products = {p["id"] for p in auto.get("products", [])}
        keys = {"members": "username", "projects": "key", "teams": "name", "repos": "full_name", "products": "id",
                "channels": "ref", "value_streams": "name"}
        data = {k: _overlay(auto.get(k, []), manual.get(k, []), kf) for k, kf in keys.items()}
        try:  # user_map.json cũ -> trường gitea
            import config
            for m in data["members"]:
                if not m.get("gitea") and m["username"] in config.USER_MAP:
                    m["gitea"] = config.USER_MAP[m["username"]]
        except Exception:
            pass
        for k in keys:
            for x in data[k]:
                x.setdefault("aliases", [])
        for p in data["products"]:
            p["source"] = "jira" if p["id"] in jira_products else "local"
        for r in data["repos"]:
            r.setdefault("projects", [])
            r.setdefault("monitor", not r.get("archived", False))
            r["products"] = []
        self._link_products(data)
        self.data = data
        self.synced_at = auto.get("synced_at")

    @staticmethod
    def _link_products(data: dict):
        """Gắn repo với sản phẩm: khai báo tay (repos, repo_patterns) + tự động khi tên repo chứa tên sản phẩm."""
        for p in data["products"]:
            p["name"] = p.get("name") or p.get("component") or p["id"]
            p.setdefault("repos", [])
            p.setdefault("repo_patterns", [])
            p["project"] = (p.get("project") or "").upper()
            words = set()
            for n in (p["name"], p.get("component") or ""):
                words |= {w for w in norm(n).split() if len(w) > 2 and w not in _GENERIC}
            code = norm(p.get("code") or "").replace(" ", "")
            code_words = {code} if len(code) >= 2 and code not in _GENERIC else set()
            linked = set(p["repos"])
            for r in data["repos"]:
                if r["full_name"] in linked:
                    continue
                if r.get("projects") and p["project"] and p["project"] not in r["projects"]:
                    continue
                full = r["full_name"].lower()
                rwords = set(norm(r["full_name"].split("/")[-1].replace("-", " ").replace("_", " ")).split())
                if (any(pt.lower() in full for pt in p["repo_patterns"]) or (words and words <= rwords)
                        or (code_words and code_words <= rwords)):
                    linked.add(r["full_name"])
            p["repos"] = sorted(linked)
            for r in data["repos"]:
                if r["full_name"] in linked:
                    r["products"].append(p["id"])
                    if p["project"] and p["project"] not in r["projects"]:
                        r["projects"].append(p["project"])

    # ---------------- ghi directory.json (cập nhật qua prompt) ----------------
    def _manual_raw(self) -> dict:
        """Đọc directory.json để sửa. File lỗi cú pháp thì DỪNG, không ghi đè mất dữ liệu bạn tự viết."""
        if not self.path.exists():
            d = {}
        else:
            try:
                d = json.loads(self.path.read_text("utf-8-sig"))
            except ValueError as e:
                raise ValueError(f"{self.path.name} đang lỗi cú pháp JSON ({e}); hãy sửa tay trước khi cập nhật qua prompt")
        for k in ("projects", "products", "teams", "members", "repos", "value_streams"):
            d.setdefault(k, [])
        return d

    def update_manual(self, change) -> None:
        """change(d): hàm sửa dict của directory.json. Ghi kiểu nguyên tử rồi nạp lại."""
        with self._lock:
            d = self._manual_raw()
            change(d)
            for k in [k for k in ("projects", "products", "teams", "members", "repos", "value_streams") if not d[k]]:
                del d[k]
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        self.reload()

    @staticmethod
    def manual_entry(items: list[dict], match, create: dict | None) -> dict | None:
        """Tìm mục theo hàm match; không có thì tạo mới từ create (nếu có)."""
        for it in items:
            if match(it):
                return it
        if create is not None:
            items.append(dict(create))
            return items[-1]
        return None

    # ---------------- đồng bộ tự động ----------------
    def cache_age_hours(self) -> float:
        if not self.cache_path.exists():
            return float("inf")
        return (time.time() - self.cache_path.stat().st_mtime) / 3600

    def sync(self, force: bool = True) -> str:
        """Lấy dữ liệu mới từ Jira vào directory.cache.json. Không đụng tới directory.json."""
        import config
        from sync_directory import fetch_all
        with self._lock:
            if not force and self.cache_age_hours() < config.DIRECTORY_SYNC_HOURS:
                return "Danh bạ còn mới, bỏ qua."
            self._last_sync_try = time.time()
            try:
                cache = fetch_all(projects=config.DIRECTORY_SYNC_PROJECTS, groups=config.DIRECTORY_SYNC_GROUPS)
                tmp = self.cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(self.cache_path)
                self.last_sync_error = ""
            except Exception as e:
                self.last_sync_error = str(e)
                return f"Đồng bộ danh bạ lỗi: {e}"
        self.reload()
        return (f"Đã đồng bộ: {len(self.data['projects'])} project, {len(self.data['members'])} thành viên, "
                f"{len(self.data['teams'])} nhóm, {len(self.data['products'])} sản phẩm, {len(self.data['repos'])} repo.")

    def sync_if_stale(self) -> str | None:
        import config
        if config.DIRECTORY_SYNC_HOURS > 0 and self.cache_age_hours() >= config.DIRECTORY_SYNC_HOURS:
            return self.sync(force=False)
        return None

    def refresh_on_miss(self, min_interval_s: int = 600) -> bool:
        """Không tìm thấy ai -> có thể là người mới: đồng bộ ngay (tối đa 10 phút/lần)."""
        import config
        if config.DIRECTORY_SYNC_HOURS <= 0 or time.time() - self._last_sync_try < min_interval_s:
            return False
        self.sync()
        return not self.last_sync_error

    def start_background_sync(self):
        """Dùng cho web.py: đồng bộ khi khởi động nếu cũ, rồi định kỳ."""
        import config
        if config.DIRECTORY_SYNC_HOURS <= 0:
            return

        def loop():
            while True:
                msg = self.sync_if_stale()
                if msg:
                    print(f"[danh bạ] {datetime.now():%H:%M} {msg}")
                time.sleep(600)
        threading.Thread(target=loop, daemon=True, name="directory-sync").start()

    def status(self) -> dict:
        return {"synced_at": self.synced_at, "projects": len(self.data["projects"]),
                "members": len(self.data["members"]), "teams": len(self.data["teams"]),
                "repos": len(self.data["repos"]), "products": len(self.data["products"]),
                "channels": len(self.data["channels"]),
                "error": self.last_sync_error}

    @property
    def loaded(self) -> bool:
        return bool(self.data["members"] or self.data["projects"])

    # ---------------- tra cứu trực tiếp ----------------
    def member(self, username: str) -> dict | None:
        return next((m for m in self.data["members"] if m["username"].lower() == (username or "").lower()), None)

    def team(self, name: str) -> dict | None:
        r = self.match_team(name)
        return r[0][0] if r and r[0][1] >= 0.85 else None

    def teams_of(self, username: str) -> list[str]:
        return [t["name"] for t in self.data["teams"] if username in t.get("members", [])]

    def gitea_of(self, username: str) -> str:
        m = self.member(username)
        return (m or {}).get("gitea") or username

    def jira_by_identity(self, name_or_email: str) -> str | None:
        """Từ email / tên git / username Gitea -> username Jira (dùng khi đối chiếu người commit)."""
        q = (name_or_email or "").lower()
        local = q.split("@")[0]
        for m in self.data["members"]:
            ids = {m["username"].lower(), (m.get("email") or "").lower(), (m.get("gitea") or "").lower(),
                   (m.get("email") or "").split("@")[0].lower(), norm(m.get("display_name", ""))}
            if q in ids or local in ids or norm(q) in ids:
                return m["username"]
        return None

    # ---------------- khớp mờ ----------------
    @staticmethod
    def _score(query: str, names: list[str], filler: set = _FILLER) -> float:
        """Điểm 0..1: query khớp với một trong các tên (họ tên, username, biệt danh)."""
        raw = norm(query)
        q_tok = _tokens(query, filler)
        q_full = " ".join(q_tok)
        if not raw:
            return 0.0
        best = 0.0
        for n in names:
            if not n:
                continue
            n_full = norm(n)
            n_tok = n_full.split()
            if n_full and (raw == n_full or q_full == n_full or q_full.replace(" ", "") == n_full.replace(" ", "")):
                return 1.0
            if not q_full:
                continue
            # Tên Việt: tên gọi là từ cuối ("Nguyễn Văn Nam" -> "nam")
            if len(q_tok) == 1 and n_tok and q_tok[0] == n_tok[-1]:
                best = max(best, 0.9)
            # Mọi từ trong query đều có trong tên (vd "van nam", "thi lan")
            elif q_tok and all(w in n_tok for w in q_tok):
                best = max(best, 0.88 if len(q_tok) > 1 else 0.7)
            # Gõ sai nhẹ / thiếu dấu cách
            best = max(best, _ratio(q_full, n_full) * 0.92,
                       max((_ratio(q_full, w) * 0.8 for w in n_tok if len(w) > 2), default=0))
        return round(best, 3)

    def _rank(self, items: list[dict], names_of, query: str, limit: int, filler: set = _FILLER) -> list[tuple[dict, float]]:
        scored = [(it, self._score(query, names_of(it), filler)) for it in items]
        scored = [x for x in scored if x[1] >= 0.55]
        scored.sort(key=lambda x: -x[1])
        return scored[:limit]

    def match_member(self, query: str, team: str | None = None, limit: int = 5) -> list[tuple[dict, float]]:
        members = [m for m in self.data["members"] if m.get("active", True)]
        # Gợi ý nhóm trong câu, vd "Nam backend" -> lọc theo nhóm Backend
        hint = team
        if not hint:
            for t in self.data["teams"]:
                for alias in [t["name"], *t.get("aliases", [])]:
                    a = norm(alias)
                    if a and re.search(rf"\b{re.escape(a)}\b", norm(query)):
                        hint, query = t["name"], norm(query).replace(a, " ")
                        break
                if hint:
                    break
        if hint:
            t = self.team(hint)
            if t:
                in_team = [m for m in members if m["username"] in t.get("members", [])]
                ranked = self._rank(in_team, self._member_names, query, limit)
                if ranked:
                    return ranked
        return self._rank(members, self._member_names, query, limit)

    @staticmethod
    def _member_names(m: dict) -> list[str]:
        return [m.get("display_name", ""), m["username"], m.get("gitea", ""),
                (m.get("email") or "").split("@")[0], *m.get("aliases", [])]

    def match_project(self, query: str, limit: int = 5) -> list[tuple[dict, float]]:
        q = (query or "").strip()
        for p in self.data["projects"]:  # mã project gõ đúng => chắc chắn
            if p["key"].lower() == q.lower():
                return [(p, 1.0)]
        return self._rank(self.data["projects"], lambda p: [p["key"], p.get("name", ""), *p.get("aliases", [])], q, limit,
                          _FILLER_PROJECT)

    # ---------------- repo ----------------
    @staticmethod
    def _repo_names(r: dict) -> list[str]:
        return [r["full_name"], r.get("name", ""), r.get("description", "")[:60], *r.get("aliases", [])]

    def repo(self, full_name: str) -> dict | None:
        return next((r for r in self.data["repos"] if r["full_name"].lower() == (full_name or "").lower()), None)

    def match_repo(self, query: str, limit: int = 5) -> list[tuple[dict, float]]:
        q = (query or "").strip()
        exact = self.repo(q) or next((r for r in self.data["repos"] if r.get("name", "").lower() == q.lower()), None)
        if exact and sum(r.get("name", "").lower() == q.lower() for r in self.data["repos"]) <= 1:
            return [(exact, 1.0)]
        filler = _FILLER_PROJECT | {"repo", "repository", "git", "gitea", "code", "ma", "nguon"}
        qn = q.replace("/", " ").replace("-", " ").replace("_", " ")
        ranked = self._rank(self.data["repos"], self._repo_names, qn, limit, filler)
        # Với repo, mọi từ trong query nằm trong tên repo là đủ chắc (vd "infra" -> infra-scripts)
        q_tok = _tokens(qn, filler)
        boosted = []
        for r, sc in ranked:
            words = set(norm(r["full_name"].replace("/", " ").replace("-", " ").replace("_", " ")).split())
            boosted.append((r, max(sc, 0.88) if q_tok and all(w in words for w in q_tok) else sc))
        boosted.sort(key=lambda x: -x[1])
        return boosted

    def repos_for(self, project: str | None = None, team: str | None = None, monitored_only: bool = True) -> list[str]:
        out = []
        for r in self.data["repos"]:
            if monitored_only and not r.get("monitor", True):
                continue
            if project and project.upper() not in [p.upper() for p in r.get("projects", [])]:
                continue
            if team and (r.get("team") or "").lower() != team.lower():
                continue
            out.append(r["full_name"])
        return out

    # ---------------- Mattermost ----------------
    def mm_username(self, username: str) -> str:
        m = self.member(username) or {}
        return m.get("mattermost") or username

    def channel(self, ref: str | None) -> dict | None:
        """'team/kenh' hoặc 'kenh' (ưu tiên MM_TEAM nếu trùng tên ở nhiều team)."""
        if not ref:
            return None
        r = ref.strip().lstrip("~").lower()
        exact = [c for c in self.data["channels"] if c["ref"].lower() == r or c["name"].lower() == r
                 or c.get("display_name", "").lower() == r]
        if len(exact) > 1:
            import config
            exact = [c for c in exact if c["team"] == config.MM_TEAM] or exact
        return exact[0] if exact else None

    def match_channel(self, query: str, limit: int = 5) -> list[tuple[dict, float]]:
        hit = self.channel(query)
        if hit:
            return [(hit, 1.0)]
        filler = _FILLER_PROJECT | {"kenh", "channel", "group", "phong", "chat"}
        return self._rank(self.data["channels"],
                          lambda c: [c["name"].replace("-", " "), c.get("display_name", ""), *c.get("aliases", [])],
                          query, limit, filler)

    # ---------------- sản phẩm ----------------
    def product(self, pid: str) -> dict | None:
        return next((p for p in self.data["products"] if p["id"].lower() == (pid or "").lower()), None)

    def match_product(self, query: str, project: str | None = None, limit: int = 5) -> list[tuple[dict, float]]:
        items = [p for p in self.data["products"] if not project or p["project"] == project.upper()]
        hit = self.product(query)
        if hit:
            return [(hit, 1.0)]
        filler = _FILLER_PROJECT | {"san", "pham", "sanpham", "product", "module", "phan", "he"}
        code_hit = [p for p in items if p.get("code") and p["code"].lower() == (query or "").strip().lower()]
        if len(code_hit) == 1:
            return [(code_hit[0], 1.0)]
        return self._rank(items, lambda p: [p["name"], p.get("component") or "", p.get("code") or "", *p.get("aliases", [])],
                          query, limit, filler)

    def products_for(self, project: str | None = None) -> list[dict]:
        return [p for p in self.data["products"] if not project or p["project"] == project.upper()]

    def products_of_issue(self, issue: dict) -> list[dict]:
        proj = issue["key"].split("-")[0].upper()
        comps = {c.lower() for c in issue.get("components") or []}
        labels = set(issue.get("labels") or [])
        return [p for p in self.products_for(proj)
                if (p.get("component") and p["component"].lower() in comps) or product_label(p) in labels]

    def match_team(self, query: str, limit: int = 3) -> list[tuple[dict, float]]:
        return self._rank(self.data["teams"], lambda t: [t["name"], *t.get("aliases", [])], query, limit, _FILLER_PROJECT)

    # ---------------- quyết định ----------------
    @staticmethod
    def pick(ranked: list[tuple[dict, float]], threshold: float = 0.85, gap: float = 0.08):
        """Trả về mục duy nhất nếu đủ chắc chắn, ngược lại None (cần hỏi lại người dùng)."""
        if not ranked or ranked[0][1] < threshold:
            return None
        if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < gap:
            return None
        return ranked[0][0]

    # ---------------- tóm tắt cho system prompt ----------------
    def prompt_summary(self, max_members: int = 80) -> str:
        if not self.loaded:
            return ""
        lines = ["Danh bạ (dùng để hiểu tên trong yêu cầu; khi giao việc vẫn có thể ghi tên/biệt danh, hệ thống tự quy đổi):"]
        if self.data["projects"]:
            lines.append("Project: " + "; ".join(
                f"{p['key']} = {p.get('name', '')}" + (f" ({', '.join(p['aliases'])})" if p.get("aliases") else "")
                for p in self.data["projects"]))
        for t in self.data["teams"]:
            alias = f" ({', '.join(t['aliases'])})" if t.get("aliases") else ""
            lines.append(f"Nhóm {t['name']}{alias}: {', '.join(t.get('members', []))}"
                         + (f" — project {', '.join(t['projects'])}" if t.get("projects") else ""))
        prods = self.data["products"]
        if prods and len(prods) <= 80:
            lines.append("Sản phẩm (project/sản phẩm → repo): " + "; ".join(
                f"{p['id']}" + (f" [{p['code']}]" if p.get("code") else "")
                + (f" ({', '.join(p['aliases'])})" if p.get("aliases") else "")
                + (f" → {', '.join(p['repos'])}" if p.get("repos") else "") for p in prods))
        elif prods:
            lines.append(f"Có {len(prods)} sản phẩm — dùng resolve_product / list_products để tra.")
        vss = self.data.get("value_streams", [])
        if vss:
            lines.append("Value stream (VS): " + "; ".join(
                v["name"] + (f" [{v['code']}]" if v.get("code") else "") + f" — Team Lead: {', '.join(v.get('pms', [])) or 'chưa có'}"
                for v in vss))
        repos = [r for r in self.data["repos"] if r.get("monitor", True)]
        if repos and len(repos) <= 60:
            lines.append("Repo Gitea: " + "; ".join(
                r["full_name"] + (f" [{', '.join(r['projects'])}]" if r.get("projects") else "")
                + (f" ({', '.join(r['aliases'])})" if r.get("aliases") else "") for r in repos))
        elif repos:
            lines.append(f"Có {len(repos)} repo Gitea — dùng resolve_repo / gitea_list_repos để tra.")
        act = [m for m in self.data["members"] if m.get("active", True)]
        if len(act) <= max_members:
            lines.append("Thành viên: " + "; ".join(
                f"{m['username']} = {m.get('display_name', '')}" + (f" ({', '.join(m['aliases'])})" if m.get("aliases") else "")
                for m in act))
        else:
            lines.append(f"Có {len(act)} thành viên — dùng công cụ resolve_member để tra.")
        return "\n".join(lines)


directory = Directory()
