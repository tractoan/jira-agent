"""Khai báo công cụ (function calling) cho LLM và hàm thực thi tương ứng."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

import config
import important
import notes
import notify
import roles
from directory import directory, norm as _norm, product_id, product_label
from gitea_client import GiteaClient
from jira_client import JiraClient, JiraError

jira = JiraClient()
gitea = GiteaClient()


def _weak(ranked) -> bool:
    """Không có ứng viên nào khớp mạnh => có thể là người/project mới chưa có trong danh bạ."""
    return not ranked or ranked[0][1] < 0.85


class NoChange(Exception):
    """Thao tác không làm thay đổi gì -> trả kết quả ngay, không hỏi xác nhận."""
    def __init__(self, payload: dict):
        super().__init__(payload.get("message"))
        self.payload = {"unchanged": True, **payload}


class ResolveError(Exception):
    """Không xác định chắc chắn được người / project -> trả danh sách ứng viên để LLM hỏi lại."""
    def __init__(self, payload: dict):
        super().__init__(payload.get("error"))
        self.payload = payload


def _cand_member(m, score):
    return {"username": m["username"], "display_name": m.get("display_name"), "teams": directory.teams_of(m["username"]),
            "score": score}


_SELF = {"tôi", "mình", "em", "tớ", "tao", "me", "myself", "chính mình", "bản thân"}


def resolve_user(query: str, team: str | None = None) -> str:
    """Tên / biệt danh / username -> username Jira. Danh bạ trống thì giữ nguyên."""
    q = (query or "").strip()
    words = [w for w in q.lower().split() if w not in {"của", "cho", "bản", "thân"}]
    if q.lower() in _SELF or (words and " ".join(words) in _SELF):   # "tôi", "của tôi", "mình" (có dấu)
        return roles.me()
    if not q or not directory.loaded or directory.member(q):
        return directory.member(q)["username"] if directory.member(q) else q
    ranked = directory.match_member(q, team)
    if _weak(ranked) and directory.refresh_on_miss():   # có thể là người mới vào -> đồng bộ rồi thử lại
        ranked = directory.match_member(q, team)
    hit = directory.pick(ranked)
    if hit:
        return hit["username"]
    raise ResolveError({"error": f"Không chắc '{q}' là ai. Hãy hỏi lại người dùng, liệt kê các lựa chọn.",
                        "candidates": [_cand_member(m, sc) for m, sc in ranked] or "không có ai khớp"})


def _where_declared(key: str) -> list[str]:
    """Mã project này đang được khai báo ở đâu trong danh bạ (để người dùng biết chỗ sửa)."""
    k, out = key.upper(), []
    d = directory.data
    out += [f"nhóm '{t['name']}'" for t in d.get("teams", []) if k in [x.upper() for x in t.get("projects", [])]]
    out += [f"value stream '{v['name']}'" for v in d.get("value_streams", []) if k in [x.upper() for x in v.get("projects", [])]]
    out += [f"danh sách project (quản lý: {p.get('manager')})" if p.get("manager") else "danh sách project"
            for p in d.get("projects", []) if p.get("key", "").upper() == k]
    out += [f"sản phẩm '{p.get('name')}'" for p in d.get("products", []) if str(p.get("project", "")).upper() == k]
    try:
        import important
        out += [f"quy tắc tự cập nhật {r['id']}" for r in important.rules()
                if re.search(rf'(?<![A-Za-z0-9_]){re.escape(k)}(?![A-Za-z0-9_-])', r.get("jql", ""), re.I)]
    except Exception:
        pass
    return out


def check_project_key(key: str) -> str:
    """Kiểm tra mã project với Jira: có thì trả mã hiện tại (mã cũ của project đã đổi mã -> mã mới); không có / không có
    quyền xem -> ResolveError (missing_project) kèm project gần giống và chỗ đang khai báo mã đó.
    Không lấy được danh sách project từ Jira thì không kết luận (giữ nguyên mã)."""
    k = (key or "").strip()
    try:
        vis = jira.visible_projects()
    except Exception:
        return k
    if not vis or not k:
        return k
    by = {p["key"].upper(): p for p in vis}
    if k.upper() in by:
        return by[k.upper()]["key"]
    p = jira.project_by_key(k)                 # mã cũ sau khi đổi mã project
    if p and p["key"].upper() in by:
        return p["key"]
    ranked = sorted(((p, directory._score(k, [p["key"], p.get("name", "")], set())) for p in vis), key=lambda t: -t[1])
    where = _where_declared(k)
    raise ResolveError({
        "error": f"Không có project '{k}' trên Jira, hoặc tài khoản Jira '{config.JIRA_USER}' không có quyền xem project này."
                 + (f" Mã này đang được khai báo trong: {', '.join(where)} — hãy sửa lại cho đúng." if where else ""),
        "missing_project": k, "declared_in": where,
        "candidates": [{"key": p["key"], "name": p.get("name"), "score": round(sc, 2)} for p, sc in ranked[:5] if sc >= 0.3]
                      or [{"key": p["key"], "name": p.get("name")} for p in vis[:8]]})


def jira_has_project(key: str) -> bool:
    """True chỉ khi XÁC NHẬN được project có trên Jira (mã hiện tại hoặc mã cũ)."""
    try:
        vis = {p["key"].upper() for p in jira.visible_projects()}
    except Exception:
        return False
    return key.upper() in vis or bool((jira.project_by_key(key) or {}).get("key", "").upper() in vis)


def _resolve_for_remove(query: str, existing: list[str]) -> str:
    """Bỏ project khỏi danh bạ: mã trùng mã đang khai báo thì nhận luôn, KHÔNG hỏi Jira (để gỡ được mã sai / đã xoá)."""
    q = (query or "").strip()
    hit = next((k for k in existing if k.upper() == q.upper()), None)
    return hit or resolve_project(q)


def resolve_project(query: str) -> str:
    q = (query or "").strip() or config.JIRA_DEFAULT_PROJECT
    if not directory.loaded:
        return check_project_key(q)        # danh bạ chưa đồng bộ: không để chữ gõ tự do đi thẳng vào JQL
    ranked = directory.match_project(q)
    if _weak(ranked) and directory.refresh_on_miss():
        ranked = directory.match_project(q)
    hit = directory.pick(ranked)
    if hit:
        return check_project_key(hit["key"])
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,11}", q) and (not ranked or ranked[0][1] < 0.85):
        # trông như một mã project mà danh bạ chưa có: hỏi Jira — có thì dùng, không có thì báo rõ mã này không tồn tại
        if jira_has_project(q):
            return check_project_key(q)
        check_project_key(q)                # ném ResolveError(missing_project) nếu Jira xác nhận được là không có
    raise ResolveError({"error": f"Không chắc project '{q}' là project nào. Hãy hỏi lại người dùng.",
                        "candidates": [{"key": p["key"], "name": p.get("name"), "score": sc} for p, sc in ranked]
                        or [{"key": p["key"], "name": p.get("name")} for p in directory.data["projects"]]})


def resolve_product(query: str, project: str | None = None) -> dict:
    """Tên / biệt danh sản phẩm -> sản phẩm (kèm project, component, repo)."""
    q = (query or "").strip()
    ranked = directory.match_product(q, project)
    if _weak(ranked) and directory.refresh_on_miss():
        ranked = directory.match_product(q, project)
    hit = directory.pick(ranked)
    if hit:
        return hit
    raise ResolveError({"error": f"Không chắc sản phẩm '{q}' là sản phẩm nào. Hãy hỏi lại người dùng.",
                        "candidates": [{"product": p["id"], "aliases": p.get("aliases"), "score": sc} for p, sc in ranked]
                        or [p["id"] for p in directory.products_for(project)]})


def resolve_repo(query: str) -> str:
    """Tên / biệt danh repo (hoặc tên sản phẩm có đúng 1 repo) -> owner/repo."""
    q = (query or "").strip()
    if not directory.data["repos"] or directory.repo(q):
        return q
    ranked = directory.match_repo(q)
    if _weak(ranked) and directory.refresh_on_miss():
        ranked = directory.match_repo(q)
    hit = directory.pick(ranked)
    if hit:
        return hit["full_name"]
    prod = directory.pick(directory.match_product(q))   # "repo của sản phẩm thanh toán"
    if prod and len(prod["repos"]) == 1:
        return prod["repos"][0]
    if prod and prod["repos"]:
        raise ResolveError({"error": f"Sản phẩm {prod['id']} có nhiều repo, hỏi người dùng muốn xem repo nào.",
                            "candidates": [{"repo": r} for r in prod["repos"]]})
    raise ResolveError({"error": f"Không chắc repo '{q}' là repo nào. Hãy hỏi lại người dùng.",
                        "candidates": [{"repo": r["full_name"], "projects": r.get("projects"), "score": sc}
                                       for r, sc in ranked] or "không có repo nào khớp"})


def repos_for_issue(issue: dict) -> list[str] | None:
    """Repo của sản phẩm (component/nhãn của issue) > repo của project > None (quét tất cả)."""
    rs = sorted({r for p in directory.products_of_issue(issue) for r in p.get("repos", [])})
    return rs or repos_for_keys([issue["key"]])


def activity_by_scope(issues: list[dict]) -> dict:
    """Mỗi repo chỉ quét MỘT lần, với đúng các issue cần tới repo đó (theo sản phẩm / project)."""
    all_repos = None
    per_repo: dict[str, list[str]] = {}
    for i in issues:
        repos = repos_for_issue(i)
        if repos is None:
            all_repos = all_repos or gitea.repos()
            repos = all_repos
        for r in repos:
            per_repo.setdefault(r, []).append(i["key"])
    out = {i["key"]: {"commits": [], "branches": [], "pulls": []} for i in issues}
    for repo, keys in per_repo.items():
        for k, act in gitea.activity_for_keys(keys, [repo]).items():
            for field in ("commits", "branches", "pulls", "errors"):
                if act.get(field):
                    out[k].setdefault(field, []).extend(act[field])
    for v in out.values():
        v["commits"].sort(key=lambda c: c["date"] or "", reverse=True)
    return out


def repos_for_keys(keys: list[str]) -> list[str] | None:
    """Chỉ quét repo gắn với project của các issue (nhanh hơn). Project chưa gắn repo nào -> quét tất cả."""
    projects = {k.split("-")[0].upper() for k in keys}
    out = set()
    for p in projects:
        rs = directory.repos_for(project=p)
        if not rs:
            return None
        out.update(rs)
    return sorted(out) or None


def list_repos(project: str | None = None, team: str | None = None) -> list[dict]:
    if project:
        project = resolve_project(project)
    names = set(directory.repos_for(project=project, team=team, monitored_only=False)) if directory.data["repos"] else None
    if names is None:
        return [{"repo": r} for r in gitea.repos()]
    return [{"repo": r["full_name"], "projects": r.get("projects"), "team": r.get("team"), "aliases": r.get("aliases"),
             "monitor": r.get("monitor", True), "description": r.get("description"), "url": r.get("url")}
            for r in directory.data["repos"] if r["full_name"] in names]


def list_products(project: str | None = None) -> list[dict]:
    key = resolve_project(project) if project else None
    return [{"product": p["id"], "name": p["name"], "component": p.get("component"), "aliases": p.get("aliases"),
             "team": p.get("team"), "owner": p.get("owner"), "repos": p.get("repos")}
            for p in directory.products_for(key)]


def gitea_name(username: str) -> str:
    m = directory.member(username)
    return (m or {}).get("gitea") or config.USER_MAP.get(username, username)


def _display(username: str | None) -> str | None:
    m = directory.member(username or "")
    return f"{username} ({m['display_name']})" if m and m.get("display_name") else username


# ---------- chuẩn hoá tham số trước khi hỏi xác nhận ----------
def _warn(show: dict, warnings: list[str]) -> dict:
    if warnings:
        show["⚠ Lưu ý"] = "; ".join(warnings)
    return show


def _attach_notice(args: dict, show: dict, want: bool, plan: dict | None) -> None:
    """Gắn thông báo Mattermost vào thao tác ghi; hiện trên khung xác nhận, gửi sau khi Jira ghi thành công."""
    if want and plan:
        args["_after"] = plan
        show["Thông báo Mattermost"] = "nhắn riêng " + ", ".join(_display(u) for u in notify.recipients(plan))


def _check_dates(args: dict, creating: bool) -> list[str]:
    """Kiểm tra / bổ sung ngày bắt đầu - kết thúc. Trả về ghi chú hiển thị."""
    notes_ = []
    for k in ("start_date", "duedate"):
        if args.get(k):
            try:
                args[k] = date.fromisoformat(str(args[k]).strip()[:10]).isoformat()
            except ValueError:
                raise ResolveError({"error": f"{k}='{args[k]}' không hợp lệ, cần YYYY-MM-DD (tự quy đổi 'thứ 6', 'cuối tháng'...)"})
    if creating and args.get("duedate") and not args.get("start_date") and config.JIRA_DEFAULT_START_TODAY:
        args["start_date"] = date.today().isoformat()
        notes_.append("ngày bắt đầu mặc định là hôm nay")
    if args.get("start_date") and args.get("duedate") and args["start_date"] > args["duedate"]:
        raise ResolveError({"error": f"Ngày bắt đầu {args['start_date']} sau ngày kết thúc {args['duedate']}. Hỏi lại người dùng."})
    return notes_


def _date_show(show: dict, args: dict, extra: list[str]):
    df = jira.date_fields()
    if args.get("start_date"):
        show["start_date"] = args["start_date"] + (f"  → trường '{df['start']['name']}'" if df["start"]
                                                   else "  (Jira không có trường ngày bắt đầu: bỏ qua)")
        if extra:
            show["start_date"] += f" ({'; '.join(extra)})"
    if args.get("duedate"):
        show["duedate"] = args["duedate"] + ("  → Due Date" + (f" + '{df['end']['name']}'" if df["end"] and df["end"]["id"] != "duedate" else ""))


# ======================= Program Increment =======================
def program_increments_of(project: str, issuetype: str | None = None) -> dict:
    key = resolve_project(project)
    m = jira.pi_meta(key, issuetype)
    if not m:
        return {"error": "Jira không có trường Program Increment (tên khác thì đặt JIRA_PI_FIELD)"}
    if not m["on_screen"] and not m["options"]:
        return {"project": key, "uses_pi": False, "note": f"Project {key} không dùng trường {m['field']['name']}"}
    return {"project": key, "uses_pi": True, "field": m["field"]["name"], "required": m["required"],
            "program_increments": _pi_choices(m)}


_PI_CUR = ("hien tai", "nay", "current", "this", "dang chay", "bay gio")
_PI_NEXT = ("toi", "sau", "next", "ke tiep", "tiep theo", "sap toi")
_PI_PREV = ("truoc", "previous", "prev", "vua roi", "cu")


def _pi_num(label: str) -> int | None:
    """Số PI trong tên lựa chọn: 'PI3', 'PI 3 - 2027', '2027.PI3', 'Program Increment 3' -> 3."""
    m = re.search(r"(?:\bpi|increment)\s*[-_.#]?\s*(\d{1,2})(?!\d)", label, re.I) or re.fullmatch(r"\s*(\d{1,2})\s*", label)
    return int(m.group(1)) if m else None


def _pi_current() -> int | None:
    try:
        import sprint_calendar as cal
        sp = cal.current() or cal.upcoming()
        return int(sp["pi"]) if sp else None
    except Exception:
        return None


def _pi_target(query: str) -> tuple[int | None, str]:
    """Hiểu cách nhập tương đối: 'PI hiện tại', 'PI tới', 'PI sau nữa', 'PI trước', 'PI 3', 'sprint 2.3', '3'."""
    raw, q = str(query).lower(), _norm(query)
    m = re.search(r"sprint\s*(\d{1,2})\s*[.]\s*\d+", raw) or re.search(r"(?:\bpi|increment)\s*[-_.#]?\s*(\d{1,2})(?!\d)", raw) \
        or re.fullmatch(r"\s*(\d{1,2})\s*", raw)
    if m:
        return int(m.group(1)), f"PI {m.group(1)}"
    has = lambda words: any(re.search(rf"\b{w}\b", q) for w in words)
    step = None
    if has(("sau nua", "next next")):
        step = 2
    elif has(_PI_NEXT):
        step = 1
    elif has(_PI_PREV):
        step = -1
    elif has(_PI_CUR):
        step = 0
    if step is None:
        return None, ""
    cur = _pi_current()
    if cur is None:
        return None, "chưa có lịch sprint để biết PI hiện tại"
    return cur + step, f"PI {cur + step} ({'hiện tại' if step == 0 else f'PI hiện tại {cur} {step:+d}'})"


def _pi_choices(meta: dict) -> list[dict]:
    cur = _pi_current()
    out = []
    for o in meta["options"]:
        n = _pi_num(o["value"])
        out.append({"value": o["value"], **({"note": "PI hiện tại"} if cur is not None and n == cur else
                                              {"note": "PI tới"} if cur is not None and n == cur + 1 else {})})
    return out


def _pi_need(meta: dict, project: str, why: str) -> ResolveError:
    cur = _pi_current()
    sug = next((o["value"] for o in meta["options"] if cur is not None and _pi_num(o["value"]) == cur), None)
    return ResolveError({"error": f"{why} Hỏi người dùng chọn một Program Increment (liệt kê đánh số), rồi gọi lại với "
                                  f"program_increment = giá trị đã chọn.",
                         "field": meta["field"]["name"], "project": project,
                         "program_increments": _pi_choices(meta) or "không lấy được danh sách: hỏi người dùng gõ đúng tên PI",
                         **({"suggested": sug} if sug else {})})


def resolve_pi(query: str, meta: dict, project: str) -> dict:
    """Quy đổi cách nhập của người dùng ra một lựa chọn {id, value} của trường Program Increment."""
    opts = meta["options"]
    q = str(query).strip()
    exact = [o for o in opts if q.lower() in (o["value"].lower(), o["id"].lower())]
    if len(exact) == 1:
        return exact[0]
    n, how = _pi_target(q)
    if n is not None:
        hits = [o for o in opts if _pi_num(o["value"]) == n]
        if not opts and meta.get("kind") in ("string", None):
            return {"id": f"PI{n}", "value": f"PI{n}", "how": how}       # trường chữ: ghi theo dạng PI<n>
        if len(hits) > 1:                    # cùng số PI ở nhiều năm -> ưu tiên năm nay / năm sau
            y = str(date.today().year)
            hits = [o for o in hits if y in o["value"]] or [o for o in hits if str(int(y) + 1) in o["value"]] or hits
        if len(hits) == 1:
            return {**hits[0], "how": how}
        raise _pi_need(meta, project, f"'{q}' ứng với PI {n} nhưng {'có nhiều lựa chọn' if hits else 'không có lựa chọn nào'} khớp.")
    if how:
        raise _pi_need(meta, project, f"Không hiểu '{q}': {how}.")
    nq = _norm(q)
    hits = [o for o in opts if nq and nq in _norm(o["value"])]
    if len(hits) == 1:
        return hits[0]
    if not opts and meta.get("kind") in ("string", None):
        return {"id": q, "value": q}
    raise _pi_need(meta, project, f"Không chắc '{q}' là Program Increment nào.")


def _apply_pi(args: dict, show: dict, warnings: list, project: str, issuetype: str | None, key: str | None = None):
    """Gắn Program Increment vào thao tác tạo / sửa. Tạo issue ở project bắt buộc PI mà chưa có -> hỏi chọn."""
    q = args.pop("program_increment", None)
    try:
        meta = jira.pi_meta(project, issuetype, key)
    except Exception:
        meta = None
    if not meta:
        if q:
            warnings.append("Jira không có trường Program Increment (hoặc tên khác: đặt JIRA_PI_FIELD): bỏ qua PI")
        return
    if not meta["on_screen"] and not meta["options"]:      # project này không dùng PI
        if q:
            show["Program Increment"] = f"bỏ qua: project {project} không dùng trường {meta['field']['name']}"
        return
    if not q:
        if meta["required"] and not key:
            raise _pi_need(meta, project, f"Project {project} bắt buộc trường {meta['field']['name']} khi tạo issue.")
        return
    opt = resolve_pi(q, meta, project)
    args.setdefault("extra_fields", {})[meta["field"]["id"]] = jira.pi_value(opt, meta)
    show[meta["field"]["name"]] = opt["value"] + (f"  ← {opt['how']}" if opt.get("how") else "")
    if not meta["on_screen"]:
        warnings.append(f"Trường {meta['field']['name']} không có trên màn hình {'sửa' if key else 'tạo'} issue: Jira có thể từ chối")


def prep_create(args: dict) -> tuple[dict, dict]:
    args = dict(args)
    want = args.pop("notify", True)
    date_notes = _check_dates(args, creating=True)
    sprint_q = args.pop("sprint", None)
    prod = None
    if args.get("product"):
        prod = resolve_product(args.pop("product"), resolve_project(args["project"]) if args.get("project") else None)
        args["project"] = prod["project"]
        if prod.get("component"):
            args["components"] = [prod["component"]]
        else:
            args["labels"] = sorted(set(args.get("labels") or []) | {product_label(prod)})
    args["project"] = resolve_project(args.get("project", ""))
    if args.get("assignee"):
        args["assignee"] = resolve_user(args["assignee"])
    elif roles.profile()["role"] == "dev":
        args["assignee"] = roles.me()          # dev tạo việc => mặc định cho chính mình
    warnings = roles.check_assign(args.get("assignee"), args["project"])
    sprint_note = None
    if sprint_q:
        if not project_uses_sprint(args["project"]):
            sp, sprint_note = {"backlog": True}, f"bỏ qua: project {args['project']} không dùng sprint (không có board Scrum)"
        else:
            try:
                sp = resolve_sprint(sprint_q, args["project"])
            except ResolveError as e:
                if "Không tìm thấy sprint" not in str(e.payload.get("error")):
                    raise
                sp, sprint_note = {"backlog": True}, "bỏ qua: chưa có sprint đang chạy / sắp tới, issue nằm ở backlog"
        if not sp.get("backlog"):
            args["sprint_id"] = sp["id"]
    show = dict(args)
    if sprint_note:
        show["sprint"] = sprint_note
    if args.get("sprint_id"):
        show.pop("sprint_id")
        show["sprint"] = f"{sp['name']} ({ {'active': 'đang chạy', 'future': 'sắp tới'}.get(sp['state'], sp['state']) })"
    _date_show(show, args, date_notes)
    if args.get("assignee"):
        show["assignee"] = _display(args["assignee"])
    p = next((p for p in directory.data["projects"] if p["key"] == args["project"]), None)
    if p:
        show["project"] = f"{p['key']} ({p.get('name', '')})"
    if prod:
        show.pop("components", None)
        show["sản phẩm"] = prod["name"] + (f" (component {prod['component']})" if prod.get("component") else "")
    show.pop("program_increment", None)
    _apply_pi(args, show, warnings, args["project"], args.get("issuetype"))
    _attach_notice(args, show, want, notify.change_plan("created", args.get("assignee"), {"summary": args["summary"]},
                                                        priority=args.get("priority"), duedate=args.get("duedate"),
                                                        start_date=args.get("start_date")))
    return args, _warn(show, warnings)


def prep_assign(args: dict) -> tuple[dict, dict]:
    args = dict(args)
    want = args.pop("notify", True)
    args["assignee"] = resolve_user(args["assignee"])
    warnings = roles.check_assign(args["assignee"], args["key"].split("-")[0])
    show = _warn({**args, "assignee": _display(args["assignee"])}, warnings)
    if want and notify.enabled():
        issue = jira.get_issue(args["key"])
        _attach_notice(args, show, want, notify.change_plan("assigned", args["assignee"], issue))
    return args, show


def edit_prep(event: str):
    """Sửa (updated) / chuyển trạng thái (transitioned) / bình luận (commented)."""
    def prep(args: dict) -> tuple[dict, dict]:
        args = dict(args)
        want = args.pop("notify", True)
        issue = jira.get_issue(args["key"])
        warnings = roles.check_edit(issue, "comment" if event == "commented" else "edit")
        if event == "updated":
            _check_dates(args, creating=False)
        show = {"issue": f"{issue['key']} — {issue['summary']}", "người làm": _display(issue.get("assignee")) or "chưa giao",
                **{k: v for k, v in args.items() if k != "key"}}
        if event == "updated":
            _date_show(show, args, [])
            if args.get("program_increment"):
                show.pop("program_increment", None)
                _apply_pi(args, show, warnings, issue["key"].split("-")[0], None, issue["key"])
        _attach_notice(args, show, want, notify.change_plan(event, issue.get("assignee"), issue,
                                                            **{k: v for k, v in args.items() if k not in ("key", "extra_fields")}))
        return args, _warn(show, warnings)
    return prep


def after_write(plan: dict, result: dict, args: dict) -> dict:
    """Chạy sau khi Jira ghi thành công: gửi thông báo Mattermost đã được duyệt."""
    try:
        return notify.send(plan, {"key": (result or {}).get("key") or args.get("key", "")})
    except Exception as e:
        return {"errors": [str(e)]}


# ======================= Mattermost: nhắn tin, giục tiến độ =======================
def resolve_channel(query: str) -> dict:
    ranked = directory.match_channel(query)
    if _weak(ranked) and directory.refresh_on_miss():
        ranked = directory.match_channel(query)
    hit = directory.pick(ranked)
    if hit:
        return hit
    raise ResolveError({"error": f"Không chắc kênh '{query}' là kênh nào (bot chỉ đăng được vào kênh nó là thành viên).",
                        "candidates": [{"channel": c["ref"], "display_name": c.get("display_name"), "score": sc}
                                       for c, sc in ranked] or "không có kênh nào khớp"})


def _channel_of(ref: str | None) -> dict | None:
    return (directory.channel(ref) or resolve_channel(ref)) if ref else None


def _target(people=None, team=None, product=None, channel=None) -> dict:
    """Quy đổi người nhận: người cụ thể / nhóm / sản phẩm / kênh -> danh sách user + kênh (nếu có)."""
    if not (people or team or product or channel):
        raise ResolveError({"error": "Chưa rõ gửi cho ai: cần người, nhóm, sản phẩm hoặc kênh."})
    users, ch, label = [], None, []
    if people:
        users += [resolve_user(x) for x in (people if isinstance(people, list) else [people])]
        label.append("người: " + ", ".join(_display(u) for u in users))
    if team:
        t = directory.team(team)
        if not t:
            raise ResolveError({"error": f"Không thấy nhóm '{team}'", "teams": [x["name"] for x in directory.data["teams"]]})
        users += t.get("members", [])
        ch = ch or _channel_of(t.get("channel"))
        label.append(f"nhóm {t['name']}")
    if product:
        p = resolve_product(product)
        t = directory.team(p["team"]) if p.get("team") else None
        members = (t or {}).get("members", []) or ([p["owner"]] if p.get("owner") else [])
        if not members and not (p.get("channel") or (t or {}).get("channel")):
            raise ResolveError({"error": f"Sản phẩm {p['id']} chưa khai báo nhóm (team), người phụ trách (owner) "
                                         "hay kênh (channel) trong directory.json."})
        users += members
        ch = ch or _channel_of(p.get("channel") or (t or {}).get("channel"))
        label.append(f"sản phẩm {p['id']}")
    if channel:
        ch = resolve_channel(channel)
    return {"users": list(dict.fromkeys(u for u in users if u)), "channel": ch, "label": "; ".join(label)}


def _require_mm():
    if not notify.enabled():
        raise ResolveError({"error": "Chưa cấu hình Mattermost (MM_URL và MM_USER/MM_PASSWORD trong .env)."})


def prep_message(args: dict) -> tuple[dict, dict]:
    _require_mm()
    tg = _target(args.get("people"), args.get("team"), args.get("product"), args.get("channel"))
    issue = jira.get_issue(args["issue"]) if args.get("issue") else None
    via_channel = tg["channel"] is not None and args.get("via", "channel") == "channel"
    plan = notify.message_plan(args["message"], tg["users"], tg["channel"] if via_channel else None,
                               tg["users"] if args.get("mention", True) else [], issue)
    notify.check_size(plan)
    return {"_plan": plan}, {"Gửi tới": tg["label"] or tg["channel"]["ref"], **notify.preview(plan)}


def prep_nudge(args: dict) -> tuple[dict, dict]:
    _require_mm()
    tg = _target(args.get("people"), args.get("team"), args.get("product"), None)
    if args.get("product"):
        p = resolve_product(args["product"])
        jql = product_jql(p) + " AND statusCategory != Done AND assignee is not EMPTY"
        if args.get("people") or args.get("team"):
            jql += " AND assignee in (" + ", ".join(f'"{u}"' for u in tg["users"]) + ")"
    else:
        jql = "statusCategory != Done AND assignee in (" + ", ".join(f'"{u}"' for u in tg["users"]) + ")"
    rep = monitor(jql=jql + " ORDER BY duedate ASC", max_issues=100)
    only_flagged = args.get("only_flagged", True)
    by_user: dict[str, list] = {}
    for i in rep["issues"]:
        if i["assignee"] and (i["flags"] or not only_flagged):
            by_user.setdefault(i["assignee"], []).append(i)
    if not by_user:
        raise ResolveError({"nothing_to_nudge": True,
                            "message": f"Không có việc nào {'có cảnh báo ' if only_flagged else ''}cần giục ({tg['label']})."})
    warnings = roles.check_nudge(list(by_user))
    via_channel = args.get("via") == "channel"
    ch = tg["channel"] if via_channel else None
    if via_channel and not ch:
        raise ResolveError({"error": "Nhóm/sản phẩm này chưa khai báo kênh (channel) trong directory.json; "
                                     "hãy nhắn riêng (via=dm) hoặc chỉ định kênh."})
    plan = notify.nudge_plan(by_user, args.get("note"), ch)
    notify.check_size(plan)
    show = {"Giục": ", ".join(f"{_display(u)}: {len(v)} việc" for u, v in by_user.items()), **notify.preview(plan)}
    return {"_plan": plan}, _warn(show, warnings)


# ======================= Cập nhật danh bạ local (directory.json) qua prompt =======================
def _as_list(x) -> list:
    return [] if not x else (x if isinstance(x, list) else [x])


def _names(users) -> str:
    return ", ".join(_display(u) for u in users)


def _channel_ref(ref: str | None) -> str | None:
    if not ref:
        return None
    return resolve_channel(ref)["ref"] if notify.enabled() and directory.data["channels"] else ref.strip().lstrip("~")


def prep_team_update(args: dict) -> tuple[dict, dict]:
    me = roles.me()
    name = (args.get("team") or "").strip()
    mine = [t for t in directory.data["teams"] if (t.get("lead") or "").lower() == me.lower()]
    existing = directory.team(name) if name else (mine[0] if len(mine) == 1 else None)
    if not name and len(mine) > 1:
        raise ResolveError({"error": "Bạn đang phụ trách nhiều nhóm, hỏi người dùng nhóm nào.",
                            "teams": [t["name"] for t in mine]})
    team = existing["name"] if existing else (name or f"Nhóm {(directory.member(me) or {}).get('display_name') or me}")
    creating = existing is None
    if creating and name and not (args.get("add_members") or args.get("lead") or args.get("add_projects")):
        raise ResolveError({"error": f"Không thấy nhóm '{name}'. Hỏi người dùng muốn sửa nhóm nào, hay tạo nhóm mới (kèm thành viên).",
                            "teams": [t["name"] for t in directory.data["teams"]]})
    ch = {"team": team, "create": creating, "delete": bool(args.get("delete")),
          "rename": (args.get("rename") or "").strip() or None,
          "lead": resolve_user(args["lead"]) if args.get("lead") else (me if creating else None),
          "add_members": [resolve_user(x) for x in _as_list(args.get("add_members"))],
          "remove_members": [resolve_user(x) for x in _as_list(args.get("remove_members"))],
          "add_projects": [resolve_project(x) for x in _as_list(args.get("add_projects"))],
          "remove_projects": [_resolve_for_remove(x, (existing or {}).get("projects", [])) for x in _as_list(args.get("remove_projects"))],
          "add_aliases": _as_list(args.get("add_aliases")),
          "channel": _channel_ref(args.get("channel"))}
    if existing:   # bỏ phần không thay đổi: người đã có trong nhóm, người không có để bỏ...
        cur_m, cur_p = set(existing.get("members", [])), set(existing.get("projects", []))
        already = [u for u in ch["add_members"] if u in cur_m]
        ch["add_members"] = [u for u in ch["add_members"] if u not in cur_m]
        ch["remove_members"] = [u for u in ch["remove_members"] if u in cur_m]
        ch["add_projects"] = [k for k in ch["add_projects"] if k not in cur_p]
        ch["remove_projects"] = [k for k in ch["remove_projects"] if k in cur_p]
        ch["add_aliases"] = [a for a in ch["add_aliases"] if a not in existing.get("aliases", [])]
        if ch["lead"] and ch["lead"] == existing.get("lead"):
            ch["lead"] = None
        if ch["channel"] and ch["channel"] == existing.get("channel"):
            ch["channel"] = None
        if ch["rename"] == team:
            ch["rename"] = None
        if not any(ch[k] for k in ("delete", "rename", "lead", "add_members", "remove_members", "add_projects",
                                   "remove_projects", "add_aliases", "channel")):
            raise NoChange({"message": f"Nhóm {team} không có gì thay đổi"
                                       + (f" ({_names(already)} đã ở trong nhóm)" if already else "") + ".",
                            "team": {k: existing.get(k) for k in ("name", "lead", "members", "projects")}})
    show = {"Nhóm": team + (" (tạo mới)" if creating else "")}
    if ch["delete"]:
        show["Thao tác"] = "XOÁ nhóm khỏi danh bạ local"
    for k, lbl, f in (("rename", "Đổi tên thành", str), ("lead", "Trưởng nhóm", _display),
                      ("add_members", "Thêm thành viên", _names), ("remove_members", "Bỏ thành viên", _names),
                      ("add_projects", "Thêm project", ", ".join), ("remove_projects", "Bỏ project", ", ".join),
                      ("add_aliases", "Thêm biệt danh", ", ".join), ("channel", "Kênh Mattermost", str)):
        if ch[k]:
            show[lbl] = f(ch[k])
    warnings = []
    if creating and mine:
        warnings.append(f"Tạo nhóm MỚI; bạn đang phụ trách: {', '.join(t['name'] for t in mine)}")
    cur_lead = (existing or {}).get("lead")
    if existing and cur_lead and cur_lead.lower() != me.lower() and (ch["lead"] or "").lower() != me.lower():
        warnings.append(f"Nhóm {team} do {_display(cur_lead)} phụ trách")
    if ch["lead"] and ch["lead"].lower() != me.lower():
        warnings.append(f"Trưởng nhóm sẽ là {_display(ch['lead'])}, không phải bạn")
    show["Lưu vào"] = "directory.json (local)"
    return {"_change": ch}, _warn(show, warnings)


def apply_team(_change: dict) -> dict:
    c = _change

    def change(d):
        t = directory.manual_entry(d["teams"], lambda x: x.get("name", "").lower() == c["team"].lower(), {"name": c["team"]})
        if c["delete"]:
            d["teams"].remove(t)
            return
        if c["rename"]:
            t["name"] = c["rename"]
        if c["lead"]:
            t["lead"] = c["lead"]
        cur_members = t.get("members") or (directory.team(c["team"]) or {}).get("members", [])
        t["members"] = sorted((set(cur_members) | set(c["add_members"]) | ({c["lead"]} if c["lead"] else set()))
                              - set(c["remove_members"]))
        projects = set(t.get("projects") or (directory.team(c["team"]) or {}).get("projects", []))
        t["projects"] = sorted((projects | set(c["add_projects"])) - set(c["remove_projects"]))
        t["aliases"] = sorted(set(t.get("aliases", [])) | set(c["add_aliases"]))
        if c["channel"]:
            t["channel"] = c["channel"]
        for k in ("aliases", "projects"):
            if not t[k]:
                t.pop(k)
    directory.update_manual(change)
    t = directory.team(c["rename"] or c["team"])
    return {"saved": "directory.json", "team": t, "profile": {k: v for k, v in roles.profile().items()
                                                               if k in ("role_label", "projects", "members")}} \
        if t else {"saved": "directory.json", "deleted": c["team"]}


def prep_project_manage(args: dict) -> tuple[dict, dict]:
    me = roles.me()
    action = "remove" if (args.get("action") or "add").lower() in ("remove", "bo", "bỏ", "xoa", "xoá") else "add"
    known = [p["key"] for p in directory.data["projects"]]
    keys = [(_resolve_for_remove(x, known) if action == "remove" else resolve_project(x)) for x in _as_list(args.get("projects"))]
    if not keys:
        raise ResolveError({"error": "Chưa rõ project nào."})
    who = resolve_user(args["manager"]) if args.get("manager") else me
    show = {"Project": ", ".join(f"{k} ({(next((p for p in directory.data['projects'] if p['key'] == k), {}) or {}).get('name', '')})"
                                 for k in keys),
            "Thao tác": ("Đặt " if action == "add" else "Bỏ ") + _display(who) + " làm Team Lead quản lý",
            "Lưu vào": "directory.json (local)"}
    warnings = [f"Team Lead là {_display(who)}, không phải bạn"] if who.lower() != me.lower() else []
    return {"_change": {"keys": keys, "action": action, "manager": who}}, _warn(show, warnings)


def apply_projects(_change: dict) -> dict:
    c = _change

    def change(d):
        for k in c["keys"]:
            p = directory.manual_entry(d["projects"], lambda x: x.get("key", "").upper() == k, {"key": k})
            cur = p.get("manager") or []
            cur = {cur} if isinstance(cur, str) else set(cur)
            cur = (cur | {c["manager"]}) if c["action"] == "add" else (cur - {c["manager"]})
            if not cur:
                p.pop("manager", None)
            else:
                p["manager"] = sorted(cur)[0] if len(cur) == 1 else sorted(cur)
        d["projects"] = [p for p in d["projects"] if set(p) - {"key"}]   # bỏ mục chỉ còn mã project
    directory.update_manual(change)
    return {"saved": "directory.json", "profile": {k: v for k, v in roles.profile().items() if k in ("role_label", "projects")}}


def prep_member_update(args: dict) -> tuple[dict, dict]:
    me = roles.me()
    u = resolve_user(args.get("person") or "tôi")
    role = (args.get("role") or "").strip().lower() or None
    if role and role != "auto":
        role = roles.canon_role(role) or role       # 'team lead' -> pm, 'leader' / 'trưởng nhóm' -> lead
    if role and role not in ("pm", "lead", "dev", "auto"):
        raise ResolveError({"error": "role phải là pm, lead, dev hoặc auto (tự xác định)"})
    ch = {"username": u, "role": role, "add_aliases": _as_list(args.get("add_aliases")),
          "remove_aliases": _as_list(args.get("remove_aliases")),
          "mattermost": (args.get("mattermost") or "").lstrip("@") or None, "gitea": args.get("gitea") or None}
    cur = directory.member(u) or {}
    if role and (role == (cur.get("role") or "auto") or (role in ("dev", "auto") and not cur.get("role")
                                                          and roles.profile(u)["role"] == "dev")):
        ch["role"] = role = None          # vai trò không đổi
    ch["add_aliases"] = [a for a in ch["add_aliases"] if a not in cur.get("aliases", [])]
    ch["remove_aliases"] = [a for a in ch["remove_aliases"] if a in cur.get("aliases", [])]
    for k in ("mattermost", "gitea"):
        if ch[k] and ch[k] == cur.get(k):
            ch[k] = None
    if not any(ch[k] for k in ("role", "add_aliases", "remove_aliases", "mattermost", "gitea")):
        raise NoChange({"message": f"Thông tin của {_display(u)} không có gì thay đổi, không cần cập nhật."})
    show = {"Thành viên": _display(u)}
    if role:
        show["Vai trò"] = "tự xác định" if role == "auto" else roles.ROLE_LABEL[role]
    for k, lbl in (("add_aliases", "Thêm biệt danh"), ("remove_aliases", "Bỏ biệt danh"),
                   ("mattermost", "Tài khoản Mattermost"), ("gitea", "Tài khoản Gitea")):
        if ch[k]:
            show[lbl] = ", ".join(ch[k]) if isinstance(ch[k], list) else ch[k]
    show["Lưu vào"] = "directory.json (local)"
    warnings = [f"Đổi vai trò của người khác ({_display(u)})"] if role and u.lower() != me.lower() else []
    return {"_change": ch}, _warn(show, warnings)


def apply_member(_change: dict) -> dict:
    c = _change

    def change(d):
        m = directory.manual_entry(d["members"], lambda x: x.get("username", "").lower() == c["username"].lower(),
                                   {"username": c["username"]})
        if c["role"] == "auto":
            m.pop("role", None)
        elif c["role"]:
            m["role"] = c["role"]
        al = (set(m.get("aliases", [])) | set(c["add_aliases"])) - set(c["remove_aliases"])
        if al:
            m["aliases"] = sorted(al)
        else:
            m.pop("aliases", None)
        for k in ("mattermost", "gitea"):
            if c[k]:
                m[k] = c[k]
    directory.update_manual(change)
    return {"saved": "directory.json", "member": directory.member(c["username"])}


def _product_fields(args: dict) -> dict:
    t = directory.team(args["team"]) if args.get("team") else None
    if args.get("team") and not t:
        raise ResolveError({"error": f"Không thấy nhóm '{args['team']}'", "teams": [x["name"] for x in directory.data["teams"]]})
    return {"add_aliases": _as_list(args.get("add_aliases") or args.get("aliases")),
            "remove_aliases": _as_list(args.get("remove_aliases")),
            "team": t["name"] if t else None,
            "owner": resolve_user(args["owner"]) if args.get("owner") else None,
            "channel": _channel_ref(args.get("channel")),
            "add_repos": [resolve_repo(r) for r in _as_list(args.get("add_repos"))],
            "add_repo_patterns": _as_list(args.get("add_repo_patterns")),
            "code": (args.get("code") or "").strip().upper() or None}


def _product_show(show: dict, f: dict) -> dict:
    for k, lbl, fn in (("code", "Ký hiệu", str), ("add_aliases", "Thêm tên gọi", ", ".join),
                       ("remove_aliases", "Bỏ tên gọi", ", ".join), ("team", "Nhóm phụ trách", str),
                       ("owner", "Người phụ trách", _display), ("channel", "Kênh Mattermost", str),
                       ("add_repos", "Gắn repo", ", ".join), ("add_repo_patterns", "Gắn repo có tên chứa", ", ".join)):
        if f.get(k):
            show[lbl] = fn(f[k])
    show["Lưu vào"] = "directory.json (local)"
    return show


def _check_code(code: str | None, project: str, skip_id: str | None = None):
    if code and any((p.get("code") or "").upper() == code and p["id"] != skip_id for p in directory.products_for(project)):
        raise ResolveError({"error": f"Ký hiệu {code} đã được dùng cho sản phẩm khác trong {project}."})


def prep_product_add(args: dict) -> tuple[dict, dict]:
    """Thêm sản phẩm chưa có trên Jira (không có Component)."""
    project = resolve_project(args.get("project") or "")
    name = (args.get("name") or "").strip()
    if not name:
        raise ResolveError({"error": "Thiếu tên sản phẩm."})
    dup = directory.pick(directory.match_product(name, project))
    if dup:
        raise ResolveError({"error": f"Đã có sản phẩm {dup['id']} trong {project}; dùng product_update để bổ sung.",
                            "product": dup["id"]})
    f = _product_fields(args)
    _check_code(f["code"], project)
    pid = f"{project}/{name}"
    label = product_label({"code": f["code"], "name": name})
    show = {"Sản phẩm mới": f"{name} trong project {project}", "Nhãn Jira cho issue": label}
    return ({"_change": {"create": True, "id": pid, "project": project, "name": name, "label": label, **f}},
            _product_show(show, f))


def prep_product_update(args: dict) -> tuple[dict, dict]:
    p = resolve_product(args["product"])
    f = _product_fields(args)
    _check_code(f["code"], p["project"], p["id"])
    ch = {"create": False, "id": p["id"], "project": p["project"], "component": p.get("component"), "name": p["name"],
          "rename": (args.get("rename") or "").strip() or None, "delete": bool(args.get("delete")), **f}
    if ch["delete"] and p.get("source") == "jira":
        raise ResolveError({"error": f"{p['id']} lấy từ Component trên Jira, không xoá ở danh bạ local được; "
                                     "hãy xoá Component trên Jira (hoặc chỉ bỏ tên gọi / repo)."})
    show = {"Sản phẩm": p["id"] + (" (Component Jira)" if p.get("source") == "jira" else " (local)")}
    if ch["delete"]:
        show["Thao tác"] = "XOÁ sản phẩm khỏi danh bạ local"
    if ch["rename"]:
        show["Đổi tên hiển thị"] = ch["rename"]
    warnings = []
    if f["code"] and p.get("source") == "local" and not p.get("component") and not p.get("label"):
        warnings.append("Đổi ký hiệu sẽ đổi nhãn Jira sp-... của sản phẩm; issue cũ mang nhãn cũ sẽ không còn được nhận diện")
    return {"_change": ch}, _warn(_product_show(show, f), warnings)


def apply_product(_change: dict) -> dict:
    c = _change

    def change(d):
        if c["create"]:
            e = {"id": c["id"], "project": c["project"], "name": c["name"], "label": c["label"]}
            d["products"].append(e)
        else:
            base = {"project": c["project"], **({"component": c["component"]} if c.get("component")
                                                  else {"id": c["id"], "name": c["name"]})}
            e = directory.manual_entry(d["products"], lambda x: product_id(x) == c["id"], base)
            if c.get("delete"):
                d["products"].remove(e)
                return
            if c.get("rename"):
                e["name"] = c["rename"]
        al = (set(e.get("aliases", [])) | set(c["add_aliases"])) - set(c["remove_aliases"])
        if al:
            e["aliases"] = sorted(al)
        else:
            e.pop("aliases", None)
        if c["add_repos"]:
            e["repos"] = sorted(set(e.get("repos", [])) | set(c["add_repos"]))
        if c["add_repo_patterns"]:
            e["repo_patterns"] = sorted(set(e.get("repo_patterns", [])) | set(c["add_repo_patterns"]))
        for k in ("team", "owner", "channel", "code"):
            if c[k]:
                e[k] = c[k]
    directory.update_manual(change)
    p = directory.product(c["id"])
    if not p:
        return {"saved": "directory.json", "deleted": c["id"]}
    return {"saved": "directory.json", "product": {k: v for k, v in p.items()
                                                   if k in ("id", "name", "code", "aliases", "team", "owner", "channel", "repos")}}


# ======================= Ghi chú / nhắc nhở (notes.json) =======================
def _note_refs(args: dict) -> dict:
    return {"people": [resolve_user(x) for x in _as_list(args.get("people"))],
            "issues": [x.upper() for x in _as_list(args.get("issues"))],
            "project": resolve_project(args["project"]) if args.get("project") else None,
            "product": resolve_product(args["product"])["id"] if args.get("product") else None}


def note_add(text: str, due=None, time=None, **refs) -> dict:
    n = notes.add(text, due, time, **_note_refs(refs))
    return {"saved": "notes.json", "note": notes.fmt(n),
            **({"mattermost": "sẽ nhắn riêng bạn đúng giờ (khi web đang chạy)"} if n.get("time") and notify.enabled() else {})}


def note_list(when: str = "open", query: str | None = None, **refs) -> dict:
    r = _note_refs(refs)
    items = notes.find(when or "open", query, person=(r["people"] or [None])[0], project=r["project"],
                       product=r["product"], issue=(r["issues"] or [None])[0])
    return {"count": len(items), "notes": [notes.fmt(n) for n in items[:50]]}


def note_update(ids: list, action: str = "done", text=None, due=None, time=None) -> dict:
    ids = [int(str(i).lstrip("#")) for i in _as_list(ids)]
    if action == "delete":
        return {"saved": "notes.json", "deleted": notes.delete(ids)}
    out = []
    for i in ids:
        n = notes.update(i, text=text, due=due, time=time,
                         done=True if action == "done" else False if action == "reopen" else None)
        out.append(notes.fmt(n) + (" ✓" if n.get("done") else ""))
    return {"saved": "notes.json", "notes": out}


def my_profile() -> dict:
    p = roles.profile()
    return {**p, "members": [_display(u) for u in p["members"]][:50]}


def _parse_dt(s: str | None) -> datetime | None:
    """Đọc ngày giờ ISO 8601 từ Gitea/Jira, chạy được cả trên Python 3.9/3.10
    (bản cũ không hiểu đuôi 'Z', phần lẻ giây khác 6 chữ số, múi giờ dạng +0700)."""
    if not s:
        return None
    s = s.strip().replace(" ", "T", 1)
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)(?:[.,](\d+))?([+-]\d{2}:?\d{2})?$", s)
    if not m:
        return None
    base, frac, tz = m.groups()
    if frac:
        base += "." + (frac + "000000")[:6]
    if tz:
        base += tz if ":" in tz else tz[:3] + ":" + tz[3:]
    try:
        dt = datetime.fromisoformat(base)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.astimezone()   # không có múi giờ -> hiểu là giờ máy


# ======================= Giám sát =======================
def product_jql(p: dict) -> str:
    if p.get("component"):
        return f'project = {p["project"]} AND component = "{p["component"]}"'
    return f'project = {p["project"]} AND labels = "{product_label(p)}"'


def _drop_projects(jql: str, keys: list[str]) -> str | None:
    """Bỏ các mã project trong mọi 'project in (...)' của JQL; danh sách rỗng thì bỏ cả vế OR đó.
    Không bỏ được (vd chỉ có một điều kiện project) -> None."""
    bad = {k.upper() for k in keys}

    def fix(m):
        items = [x.strip() for x in m.group(1).split(",") if x.strip()]
        keep = [x for x in items if x.strip('"\'').upper() not in bad]
        return "project in (" + ", ".join(keep) + ")" if keep else "\x00"
    out = re.sub(r"project\s+in\s*\(([^)]*)\)", fix, jql, flags=re.I)
    out = re.sub(r'project\s*=\s*"?([A-Za-z][A-Za-z0-9_]*)"?', lambda m: "\x00" if m.group(1).upper() in bad else m.group(0), out, flags=re.I)
    out = re.sub(r"\x00\s+OR\s+|\s+OR\s+\x00", "", out, flags=re.I)
    if "\x00" in out or out == jql:
        return None
    return re.sub(r"\(\s*([^()]*?)\s*\)(?=\s+AND\b)", lambda m: m.group(0) if " OR " in m.group(1).upper() else m.group(1), out)


def _split_visible(keys: list[str]) -> tuple[list[str], list[str]]:
    """(mã xem được — đã đổi sang mã hiện tại nếu là mã cũ, mã không xem được). Không lấy được danh sách từ Jira
    thì coi như xem được hết (để Jira tự báo)."""
    try:
        vis = {p["key"].upper(): p["key"] for p in jira.visible_projects()}
    except Exception:
        return list(keys), []
    if not vis:
        return list(keys), []
    ok, bad = [], []
    for k in keys:
        cur = vis.get(k.upper()) or vis.get(((jira.project_by_key(k) or {}).get("key") or "").upper())
        (ok if cur else bad).append(cur or k)
    return list(dict.fromkeys(ok)), bad


def skipped_info(keys: list[str]) -> list[dict]:
    """Chi tiết các project bị bỏ qua (cho giao diện hiện gọn, bấm mới xem)."""
    return [{"key": k, "declared_in": _where_declared(k)} for k in dict.fromkeys(keys)]


def _search_tolerant(jql: str, n: int, **kw) -> tuple[list[dict], list[str], str]:
    """jira.search; nếu Jira báo project không tồn tại (mã sai trong danh bạ / phạm vi) thì bỏ mã đó và chạy lại.
    Trả (issues, mã đã bỏ, JQL đã chạy)."""
    dropped: list[str] = []
    for _ in range(6):
        try:
            return jira.search(jql, n, **kw), dropped, jql
        except JiraError as e:
            miss = list(getattr(e, "missing_projects", []) or [])
            new = _drop_projects(jql, miss) if miss else None
            if not new:
                raise
            dropped += miss
            jql = new
    return jira.search(jql, n, **kw), dropped, jql


def _dropped_note(dropped: list[str]) -> str:
    """Ghi chú NGẮN (chi tiết nơi khai báo nằm ở skipped_projects / check_connections.py)."""
    ks = list(dict.fromkeys(dropped))
    return f"Bỏ qua {len(ks)} project không xem được: {', '.join(ks)}."


def monitor(jql: str | None = None, max_issues: int = 30, team: str | None = None, project: str | None = None,
            product: str | None = None, sprint: str | None = None) -> dict:
    """Đối chiếu issue Jira đang mở với hoạt động trên Gitea và gắn cờ cảnh báo."""
    sprint_cond = _sprint_jql(sprint, project) if sprint and not jql else None
    if not jql and (team or project or product or sprint_cond) and (team or project or product):
        conds = ["statusCategory != Done"]
        if product:
            conds.insert(0, product_jql(resolve_product(product, resolve_project(project) if project else None)))
        elif project:
            conds.insert(0, f"project = {resolve_project(project)}")
        if team:
            t = directory.team(team)
            if not t:
                raise ResolveError({"error": f"Không thấy nhóm '{team}'",
                                    "teams": [x["name"] for x in directory.data["teams"]]})
            conds.append("assignee in (" + ", ".join(f'"{u}"' for u in t["members"]) + ")")
        else:
            conds.append("assignee is not EMPTY")
        jql = " AND ".join(conds) + " ORDER BY priority DESC, duedate ASC"
    default_scope = not jql
    prof = roles.profile()
    pre_dropped: list[str] = []
    if default_scope:
        # Lọc TRƯỚC: chỉ giữ project tài khoản xem được, để tab Giám sát luôn hiện việc của các project còn lại
        ok, pre_dropped = _split_visible(prof.get("managed_projects") or [])
        if pre_dropped:
            prof = {**prof, "managed_projects": ok}
        jql = roles.scope_jql(prof)   # project mình quản lý (kể cả chưa giao) + mọi việc của thành viên nhóm mình
    if sprint_cond:
        head, _, order = jql.partition(" ORDER BY ")
        jql = f"{sprint_cond} AND {head}" + (f" ORDER BY {order}" if order else "")
    issues, dropped, jql = _search_tolerant(jql, max_issues)   # còn sót mã sai (vd danh sách project lỗi) -> bỏ, chạy lại
    dropped = list(dict.fromkeys(pre_dropped + dropped))
    skipped = {"skipped_projects": skipped_info(dropped)} if dropped else {}
    total = getattr(jira, "last_total", len(issues))
    if not issues:
        return {"jql": jql, "scope": roles.scope_text(prof) if default_scope else None, "issues": [],
                "members": _member_summary([], prof) if default_scope else [], **skipped,
                "note": "Không có issue nào khớp JQL." + (" " + _dropped_note(dropped) if dropped else "")}

    activity = activity_by_scope(issues)
    now = datetime.now(timezone.utc)
    today = date.today()
    report = []
    for i in issues:
        act = activity[i["key"]]
        last = _parse_dt(act["commits"][0]["date"]) if act["commits"] else None
        days_idle = (now - last).days if last else None
        flags = []
        in_progress = i["status_category"] == "indeterminate"
        done = i["status_category"] == "done"

        if in_progress and not act["commits"] and not act["branches"]:
            flags.append("ĐANG LÀM nhưng chưa có commit/branch nào nhắc mã issue")
        if in_progress and days_idle is not None and days_idle > config.STALE_DAYS:
            flags.append(f"Không có commit mới {days_idle} ngày")
        if i["duedate"] and not done and date.fromisoformat(i["duedate"]) < today:
            flags.append(f"QUÁ HẠN (hạn {i['duedate']})")
        sp = i.get("sprint")
        if sp and not done:
            end = _parse_dt(sp.get("end"))
            left = (end.date() - today).days if end else None
            if sp["state"] == "closed":
                flags.append(f"SPRINT '{sp['name']}' ĐÃ ĐÓNG mà chưa xong")
            elif sp["state"] == "active" and left is not None and left < 0:
                flags.append(f"SPRINT '{sp['name']}' QUÁ HẠN {-left} ngày")
            elif sp["state"] == "active" and left is not None and left <= config.SPRINT_WARN_DAYS:
                flags.append(f"Sprint '{sp['name']}' kết thúc sau {left} ngày")
        merged = [p for p in act["pulls"] if p["merged"]]
        open_prs = [p for p in act["pulls"] if p["state"] == "open"]
        if merged and not done:
            flags.append("PR đã merge nhưng issue chưa chuyển Done")
        if open_prs:
            flags.append(f"{len(open_prs)} PR đang chờ review")
        if not i["assignee"]:
            flags.append("CHƯA GIAO người làm")
        if i["assignee"] and act["commits"]:
            expected = gitea_name(i["assignee"])
            authors = {c["author"] for c in act["commits"]}
            if expected not in authors:
                flags.append(f"Commit do {', '.join(sorted(a for a in authors if a))} thực hiện, không phải người được giao ({i['assignee']})")

        report.append({
            **{k: i[k] for k in ("key", "summary", "status", "assignee", "priority", "duedate")},
            "project": i["key"].split("-")[0],
            "sprint": ({"id": i["sprint"]["id"], "name": i["sprint"]["name"], "state": i["sprint"]["state"],
                        "end": (i["sprint"].get("end") or "")[:10] or None} if i.get("sprint") else None),
            "assignee_name": (directory.member(i["assignee"] or "") or {}).get("display_name"),
            "commit_count": len(act["commits"]),
            "last_commit": act["commits"][0] if act["commits"] else None,
            "days_since_last_commit": days_idle,
            "branches": [f"{b['repo']}:{b['name']}" for b in act["branches"]],
            "pulls": [{"repo": p["repo"], "number": p["number"], "state": "merged" if p["merged"] else p["state"],
                       "title": p["title"], "url": p["url"]} for p in act["pulls"]],
            "flags": flags,
            "errors": act.get("errors"),
        })
    report.sort(key=lambda r: -len(r["flags"]))
    return {"jql": jql, "scope": roles.scope_text(prof) if default_scope else None,
            "checked_at": now.isoformat(timespec="minutes"),
            "total": total, "shown": len(report),
            **({"note": " ".join(x for x in [f"Chỉ hiện {len(report)}/{total} issue; tăng max_issues hoặc thu hẹp phạm vi."
                                              if total > len(report) else "", _dropped_note(dropped) if dropped else ""] if x)}
               if total > len(report) or dropped else {}),
            "members": _member_summary(report, prof) if default_scope else [], **skipped,
            "issues": report}


def _member_summary(report: list[dict], prof: dict) -> list[dict]:
    """Tổng hợp theo người: thành viên nhóm mình (kể cả người đang không có việc) + mọi người có việc trong phạm vi."""
    people = list(dict.fromkeys(prof["lead_members"] + sorted({r["assignee"] for r in report if r["assignee"]})))
    out = []
    for u in people:
        mine = [r for r in report if r["assignee"] == u]
        last = max((r["last_commit"]["date"] for r in mine if r["last_commit"]), default=None)
        out.append({"user": u, "name": (directory.member(u) or {}).get("display_name") or u,
                    "in_team": u in prof["lead_members"], "open": len(mine),
                    "flagged": sum(1 for r in mine if r["flags"]),
                    "overdue": sum(1 for r in mine if any(f.startswith("QUÁ HẠN") for f in r["flags"])),
                    "last_commit": last[:10] if last else None})
    unassigned = sum(1 for r in report if not r["assignee"])
    if unassigned:
        out.append({"user": None, "name": "(chưa giao)", "in_team": False, "open": unassigned,
                    "flagged": unassigned, "overdue": 0, "last_commit": None})
    if not config.perf_warnings():
        # Tắt cảnh báo hiệu suất cá nhân: chỉ còn số việc, xếp theo tên (không xếp ai nhiều cảnh báo lên đầu)
        out = [{k: v for k, v in m.items() if k not in ("flagged", "overdue", "last_commit")} for m in out]
        out.sort(key=lambda x: (x["user"] is None, _norm(x["name"])))
        return out
    out.sort(key=lambda x: (-x["flagged"], -x["open"]))
    return out


def issue_progress(key: str) -> dict:
    """Chi tiết một issue + toàn bộ commit/branch/PR liên quan."""
    issue = jira.get_issue(key)
    act = gitea.activity_for_keys([key], repos_for_issue(issue))[key]
    issue["products"] = [p["id"] for p in directory.products_of_issue(issue)]
    return {"issue": issue, "gitea": act}


def user_workload(username: str) -> dict:
    """Danh sách việc đang mở của một người và hoạt động commit gần đây trên Gitea."""
    username = resolve_user(username)
    issues = jira.search(f'assignee = "{username}" AND statusCategory != Done ORDER BY priority DESC', 50)
    gitea_user = gitea_name(username)
    recent = []
    for repo in gitea.repos():
        try:
            recent += [c for c in gitea.commits(repo, limit=50) if c["author"] == gitea_user]
        except Exception:
            continue
    recent.sort(key=lambda c: c["date"] or "", reverse=True)
    return {"user": _display(username), "teams": directory.teams_of(username),
            "open_issues": issues, "recent_commits": recent[:15]}


def team_overview(team: str) -> dict:
    """Thành viên của nhóm và số việc đang mở của từng người."""
    t = directory.team(team)
    if not t:
        raise ResolveError({"error": f"Không thấy nhóm '{team}'", "teams": [x["name"] for x in directory.data["teams"]]})
    issues = jira.search("assignee in (" + ", ".join(f'"{u}"' for u in t["members"]) + ") AND statusCategory != Done", 200)
    load = {u: [] for u in t["members"]}
    for i in issues:
        load.setdefault(i["assignee"], []).append(f"{i['key']} [{i['status']}] {i['summary']}")
    return {"team": t["name"], "projects": t.get("projects", []),
            "members": [{"user": _display(u), "open_count": len(v), "open_issues": v[:10]}
                        for u, v in sorted(load.items(), key=lambda x: len(x[1]))]}


def resolve_member_tool(query: str, team: str | None = None) -> dict:
    ranked = directory.match_member(query, team)
    if _weak(ranked) and directory.refresh_on_miss():
        ranked = directory.match_member(query, team)
    return {"query": query, "best": directory.pick(ranked) and directory.pick(ranked)["username"],
            "candidates": [_cand_member(m, sc) for m, sc in ranked]}


def resolve_project_tool(query: str) -> dict:
    ranked = directory.match_project(query)
    return {"query": query, "best": (directory.pick(ranked) or {}).get("key"),
            "candidates": [{"key": p["key"], "name": p.get("name"), "score": sc} for p, sc in ranked]}


# ======================= Sprint (Jira Software) =======================
_CUR = {"hien tai", "dang chay", "current", "active", "nay", "sprint nay", "sprint hien tai"}
_NEXT = {"tiep theo", "sau", "ke tiep", "next", "sprint sau", "sprint tiep theo", "sprint toi"}


def _scope_projects(project: str | None) -> list[str]:
    if project:
        return [resolve_project(project)]
    p = roles.profile()
    return p["projects"] or ([config.JIRA_DEFAULT_PROJECT] if config.JIRA_DEFAULT_PROJECT else [])


def list_sprints(project: str | None = None, state: str = "active,future") -> list[dict]:
    out = []
    for k in _scope_projects(project):
        try:
            out += [{**sp, "project": k} for sp in jira.project_sprints(k, state)]
        except Exception as e:
            out.append({"project": k, "error": str(e)})
    return out


_USES_SPRINT: dict = {}


def project_uses_sprint(project: str) -> bool:
    """Project có board Scrum không (cache 10 phút). Không xem được board thì coi như có, để không bỏ sót."""
    import time as _t
    hit = _USES_SPRINT.get(project)
    if hit and _t.time() - hit[0] < 600:
        return hit[1]
    try:
        v = any(b.get("type") in (None, "scrum") for b in jira.boards(project))
    except Exception:
        return True
    _USES_SPRINT[project] = (_t.time(), v)
    return v


def resolve_sprint(query: str, project: str | None = None) -> dict:
    """'hiện tại' / 'tiếp theo' / tên / số id -> sprint (dict). 'backlog' -> {'backlog': True}."""
    from directory import norm
    q = norm(query or "hien tai")
    if q in ("backlog", "bo khoi sprint", "khong sprint"):
        return {"backlog": True, "name": "Backlog"}
    sprints = [x for x in list_sprints(project) if "error" not in x]
    if not sprints:
        raise ResolveError({"error": "Không tìm thấy sprint đang chạy / sắp tới nào (project chưa có board Scrum, "
                                     "hoặc tài khoản không có quyền xem board).", "projects": _scope_projects(project)})
    if q.isdigit():
        hit = [x for x in sprints if x["id"] == int(q)]
    elif q in _CUR:
        hit = [x for x in sprints if x["state"] == "active"]
    elif q in _NEXT:
        fut = sorted([x for x in sprints if x["state"] == "future"], key=lambda x: x["id"])
        hit = fut[:1] if len({x["board"] for x in fut}) <= 1 else [min((x for x in fut if x["board"] == b), key=lambda x: x["id"])
                                                                    for b in {x["board"] for x in fut}]
    else:
        ranked = sorted(((x, directory._score(query, [x["name"]], set())) for x in sprints), key=lambda t: -t[1])
        hit = [x for x, sc in ranked if sc >= 0.85][:2] or []
        if not hit:
            raise ResolveError({"error": f"Không thấy sprint '{query}'.", "sprints": [
                {"id": x["id"], "name": x["name"], "state": x["state"], "project": x["project"]} for x in sprints]})
    if len(hit) != 1:
        raise ResolveError({"error": f"Có {len(hit)} sprint khớp '{query}' (nhiều board). Hỏi người dùng chọn sprint nào.",
                            "sprints": [{"id": x["id"], "name": x["name"], "board": x.get("board_name"),
                                         "project": x["project"]} for x in (hit or sprints)]})
    return hit[0]


def _sprint_jql(sprint: str, project: str | None) -> str:
    from directory import norm
    q = norm(sprint)
    if q in _CUR or q in ("mo", "open", "dang mo"):
        return "sprint in openSprints()"
    if q in ("backlog",):
        return "sprint is EMPTY"
    return f"sprint = {resolve_sprint(sprint, project)['id']}"


def sprint_report(sprint: str | None = None, project: str | None = None) -> dict:
    """Tiến độ một sprint: tổng việc, xong / đang làm / chưa làm, theo người, số ngày còn lại."""
    sp = resolve_sprint(sprint or "hiện tại", project)
    if sp.get("backlog"):
        raise ResolveError({"error": "Backlog không phải sprint; dùng monitor(sprint='backlog') để xem việc trong backlog."})
    items = jira.search(f"sprint = {sp['id']} ORDER BY status, priority DESC", 500)
    cat = lambda i: i["status_category"] or "new"
    by_user: dict[str, dict] = {}
    for i in items:
        u = by_user.setdefault(i["assignee"] or "(chưa giao)", {"done": 0, "doing": 0, "todo": 0, "open_issues": []})
        k = {"done": "done", "indeterminate": "doing"}.get(cat(i), "todo")
        u[k] += 1
        if k != "done":
            u["open_issues"].append(f"{i['key']} [{i['status']}] {i['summary']}")
    end = _parse_dt(sp.get("end"))
    done = sum(1 for i in items if cat(i) == "done")
    return {"sprint": {k: sp.get(k) for k in ("id", "name", "state", "goal", "board_name", "project")},
            "start": (sp.get("start") or "")[:10] or None, "end": (sp.get("end") or "")[:10] or None,
            "days_left": (end.date() - date.today()).days if end else None,
            "total": len(items), "done": done,
            "doing": sum(1 for i in items if cat(i) == "indeterminate"), "todo": sum(1 for i in items if cat(i) == "new"),
            "percent_done": round(100 * done / len(items)) if items else 0,
            "by_person": {(_display(u) if u != "(chưa giao)" else u): v for u, v in by_user.items()}}


def prep_sprint_move(args: dict) -> tuple[dict, dict]:
    keys = [k.strip().upper() for k in _as_list(args.get("issues")) if k.strip()]
    if not keys:
        raise ResolveError({"error": "Chưa có mã issue nào."})
    sp = resolve_sprint(args.get("sprint") or "hiện tại", args.get("project") or keys[0].split("-")[0])
    warnings = []
    for k in keys:
        warnings += roles.check_edit(jira.get_issue(k))
    target = "Backlog (bỏ khỏi sprint)" if sp.get("backlog") else \
        f"{sp['name']} ({ {'active': 'đang chạy', 'future': 'sắp tới'}.get(sp['state'], sp['state']) }" \
        + (f", kết thúc {sp['end'][:10]}" if sp.get("end") else "") + ")"
    show = {"Issue": ", ".join(keys), "Đưa vào": target}
    return {"keys": keys, "sprint_id": None if sp.get("backlog") else sp["id"]}, _warn(show, sorted(set(warnings)))


def apply_sprint_move(keys: list[str], sprint_id: int | None) -> dict:
    return jira.move_to_backlog(keys) if sprint_id is None else jira.move_to_sprint(sprint_id, keys)


def create_issue_with_sprint(sprint_id: int | None = None, **kw) -> dict:
    try:
        res = jira.create_issue(**kw)
    except JiraError as e:
        if not jira.is_pi_error(e):
            raise
        pf = jira.pi_field()
        if pf and pf["id"] in (kw.get("extra_fields") or {}):     # đã gửi PI mà bị từ chối: project không nhận trường này
            kw2 = {**kw, "extra_fields": {k: v for k, v in kw["extra_fields"].items() if k != pf["id"]}}
            res = create_issue_with_sprint(sprint_id, **kw2)
            if res.get("key"):
                res["warning"] = (res.get("warning", "") + f" Không ghi được {pf['name']} (project {kw['project']} không nhận "
                                  f"trường này: {e}). Đã tạo issue không kèm PI.").strip()
            return res
        meta = jira.pi_meta(kw["project"], kw.get("issuetype")) or {"field": pf, "options": []}
        try:
            raise _pi_need(meta, kw["project"], f"Jira từ chối tạo issue vì Program Increment: {e}.")
        except ResolveError as r:
            return {"created": False, **r.payload}
    if sprint_id:
        try:
            jira.move_to_sprint(sprint_id, [res["key"]])
            res["sprint"] = sprint_id
        except Exception as e:
            res["warning"] = (res.get("warning", "") + f" Không đưa được vào sprint: {e}").strip()
    return res


# ======================= Scrum Master: lịch sprint, VS, lập lịch =======================
def sprint_calendar_show() -> dict:
    import sprint_calendar as cal
    d = cal.load()
    t = date.today().isoformat()
    cur, nxt = cal.current(), cal.upcoming()
    return {"source": d.get("source"), "synced_at": d.get("synced_at"), "method": d.get("method"),
            "warnings": d.get("warnings", []),
            "current": cur and {**cur, "days_left": (date.fromisoformat(cur["end"]) - date.today()).days},
            "next": nxt,
            "sprints": [{**x, "status": "đã qua" if x["end"] < t else "đang chạy" if x["start"] <= t else "sắp tới"}
                        for x in cal.sprints()]}


def sprint_calendar_sync() -> dict:
    import sprint_calendar as cal
    return {"saved": "sprint_calendar.json", **cal.sync()}


def prep_calendar_set(args: dict) -> tuple[dict, dict]:
    import sprint_calendar as cal
    rows, bad = [], []
    for line in _as_list(args.get("rows")):
        m = re.search(r"(\d+)\s*[.\-_/ ]\s*[iI]?\s*(\d+)", line)
        days = re.findall(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.\-]\d{1,2}(?:[/.\-]\d{2,4})?|\d{1,2}[\s\-][A-Za-z]{3}[A-Za-z]*(?:[\s\-]\d{2,4})?",
                          line[m.end():] if m else line)
        s_, e_ = (cal.parse_day(days[0]), cal.parse_day(days[1])) if m and len(days) >= 2 else (None, None)
        if s_ and e_:
            rows.append(cal._row(int(m.group(1)), int(m.group(2)), s_, e_))
        else:
            bad.append(line)
    if bad:
        raise ResolveError({"error": "Không hiểu các dòng: " + "; ".join(bad) + ". Mỗi dòng dạng 'PI.Iteration ngày_bắt_đầu ngày_kết_thúc', vd '2.3 30/11 11/12'."})
    mode = "replace" if (args.get("mode") or "merge") == "replace" else "merge"
    if mode == "merge":
        old = {r["code"]: r for r in cal.sprints()}
        old.update({r["code"]: r for r in rows})
        rows_all = list(old.values())
    else:
        rows_all = rows
    show = {"Thao tác": "Thay toàn bộ lịch" if mode == "replace" else "Thêm / sửa vào lịch hiện có",
            "Sprint": "\n".join(f"{r['name']}: {r['start']} → {r['end']}" for r in rows)}
    w = cal.validate(rows_all)
    return {"rows": rows_all}, _warn(show, w)


def apply_calendar_set(rows: list[dict]) -> dict:
    import sprint_calendar as cal
    return {"saved": "sprint_calendar.json", "diff": cal.save(rows, "nhập qua chat", "manual"), "count": len(rows)}


def prep_confluence(args: dict) -> tuple[dict, dict]:
    ch = {k: (args.get(k) or "").strip() for k in ("page_url", "username")}
    if not any(ch.values()):
        raise ResolveError({"error": "Cần link trang hoặc tên đăng nhập. Mật khẩu: người dùng gõ lệnh "
                                     "'/confluence password <mật khẩu>' trong khung chat (không đi qua LLM) hoặc đặt trong .env."})
    show = {"Trang lịch sprint": ch["page_url"] or "(giữ nguyên)", "Tài khoản": ch["username"] or "(giữ nguyên)",
            "Lưu vào": ".env", "Mật khẩu": "gõ '/confluence password ...' trong khung chat (không gửi qua LLM)"}
    return {"_change": ch}, show


def apply_confluence(_change: dict) -> dict:
    if _change.get("page_url"):
        config.save_env("CONFLUENCE_PAGE", _change["page_url"])
    if _change.get("username"):
        config.save_env("CONFLUENCE_USER", _change["username"])
    return {"saved": ".env", "page": config.CONFLUENCE_PAGE, "user": config.CONFLUENCE_USER,
            "password_set": bool(config.CONFLUENCE_PASSWORD)}


def vs_list() -> list[dict]:
    import sprint_calendar as cal
    import value_streams as vsm
    cur = cal.current()
    idx = vsm.SprintIndex(jira, "active,future") if cur else None
    out = []
    for v in vsm.all_vs():
        item = {"vs": v["name"], "code": v.get("code"), "team_leads": [_display(p) for p in v.get("pms", [])],
                "projects": v.get("projects"), "channel": v.get("channel"), "aliases": v.get("aliases")}
        if idx:
            try:
                item["jira_sprint_" + cur["code"]] = [s["name"] for s in idx.for_vs(v, cur["code"])] or "không thấy"
            except Exception as e:
                item["jira_sprint_error"] = str(e)
        out.append(item)
    return out


def prep_vs_update(args: dict) -> tuple[dict, dict]:
    import value_streams as vsm
    name = (args.get("vs") or "").strip()
    if not name:
        raise ResolveError({"error": "Chưa rõ VS nào.", "value_streams": [v["name"] for v in vsm.all_vs()]})
    cur = vsm.get(name)
    ch = {"vs": cur["name"] if cur else name, "create": cur is None, "delete": bool(args.get("delete")),
          "add_pms": [resolve_user(x) for x in _as_list(args.get("add_pms"))],
          "remove_pms": [resolve_user(x) for x in _as_list(args.get("remove_pms"))],
          "code": (args.get("code") or "").strip() or None,
          "add_aliases": _as_list(args.get("add_aliases")),
          "add_projects": [resolve_project(x) for x in _as_list(args.get("add_projects"))],
          "remove_projects": [_resolve_for_remove(x, (cur or {}).get("projects", [])) for x in _as_list(args.get("remove_projects"))],
          "sprint_match": _as_list(args.get("sprint_match")),
          "channel": _channel_ref(args.get("channel")), "via": args.get("via")}
    if cur is None and (ch["delete"] or (not ch["add_pms"] and not ch["code"] and not ch["add_projects"])):
        raise ResolveError({"error": f"Không thấy VS '{name}'. Tạo mới cần ít nhất Team Lead, mã hoặc project.",
                            "value_streams": [v["name"] for v in vsm.all_vs()]})
    show = {"VS": ch["vs"] + (" (tạo mới)" if ch["create"] else "")}
    if ch["delete"]:
        show["Thao tác"] = "XOÁ VS khỏi danh bạ local"
    for k, lbl, f in (("add_pms", "Thêm Team Lead", _names), ("remove_pms", "Bỏ Team Lead", _names), ("code", "Mã VS", str),
                      ("add_aliases", "Tên gọi khác", ", ".join), ("add_projects", "Project", ", ".join),
                      ("remove_projects", "Bỏ project", ", ".join),
                      ("sprint_match", "Nhận diện sprint Jira theo", ", ".join), ("channel", "Kênh Mattermost", str)):
        if ch[k]:
            show[lbl] = f(ch[k])
    show["Lưu vào"] = "directory.json (local)"
    return {"_change": ch}, _warn(show, roles.check_manage("vs"))


def apply_vs(_change: dict) -> dict:
    import value_streams as vsm
    c = _change

    def change(d):
        v = directory.manual_entry(d["value_streams"], lambda x: x.get("name", "").lower() == c["vs"].lower(),
                                   {"name": c["vs"]})
        if c["delete"]:
            d["value_streams"].remove(v)
            return
        v["pms"] = sorted((set(v.get("pms", [])) | set(c["add_pms"])) - set(c["remove_pms"]))
        for k, add in (("aliases", c["add_aliases"]), ("projects", c["add_projects"]), ("sprint_match", c["sprint_match"])):
            if add:
                v[k] = sorted(set(v.get(k, [])) | set(add))
        if c.get("remove_projects"):
            v["projects"] = [p for p in v.get("projects", []) if p.upper() not in {x.upper() for x in c["remove_projects"]}]
        for k in ("code", "channel"):
            if c[k]:
                v[k] = c[k]
    directory.update_manual(change)
    v = vsm.get(c["vs"])
    return {"saved": "directory.json", "vs": v and {**{k: v.get(k) for k in ("name", "code", "projects", "channel")},
                                                   "team_leads": v.get("pms")},
            **({} if v else {"deleted": c["vs"]})}


def schedule_list() -> list[dict]:
    import scheduler
    return [{"id": r["id"], "name": r.get("name"), "enabled": r.get("enabled", True), "mô tả": scheduler.describe(r),
             "lần chạy tới": scheduler.next_runs(r), "lần chạy gần nhất": [
                 {k: x.get(k) for k in ("key", "at", "sent", "error", "notes", "fallback") if x.get(k)}
                 for x in scheduler.last_runs(r["id"], 2)]} for r in scheduler.rules()]


def _rule_from_args(args: dict, base: dict | None = None) -> dict:
    r = dict(base or {})
    ev = (args.get("event") or r.get("event") or "sprint_end").lower()
    if ev not in ("sprint_end", "sprint_start", "daily"):
        raise ResolveError({"error": "event phải là sprint_end, sprint_start hoặc daily"})
    act = (args.get("action") or r.get("action") or "").lower()
    if act not in ("vs_remaining", "remind_close", "message"):
        raise ResolveError({"error": "action phải là vs_remaining, remind_close hoặc message"})
    r.update(event=ev, action=act, time=notes._check_time(args.get("time") or r.get("time") or "09:00"),
             offset=int(args["offset_days"]) if args.get("offset_days") not in (None, "") else int(r.get("offset", 0)))
    if args.get("vs") not in (None, "", []):
        names = _as_list(args["vs"])
        if any(str(x).lower() in ("all", "tất cả", "tat ca", "mọi vs") for x in names):
            r["vs"] = "all"
        else:
            import value_streams as vsm
            miss = [x for x in names if not vsm.get(x)]
            if miss:
                raise ResolveError({"error": f"Không thấy VS: {', '.join(miss)}", "value_streams": [v["name"] for v in vsm.all_vs()]})
            r["vs"] = [vsm.get(x)["name"] for x in names]
    r.setdefault("vs", "all")
    if args.get("people"):
        r["people"] = [resolve_user(x) for x in _as_list(args["people"])]
    for k in ("channel", "message", "name", "via"):
        if args.get(k):
            r[k] = _channel_ref(args[k]) if k == "channel" else args[k]
    if act == "message" and not r.get("message"):
        raise ResolveError({"error": "action=message cần nội dung (message)."})
    r.setdefault("enabled", True)
    return r


def prep_schedule_add(args: dict) -> tuple[dict, dict]:
    import scheduler
    import sprint_calendar as cal
    r = _rule_from_args(args)
    r["id"] = scheduler.new_id(scheduler.rules())
    r.setdefault("name", ACTION_NAMES.get(r["action"], r["action"]))
    show = {"Quy tắc": f"{r['id']} — {r['name']}", "Khi nào": scheduler.describe(r),
            "Lần chạy tới": ", ".join(scheduler.next_runs(r, n=3)) or "chưa có (lịch sprint trống?)"}
    w = roles.check_manage("schedule")
    if r["event"] != "daily" and not cal.sprints():
        w.append("Lịch sprint đang trống: đồng bộ từ Confluence hoặc nhập lịch trước")
    if not notify.enabled():
        w.append("Mattermost đang tắt: tin sẽ chỉ hiện trong Nhắc nhở hôm nay của bạn")
    return {"rule": r}, _warn(show, w)


ACTION_NAMES = {"vs_remaining": "Tổng hợp việc còn lại của VS", "remind_close": "Nhắc Team Lead đóng sprint", "message": "Tin nhắn định kỳ"}


def apply_schedule_add(rule: dict) -> dict:
    import scheduler
    rs = scheduler.rules()
    rs.append(rule)
    scheduler.save_rules(rs)
    return {"saved": "schedules.json", "rule": rule["id"], "next": scheduler.next_runs(rule, n=3)}


def prep_schedule_update(args: dict) -> tuple[dict, dict]:
    import scheduler
    rid = str(args.get("id") or "").strip()
    cur = next((r for r in scheduler.rules() if r["id"] == rid), None)
    if not cur:
        raise ResolveError({"error": f"Không có quy tắc '{rid}'", "rules": [f"{r['id']}: {scheduler.describe(r)}" for r in scheduler.rules()]})
    if args.get("delete"):
        return {"rid": rid, "rule": None}, _warn({"Quy tắc": rid, "Thao tác": "XOÁ"}, roles.check_manage("schedule"))
    r = _rule_from_args({k: v for k, v in args.items() if k not in ("id", "enabled", "delete")}, cur)
    if args.get("enabled") is not None:
        r["enabled"] = bool(args["enabled"])
    show = {"Quy tắc": rid, "Trước": scheduler.describe(cur) + ("" if cur.get("enabled", True) else " [tắt]"),
            "Sau": scheduler.describe(r) + ("" if r.get("enabled", True) else " [tắt]"),
            "Lần chạy tới": ", ".join(scheduler.next_runs(r, n=2)) if r.get("enabled", True) else "—"}
    return {"rid": rid, "rule": r}, _warn(show, roles.check_manage("schedule"))


def apply_schedule_update(rid: str, rule: dict | None) -> dict:
    import scheduler
    rs = [x for x in scheduler.rules() if x["id"] != rid] + ([rule] if rule else [])
    scheduler.save_rules(sorted(rs, key=lambda x: int(x["id"][1:]) if x["id"][1:].isdigit() else 0))
    return {"saved": "schedules.json", **({"rule": rule["id"]} if rule else {"deleted": rid})}


def schedule_preview(id: str, sprint: str | None = None) -> dict:
    """Xem trước tin sẽ gửi của một quy tắc (không gửi). sprint: mã '2.3', mặc định sprint hiện tại / sắp tới."""
    import scheduler
    import sprint_calendar as cal
    r = next((x for x in scheduler.rules() if x["id"] == str(id)), None)
    if not r:
        raise ResolveError({"error": f"Không có quy tắc '{id}'"})
    sp = cal.by_code(sprint) if sprint else (cal.current() or cal.upcoming())
    b = scheduler.build(r, sp)
    return {"rule": scheduler.describe(r), "sprint": sp and sp["name"], "notes": b["notes"],
            "messages": [{"to": _display(m["to"]) if m.get("to") else "~" + m["channel"], "text": m["text"]}
                         for m in b["plan"]["dms"] + b["plan"]["posts"]][:10]}


def prep_schedule_send(args: dict) -> tuple[dict, dict]:
    pv = schedule_preview(args["id"], args.get("sprint"))
    if not pv["messages"]:
        raise NoChange({"message": "Không có tin nào để gửi. " + "; ".join(pv["notes"])})
    import scheduler
    import sprint_calendar as cal
    r = next(x for x in scheduler.rules() if x["id"] == str(args["id"]))
    sp = cal.by_code(args["sprint"]) if args.get("sprint") else (cal.current() or cal.upcoming())
    show = {"Quy tắc": pv["rule"], "Sprint": pv["sprint"] or "—",
            "Gửi tới": ", ".join(m["to"] for m in pv["messages"]), "Nội dung (tin đầu)": pv["messages"][0]["text"][:700]}
    return {"plan": scheduler.build(r, sp)["plan"], "title": r.get("name") or r["id"]}, _warn(show, roles.check_manage("schedule"))


def apply_schedule_send(plan: dict, title: str) -> dict:
    import scheduler
    return scheduler.deliver(plan, title)


def ui_settings(show_monitor: str) -> dict:
    """Bật / tắt tab Giám sát trên web (lưu vào .env, áp dụng ngay)."""
    v = str(show_monitor).strip().lower()
    val = "true" if v in ("true", "1", "on", "show", "hiện", "hien", "bật", "bat", "yes") else \
          "false" if v in ("false", "0", "off", "hide", "ẩn", "an", "tắt", "tat", "no") else \
          "" if v in ("auto", "mặc định", "mac dinh", "default", "") else None
    if val is None:
        raise ResolveError({"error": "show_monitor phải là true / false / auto"})
    config.save_env("UI_SHOW_MONITOR", val)
    return {"saved": ".env", "UI_SHOW_MONITOR": val or "(theo vai trò)", "tab_giam_sat": "hiện" if roles.show_monitor_tab() else "ẩn",
            "note": "Giao diện web cập nhật ngay, không cần tải lại trang"}


# ======================= Nhiệm vụ quan trọng (important.json) =======================
_KEY_RX = re.compile(r"^[A-Z][A-Z0-9_]+-\d+$")


def _imp_item(it: dict) -> dict:
    out = {"id": it["id"], "nhiệm_vụ": important.fmt(it), "nguồn": important.source(it)["label"],
           "hạn": important.DUE_STATES[important.due_state(it)]}
    if important.comment_text(it):
        out["comment_mới_nhất"] = important.comment_text(it, 300)
    if important.is_done(it):
        out["đã_xong"] = True
    return out


def important_list(only_open: bool = False, due=None, sort: str | None = None) -> dict:
    d = important.data()
    items = important.select(d["items"], _as_list(due), sort, only_open)
    return {"count": len(items), "items": [_imp_item(it) for it in items[:100]],
            "rules": [{"id": r["id"], "name": r.get("name"), "mô_tả": important.describe(r), "bật": r.get("enabled", True),
                       "lần_chạy_gần_nhất": r.get("last_run"), "số_việc": r.get("last_count"),
                       **({"việc_đã_bỏ_không_tự_thêm": d["excluded"][r["id"]]} if d["excluded"].get(r["id"]) else {}),
                       **({"lỗi": r["last_error"]} if r.get("last_error") else {})} for r in d["rules"]],
            "refreshed_at": d.get("refreshed_at"), "tab": "Nhiệm vụ quan trọng (giao diện web)"}


def important_add(issues=None, text: str | None = None, jql: str | None = None, note: str | None = None,
                  max_items: int = 30, remind_at: str | None = None, repeat: str | None = None,
                  every_minutes=None) -> dict:
    keys = [str(k).strip().upper() for k in _as_list(issues) if str(k).strip()]
    bad = [k for k in keys if not _KEY_RX.match(k)]
    if bad:
        raise ResolveError({"error": f"Mã issue không hợp lệ: {', '.join(bad)} (cần dạng ABC-123)"})
    if not keys and not jql and not text:
        raise ResolveError({"error": "Cần mã issue (issues), câu JQL (jql) hoặc nội dung việc (text)"})
    found, missing = [], []
    for k in keys:
        try:
            found.append(jira.get_issue(k))
        except Exception as e:
            missing.append(f"{k}: {e}")
    if jql:
        found += jira.search(jql, int(max_items or 30), with_comment=True)
    out = {"saved": "important.json"}
    if found:
        added, existed = important.add_issues(found, note)
        out.update({"added": added, **({"already": existed} if existed else {})})
    if text:
        it = important.add_text(text, note)
        if remind_at or repeat:
            it = important.set_remind(it["id"], remind_at, None, repeat or "none", every_minutes)
        out["added_text"] = important.fmt(it)
    elif (remind_at or repeat) and len(keys) == 1 and out.get("added") is not None:
        it = next(x for x in important.data()["items"] if x.get("key") == keys[0])
        out["remind"] = important.fmt(important.set_remind(it["id"], remind_at, None, repeat or "none", every_minutes))
    if (remind_at or repeat) and important.notify_hint():
        out["note"] = important.notify_hint()
    if missing:
        out["not_found"] = missing
    return out


def important_remove(ids=None, issues=None, done: bool = False) -> dict:
    nums = [int(str(i).lstrip("#")) for i in _as_list(ids) if str(i).strip()]
    keys = [str(k).strip().upper() for k in _as_list(issues) if str(k).strip()]
    if not nums and not keys and not done:
        raise ResolveError({"error": "Cần số # hoặc mã issue cần bỏ (hoặc done=true để bỏ mọi việc đã xong)"})
    gone = important.remove(nums, keys, done_only=bool(done))
    if not gone:
        raise NoChange({"message": "Không có nhiệm vụ nào khớp để bỏ"})
    return {"saved": "important.json", "removed": gone,
            "note": "Các quy tắc tự cập nhật đang có sẽ không thêm lại những việc này (thêm lại: important_watch(id, restore_removed=true) "
                    "hoặc thêm tay; xoá quy tắc thì hết chặn)"}


def important_remind(id=None, issue: str | None = None, remind_at: str | None = None, repeat: str | None = None,
                     every_minutes=None, enabled=None, off: bool = False) -> dict:
    """Đặt / đổi / tắt / bỏ lịch nhắc cho một nhiệm vụ quan trọng có sẵn (theo # hoặc mã issue)."""
    items = important.data()["items"]
    it = None
    if id not in (None, ""):
        it = next((x for x in items if x["id"] == int(str(id).lstrip("#"))), None)
    elif issue:
        it = next((x for x in items if x.get("key") == str(issue).strip().upper()), None)
    if not it:
        raise ResolveError({"error": f"Không có nhiệm vụ {id or issue} trong danh sách quan trọng",
                            "items": [important.fmt(x) for x in items[:30]]})
    if off or enabled is not None:
        it = important.update_remind(it["id"], enabled=enabled, off=off)
    else:
        it = important.set_remind(it["id"], remind_at, None, repeat or "none", every_minutes)
    return {"saved": "important.json", "item": important.fmt(it),
            **({"note": important.notify_hint()} if important.notify_hint() and not off else {})}


def _projects_of(query: str) -> tuple[list[str], str]:
    """Tên project hoặc value stream -> (mã project, mô tả). 'VS Payment' / 'value stream X' tra VS trước;
    còn lại tra project trước, không thấy mới thử VS."""
    import value_streams as vsm
    bare = re.sub(r"^\s*(value\s*stream|vs)\s+", "", query, flags=re.I)
    v = vsm.get(bare) if bare != query else None
    if not v:
        try:
            k = resolve_project(query)
            return [k], f"project {k}"
        except ResolveError as e:
            v = vsm.get(query) or vsm.get(bare)
            if e.payload.get("missing_project") and not v:
                raise
            if not v or not v.get("projects"):
                # gợi ý cả project lẫn value stream gần giống để người dùng bấm chọn
                cands = [c for c in (e.payload.get("candidates") or []) if isinstance(c, dict)][:6]
                vs_ranked = sorted(((x, directory._score(bare, [x["name"], x.get("code") or "", *x.get("aliases", [])], set()))
                                    for x in vsm.all_vs() if x.get("projects")), key=lambda t: -t[1])
                cands += [{"key": "VS " + x["name"], "name": f"value stream ({', '.join(x['projects'])})", "score": round(sc, 2)}
                          for x, sc in vs_ranked[:3] if sc >= 0.3]
                raise ResolveError({"error": f"Không chắc '{query}' là project hay value stream nào. Chọn một trong các gợi ý.",
                                    "candidates": cands or e.payload.get("candidates")}) from None
    if not v.get("projects"):
        raise ResolveError({"error": f"VS {v['name']} chưa khai báo project (vs_update add_projects)"})
    keys = []
    for k in v["projects"]:                 # project khai báo trong VS phải có thật trên Jira
        try:
            keys.append(check_project_key(k))
        except ResolveError as e:
            e.payload["error"] = f"Value stream '{v['name']}' khai báo project '{k}' nhưng " + e.payload["error"][0].lower() + e.payload["error"][1:]
            raise
    v = {**v, "projects": keys}
    return v["projects"], f"VS {v['name']}" + (f" ({', '.join(v['projects'])})" if len(v["projects"]) > 1 or v["projects"][0] != v["name"] else "")


# ---------- điều kiện quy tắc: tiếng Việt tự nhiên (gần đúng) -> JQL ----------
_JQL_LIKE = re.compile(r"(!=|<=|>=|[=~<>]|\b(in|is|was|not)\s*\(|\bis\s+(not\s+)?empty\b|\border\s+by\b|\b(and|or)\b\s+\w+\s*(=|~|in\b))", re.I)

# (mẫu trên chuỗi đã bỏ dấu, JQL, nhãn hiển thị). Mẫu dài / cụ thể đặt trước.
_COND_RULES = [
    (r"(uu tien )?(cao nhat|khan cap|khan|highest|blocker|critical)", "priority = Highest", "ưu tiên cao nhất"),
    (r"(uu tien )?(rat )?cao|high|gap|quan trong", "priority in (Highest, High)", "ưu tiên cao"),
    (r"(uu tien )?(trung binh|binh thuong|medium|normal)", "priority = Medium", "ưu tiên trung bình"),
    (r"(uu tien )?(thap|low|lowest)", "priority in (Low, Lowest)", "ưu tiên thấp"),
    (r"(da )?(qua han|tre han|tre hen|overdue|het han)", "duedate < startOfDay()", "quá hạn"),
    (r"(sap|gan) (den |toi )?han|den han tuan nay|trong tuan|tuan nay", "duedate >= startOfDay() AND duedate <= endOfDay(7d)", "đến hạn trong 7 ngày tới"),
    (r"den han hom nay|han hom nay|hom nay", "duedate >= startOfDay() AND duedate <= endOfDay()", "đến hạn hôm nay"),
    (r"(khong|chua) co han|khong han", "duedate is EMPTY", "không có hạn"),
    (r"co han", "duedate is not EMPTY", "có hạn"),
    (r"chua (duoc )?giao|chua co nguoi( lam)?|khong ai lam|unassigned", "assignee is EMPTY", "chưa giao người làm"),
    (r"da (duoc )?giao|co nguoi lam", "assignee is not EMPTY", "đã giao người làm"),
    (r"(cua|giao cho) (toi|minh|em)|viec cua toi|cua toi", "assignee = currentUser()", "việc của tôi"),
    (r"dang (lam|xu ly|thuc hien|lam do)|in progress|doing", 'statusCategory = "In Progress"', "đang làm"),
    (r"chua (lam|bat dau)|to do|todo|moi tao|open", 'statusCategory = "To Do"', "chưa làm"),
    (r"bug|loi|defect", "issuetype = Bug", "loại Bug"),
    (r"story|user story|tinh nang", "issuetype = Story", "loại Story"),
    (r"epic", "issuetype = Epic", "loại Epic"),
    (r"sub ?task|viec con", "issuetype in subTaskIssueTypes()", "việc con"),
    (r"task|cong viec", "issuetype = Task", "loại Task"),
    (r"sprint (hien tai|nay|dang chay)|trong sprint", "sprint in openSprints()", "trong sprint đang chạy"),
    (r"(khong|chua) (thuoc|co|vao) sprint|backlog", "sprint is EMPTY", "chưa vào sprint (backlog)"),
]


# ---------- khớp cụm điều kiện với giá trị THẬT trên Jira (loại issue, trạng thái, component, trường tuỳ chỉnh...) ----------
_VAL_FILLER = {"nhiem", "vu", "cac", "nhung", "viec", "cong", "do", "duoc", "boi", "cua", "tu", "la", "co", "trong", "thuoc",
               "du", "an", "project", "issue", "dang", "ve", "voi", "cho", "nao", "hang", "moi"}
_KIND_WORDS = {"loai": "loại", "kieu": "loại", "issuetype": "loại", "type": "loại", "trang thai": "trạng thái", "status": "trạng thái",
               "component": "component", "thanh phan": "component", "san pham": "component", "phien ban": "phiên bản",
               "version": "phiên bản", "release": "phiên bản", "uu tien": "ưu tiên", "priority": "ưu tiên"}


def _tok_hit(t: str, c: str) -> bool:
    return t == c or (len(t) >= 3 and c.startswith(t)) or (len(c) >= 3 and t.startswith(c))


def _match_jira_value(raw: str, projects: list[str] | None) -> tuple[str, str] | None:
    """Cụm tự nhiên (vd 'nhiệm vụ BGĐ Viện giao') -> (JQL, nhãn) theo danh mục giá trị thật của project trên Jira.
    Ghi rõ 'loại: X' / 'trạng thái: X' / '<tên trường>: X' thì khớp đúng loại đó. Nhiều giá trị khớp ngang nhau ->
    ResolveError kèm options để người dùng chọn. Không khớp gì -> None."""
    try:
        cands = jira.jql_values(projects)
    except Exception:
        return None
    if not cands:
        return None
    kind = None
    text = raw.strip()
    m = re.match(r"\s*([^:]{2,60}):\s*(.+)$", text)
    if m:                                       # dạng 'loại: Phiếu giao việc từ BGĐ Viện'
        kq = _norm(m.group(1))
        kind = _KIND_WORDS.get(kq) or next((c["kind"] for c in cands if _norm(c["kind"]) == kq), None)
        if kind:
            text = m.group(2).strip()
            exact = [c for c in cands if c["kind"] == kind and _norm(c["value"]) == _norm(text)]
            if exact:
                return exact[0]["jql"], f'{kind} "{exact[0]["value"]}"'
    q = _norm(text)
    if not kind:
        for w, k in sorted(_KIND_WORDS.items(), key=lambda x: -len(x[0])):
            if re.match(rf"{w}\b", q):
                kind, q = k, q[len(w):].strip()
                break
    words = q.split()
    qt = [w for w in words if w not in _VAL_FILLER] or words
    if not qt:
        return None
    scored = []
    for c in cands:
        if kind and c["kind"] != kind:
            continue
        ct = _norm(c["value"]).split()
        if not ct:
            continue
        hit_q = sum(1 for t in qt if any(_tok_hit(t, x) for x in ct))
        hit_c = sum(1 for x in ct if any(_tok_hit(t, x) for t in qt))
        cov = hit_q / len(qt)
        if _norm(c["value"]) == q:
            cov = 1.2                            # trùng tên hoàn toàn
        scored.append((cov + 0.15 * hit_c / len(ct), cov, c))
    scored.sort(key=lambda x: -x[0])
    good = [s for s in scored if s[1] >= 0.75]
    if not good:
        return None
    if len(good) > 1 and good[0][0] - good[1][0] < 0.05:
        opts = [{"kind": c["kind"], "value": c["value"], "pick": f"{c['kind']}: {c['value']}"} for _, _, c in good[:6]]
        raise ResolveError({"error": f'"{raw.strip()}" khớp nhiều giá trị trên Jira, hãy chọn một: '
                                     + "; ".join(f'{o["kind"]} "{o["value"]}"' for o in opts),
                            "options": opts, "phrase": raw.strip()})
    c = good[0][2]
    return c["jql"], f'{c["kind"]} "{c["value"]}"'


def _condition_jql(text: str | None, projects: list[str] | None = None) -> tuple[str | None, list[str]]:
    """Đổi điều kiện gõ tự nhiên (vd 'ưu tiên cao, quá hạn, của Lan, sprint hiện tại') thành JQL.
    Câu đã là JQL thì giữ nguyên. Trả (jql | None, [nhãn đã hiểu]). Cụm không hiểu -> ResolveError kèm gợi ý."""
    text = (text or "").strip()
    if not text:
        return None, []
    if _JQL_LIKE.search(text):
        return text, [f"JQL: {text}"]
    parts, labels, unknown = [], [], []
    for raw in re.split(r"\s*(?:,|;|\+|\n|\bvà\b|\bva\b|\band\b|\bvoi\b|\bvới\b)\s*", text, flags=re.I):
        q = _norm(raw)
        if not q:
            continue
        m = re.fullmatch(r"(?:trong|den han trong|han trong|sap den han trong) (\d+) ngay(?: toi)?", q)
        if m:
            parts.append(f"duedate >= startOfDay() AND duedate <= endOfDay({int(m.group(1))}d)")
            labels.append(f"đến hạn trong {m.group(1)} ngày tới")
            continue
        m = re.fullmatch(r"(?:cap nhat|thay doi|sua) (?:trong )?(\d+) ngay(?: qua| gan day)?", q)
        if m:
            parts.append(f"updated >= -{int(m.group(1))}d")
            labels.append(f"cập nhật trong {m.group(1)} ngày qua")
            continue
        m = re.match(r"(?:nhan|label|gan nhan) (.+)$", q)
        if m:
            lab = raw.strip().split(None, 1)[-1].replace('"', "")
            parts.append(f'labels = "{lab}"')
            labels.append(f"nhãn {lab}")
            continue
        m = re.match(r"(?:co chu|co tu|tu khoa|tieu de|chua tu|noi dung) (.+)$", q)
        if m:
            kw = raw.strip().split(None, 2)[-1].strip(' "\'')
            parts.append(f'text ~ "{kw}"')
            labels.append(f'có chữ "{kw}"')
            continue
        m = re.match(r"(?:cua|nguoi lam|giao cho|assignee|do) (.+)$", q)
        if m and not re.fullmatch(r"(toi|minh|em)", m.group(1)):
            who = raw.strip().split(None, 2 if q.startswith(("nguoi lam", "giao cho")) else 1)[-1]
            try:
                u = resolve_user(who)      # tên gần đúng / biệt danh
            except ResolveError as e:
                alt = _match_jira_value(raw, projects)    # 'do BGĐ Viện giao', 'của phòng KH' -> có thể là loại / trường Jira
                if alt:
                    parts.append(alt[0])
                    labels.append(alt[1])
                    continue
                names = [f"{c.get('display_name') or c['username']} ({c['username']})" for c in (e.payload.get("candidates") or [])
                         if isinstance(c, dict) and c.get("username")][:5]
                raise ResolveError({"error": f"Không chắc '{who}' là ai trong danh bạ" + (": có phải " + ", ".join(names) + "?" if names else
                                                 " (không có ai gần giống). Ghi username Jira, vd: của lanbt"),
                                    "understood": labels, "people": names}) from None
            parts.append(f'assignee = "{u}"')
            labels.append(f"người làm {_display(u)}")
            continue
        hit = None if ":" in raw else next(((j, lb) for pat, j, lb in _COND_RULES if re.fullmatch(pat, q)), None)
        if not hit:                     # không có trong mẫu sẵn -> tra giá trị thật của project trên Jira
            try:
                hit = _match_jira_value(raw, projects)
            except ResolveError as e:
                e.payload["understood"] = labels
                raise
        if hit:
            parts.append(hit[0] if " AND " not in hit[0] else f"({hit[0]})")
            labels.append(hit[1])
        else:
            unknown.append(raw.strip())
    if unknown:
        raise ResolveError({"error": "Chưa hiểu điều kiện: " + ", ".join(f'"{u}"' for u in unknown)
                                     + (" (không khớp loại issue, trạng thái, component, phiên bản hay trường nào của project "
                                        + ", ".join(projects) + ")" if projects else "") + ". Viết ngắn, cách nhau bằng dấu phẩy, vd: "
                                     "ưu tiên cao, quá hạn, sắp đến hạn, trong 3 ngày, chưa giao, của Lan, đang làm, bug, sprint hiện tại, "
                                     "nhãn thanh-toan, có chữ VNPay — hoặc viết JQL.",
                            "understood": labels})
    return (" AND ".join(parts) or None), labels


def _watch_detail(project=None, product=None, jql=None, only_open=True) -> dict:
    """Ghép JQL của quy tắc: project / value stream / sản phẩm (gõ gần đúng) + điều kiện (tiếng Việt tự nhiên hoặc JQL).
    Trả {jql, scope (mô tả phạm vi), cond (các điều kiện đã hiểu)}."""
    parts, scope, order, keys = [], [], "", None
    if product:
        p = resolve_product(product, project)
        parts.append(f"({product_jql(p)})")
        scope.append(f"sản phẩm {p.get('name')}")
        keys = [p["project"]] if p.get("project") else None
    elif project:
        keys, label = _projects_of(project)
        scope.append(label)
        parts.append(f'project = "{keys[0]}"' if len(keys) == 1 else
                     "project in (" + ", ".join(f'"{k}"' for k in keys) + ")")
    cond_jql, cond_labels = _condition_jql(jql, keys)       # cụm lạ -> tra giá trị thật của các project này
    if cond_jql:
        m = re.search(r"\border\s+by\b", cond_jql, re.I)
        if m:
            cond_jql, order = cond_jql[:m.start()].strip(), cond_jql[m.start():].strip()
    if cond_jql:
        parts.append(f"({cond_jql})")
    if not parts:
        raise ResolveError({"error": "Cần project / value stream, sản phẩm hoặc điều kiện để biết lấy việc nào"})
    if only_open and not re.search(r"status(category)?\s*(!=|=|not\s+in|in)", cond_jql or "", re.I):
        parts.append("statusCategory != Done")
        cond_labels = cond_labels + ["chưa xong"]
    return {"jql": " AND ".join(parts) + " " + (order or "ORDER BY priority DESC, duedate ASC"),
            "scope": ", ".join(scope), "cond": cond_labels}


def _watch_jql(project=None, product=None, jql=None, only_open=True) -> tuple[str, str]:
    d = _watch_detail(project, product, jql, only_open)
    return d["jql"], " · ".join(x for x in [d["scope"]] + [c for c in d["cond"] if not c.startswith("JQL:")] if x)


def important_watch_preview(project=None, jql=None, only_open: bool = True, product=None) -> dict:
    """Xem trước quy tắc (không lưu): hiểu điều kiện thế nào, JQL, số việc khớp và vài mã issue."""
    d = _watch_detail(project, product, jql, only_open)
    try:
        sample = jira.search(d["jql"], 8)
    except Exception as e:
        raise ResolveError({"error": f"Jira không chạy được JQL '{d['jql']}': {e}", "understood": d["cond"]}) from None
    return {**d, "count": getattr(jira, "last_total", len(sample)),
            "sample": [{"key": i["key"], "summary": i.get("summary"), "status": i.get("status")} for i in sample]}


def important_watch(id: str | None = None, project: str | None = None, product: str | None = None,
                    jql: str | None = None, interval_minutes=None, max_items=None, name: str | None = None,
                    only_open: bool = True, enabled=None, delete: bool = False, restore_removed: bool = False) -> dict:
    if id and delete:
        return {"saved": "important.json", **important.delete_rule(id)}
    if id and restore_removed:          # bỏ chặn các việc người dùng đã bỏ, chạy lại để thêm lại nếu còn khớp
        back = important.restore_excluded(id)
        res = important.run_rule(important.get_rule(id), jira)
        return {"saved": "important.json", "restored": back, **res}
    if id:
        r = important.get_rule(id)
        new_jql, scope = (_watch_jql(project, product, jql, only_open) if (project or product or jql) else (None, None))
        if new_jql:   # thử JQL mới trước khi lưu
            jira.search(new_jql, 1)
        r = important.update_rule(r["id"], jql=new_jql, scope=scope or None, interval=interval_minutes, max=max_items,
                                  name=name, enabled=enabled)
        res = important.run_rule(r, jira) if r.get("enabled", True) and (new_jql or enabled) else {}
        return {"saved": "important.json", "rule": important.describe(r), "enabled": r.get("enabled", True), **res}
    full, scope = _watch_jql(project, product, jql, only_open)
    try:
        jira.search(full, 1)         # JQL sai thì báo ngay, không lưu quy tắc
    except Exception as e:
        raise ResolveError({"error": f"Jira không chạy được JQL '{full}': {e}"}) from None
    r = important.add_rule(full, interval_minutes or 10, max_items or 50, name, scope or None)
    res = important.run_rule(r, jira)
    return {"saved": "important.json", "id": r["id"], "rule": important.describe(r), **res,
            "note": "Tự chạy khi giao diện web đang mở; xem ở tab Nhiệm vụ quan trọng"}


def important_refresh(id: str | None = None) -> dict:
    if id:
        return important.run_rule(important.get_rule(id), jira)
    out = [important.run_rule(r, jira) for r in important.rules() if r.get("enabled", True)]
    return {"rules": out, **important.refresh(jira)}


# ======================= In / xuất PDF từ chat (exports/) =======================
_GROUPS = {"assignee": "Người làm", "status": "Trạng thái", "priority": "Ưu tiên", "project": "Project", "sprint": "Sprint",
           "type": "Loại"}


def _report_jql(project=None, product=None, team=None, assignee=None, sprint=None, jql=None, status="open") -> tuple[str, list[str]]:
    """Ghép JQL cho báo cáo + mô tả phạm vi để in ở đầu trang."""
    conds, scope = [], []
    if product:
        p = resolve_product(product, resolve_project(project) if project else None)
        conds.append(f"({product_jql(p)})")
        scope.append(f"sản phẩm {p.get('name')}")
    elif project:
        keys, label = _projects_of(project)
        scope.append(label)
        conds.append(f'project = "{keys[0]}"' if len(keys) == 1 else "project in (" + ", ".join(f'"{k}"' for k in keys) + ")")
    if team:
        t = directory.team(team)
        if not t:
            raise ResolveError({"error": f"Không thấy nhóm '{team}'", "teams": [x["name"] for x in directory.data["teams"]]})
        conds.append("assignee in (" + ", ".join(f'"{u}"' for u in t["members"]) + ")")
        scope.append(f"nhóm {t['name']}")
    for who in _as_list(assignee):
        u = resolve_user(who)
        conds.append(f'assignee = "{u}"')
        scope.append(f"người làm {_display(u)}")
    if sprint:
        sc = _sprint_jql(sprint, resolve_project(project) if project else None)
        if sc:
            conds.append(sc)
            scope.append(f"sprint {sprint}")
    order = ""
    if jql:      # điều kiện gõ tự nhiên / cụm khớp giá trị thật của project (vd 'BGĐ Viện giao') hoặc JQL
        pk = keys if project and not product else None
        jql, labels = _condition_jql(jql, pk)
        m = re.search(r"\border\s+by\b", jql or "", re.I)
        if m:
            jql, order = jql[:m.start()].strip(), jql[m.start():].strip()
        if jql:
            conds.append(f"({jql})")
            scope += [x if not x.startswith("JQL:") else "điều kiện: " + x[4:].strip() for x in labels]
    st = (status or "open").lower()
    if st == "open" and not re.search(r"status(category)?\s*(!=|=|not\s+in|in)", jql or "", re.I):
        conds.append("statusCategory != Done")
        scope.append("chưa xong")
    elif st == "done":
        conds.append("statusCategory = Done")
        scope.append("đã xong")
    if not conds or conds == ["statusCategory != Done"] or conds == ["statusCategory = Done"]:
        conds.insert(0, f"({roles.scope_jql(roles.profile()).split(' ORDER BY ')[0]})")
        scope.insert(0, f"phạm vi phụ trách ({roles.scope_text()})")
    return " AND ".join(conds) + " " + (order or "ORDER BY priority DESC, duedate ASC"), scope


def _group(rows: list[tuple], group_by: str | None) -> list[tuple[str | None, list]]:
    """rows: [(giá trị nhóm, hàng)] -> [(tiêu đề nhóm, [hàng])]; nhóm lớn trước."""
    if not group_by or group_by == "none":
        return [(None, [r for _, r in rows])]
    out: dict = {}
    for g, r in rows:
        out.setdefault(g or "(trống)", []).append(r)
    return sorted(out.items(), key=lambda kv: (kv[0] == "(trống)" or kv[0] == "(chưa giao)", -len(kv[1]), kv[0]))


def _who(u: str | None) -> str:
    if not u:
        return "(chưa giao)"
    m = directory.member(u)
    return m["display_name"] if m and m.get("display_name") else u


def _issue_group(i: dict, group_by: str | None) -> str | None:
    return {"assignee": lambda: _who(i.get("assignee")), "status": lambda: i.get("status"),
            "priority": lambda: i.get("priority"), "project": lambda: i["key"].split("-")[0],
            "sprint": lambda: (i.get("sprint") or {}).get("name") or "(không trong sprint)",
            "type": lambda: i.get("type")}.get(group_by or "", lambda: None)()


def _report_by() -> str:
    """Dòng 'người tạo' trên PDF: tên hiển thị · vai trò."""
    prof = roles.profile()
    return " · ".join(x for x in [prof.get("display_name") or prof.get("username"), prof.get("role_label")] if x)


def export_pdf(report: str = "issues", title: str | None = None, project: str | None = None, product: str | None = None,
               team: str | None = None, assignee=None, sprint: str | None = None, jql: str | None = None,
               status: str = "open", group_by: str | None = None, max_issues: int = 300,
               columns=None, rows=None, summary=None, note: str | None = None, due=None, sort: str | None = None) -> dict:
    """Tạo FILE PDF (tải tại /export/<id>.pdf). report: issues | monitor | important | sprint | table."""
    import exports
    kind = (report or "issues").lower()
    group_by = (group_by or "").lower() or None
    if group_by and group_by != "none" and group_by not in _GROUPS:
        raise ResolveError({"error": f"group_by phải là một trong: none, {', '.join(_GROUPS)}"})
    today = date.today().isoformat()
    r = {"by": _report_by(), "sections": []}
    gtitle = lambda g: (f"{_GROUPS[group_by]}: {g}" if g else None)

    if kind in ("issues", "monitor"):
        q, scope = _report_jql(project, product, team, assignee, sprint, jql, status)
        if kind == "issues":
            items, dropped, q = _search_tolerant(q, int(max_issues or 300))
            if dropped:
                note = " · ".join(x for x in [note, _dropped_note(dropped)] if x)
            total = getattr(jira, "last_total", len(items))
            cols = ["Mã", "Tiêu đề", "Loại", "Trạng thái", "Người làm", "Ưu tiên", "Hạn", "Sprint", "Cảnh báo"]
            data = []
            for i in items:
                fl = []
                if i.get("duedate") and i.get("status_category") != "done" and i["duedate"] < today:
                    fl.append("QUÁ HẠN")
                if not i.get("assignee") and i.get("status_category") != "done":
                    fl.append("CHƯA GIAO")
                data.append((_issue_group(i, group_by), [i["key"], i.get("summary"), i.get("type"), i.get("status"),
                             _who(i.get("assignee")), i.get("priority"), i.get("duedate") or "",
                             (i.get("sprint") or {}).get("name") or "", fl]))
            src = items
            r["source"] = f"Jira · JQL: {q}"
        else:
            m = monitor(jql=q, max_issues=int(max_issues or 300))
            src, total = m.get("issues", []), m.get("total", len(m.get("issues", [])))
            if m.get("note") and "Bỏ qua project" in m["note"]:
                note = " · ".join(x for x in [note, m["note"][m["note"].index("Bỏ qua project"):]] if x)
            cols = ["Mã", "Tiêu đề", "Người làm", "Trạng thái", "Hạn", "Commit", "PR", "Cảnh báo"]
            data = [(_issue_group(i, group_by), [i["key"], i.get("summary"), _who(i.get("assignee")), i.get("status"),
                     i.get("duedate") or "", (f"{i['commit_count']} · {i['days_since_last_commit']} ngày trước"
                                              if i.get("commit_count") and i.get("days_since_last_commit") is not None
                                              else str(i.get("commit_count") or 0)),
                     ", ".join(f"#{p['number']} {p['state']}" for p in i.get("pulls", [])), i.get("flags", [])])
                    for i in src]
            r["source"] = f"Jira + Gitea · JQL: {q}"
        cats = [i.get("status_category") for i in src] if kind == "issues" else []
        flagged = sum(1 for _, row in data if row[-1])
        r["summary"] = [["Tổng việc", total if total == len(src) else f"{len(src)}/{total}"]] + (
            [["Chưa làm", cats.count("new")], ["Đang làm", cats.count("indeterminate")], ["Đã xong", cats.count("done")]]
            if kind == "issues" else []) + [["Có cảnh báo", flagged],
                                            ["Quá hạn", sum(1 for _, row in data if any("QUÁ HẠN" in f for f in row[-1]))]]
        r["subtitle"] = "Phạm vi: " + ", ".join(scope)
        if total > len(src):
            r["note"] = f"Chỉ in {len(src)}/{total} việc; tăng max_issues hoặc thu hẹp phạm vi."
        r["title"] = title or ("Danh sách việc" if kind == "issues" else "Báo cáo giám sát") + (f" — {scope[0]}" if scope else "")
        for g, rs in _group(data, group_by):
            r["sections"].append({"heading": gtitle(g), "columns": cols, "rows": rs, "flags_col": len(cols) - 1, "key_col": 0})

    elif kind == "important":
        d = important.data()
        dues = [x for x in _as_list(due) if x in important.DUE_STATES]
        items = important.select(d["items"], dues, sort or ("assignee" if group_by == "assignee" else None), status == "open")
        cols = ["#", "Nhiệm vụ", "Người làm", "Trạng thái", "Hạn", "Nguồn", "Comment mới nhất", "Cảnh báo"]
        data = []
        for it in items:
            s = it.get("snap") or {}
            g = {"assignee": _who(s.get("assignee")) if it.get("key") else "(việc ngoài Jira)",
                 "status": s.get("status") or ("Xong" if it.get("done") else "Đang mở"),
                 "priority": s.get("priority"), "project": it["key"].split("-")[0] if it.get("key") else "(ngoài Jira)",
                 "sprint": (s.get("sprint") or {}).get("name") if isinstance(s.get("sprint"), dict) else None,
                 "type": s.get("type")}.get(group_by or "")
            task = (f"{it['key']} " if it.get("key") else "") + (s.get("summary") or it.get("text") or "")
            extra = [x for x in (it.get("note"), f"⏰ {important.describe_remind(it['remind'])}" if it.get("remind") else None) if x]
            data.append((g, [it["id"], task + ("\n" + " · ".join(extra) if extra else ""),
                             _who(s.get("assignee")) if it.get("key") else "", s.get("status") or ("Xong" if it.get("done") else "Đang mở"),
                             s.get("duedate") or "", important.source(it)["label"], important.comment_text(it, 400), important.flags(it)]))
        sub = ["Chỉ việc chưa xong" if status == "open" else "Gồm cả việc đã xong"]
        if dues:
            sub.append("Hạn: " + ", ".join(important.DUE_STATES[x] for x in dues))
        if sort in important.SORTS and sort != "added":
            sub.append("Sắp xếp: " + important.SORTS[sort][0].lower() + important.SORTS[sort][1:])
        states = [important.due_state(it) for it in items if not important.is_done(it)]
        r.update(title=title or "Nhiệm vụ quan trọng", subtitle=" · ".join(sub),
                 summary=[["Nhiệm vụ", len(items)], ["Quá hạn", states.count("overdue")],
                          [f"Sắp đến hạn (≤ {important.soon_days()} ngày)", states.count("soon")],
                          ["Chưa đến hạn", states.count("later")], ["Có cảnh báo", sum(1 for _, x in data if x[7])]],
                 source="Nhiệm vụ quan trọng" + (f" · dữ liệu Jira lúc {d['refreshed_at'][:16].replace('T', ' ')}" if d.get("refreshed_at") else ""))
        for g, rs in _group(data, group_by) if group_by and group_by != "none" else [(None, [x for _, x in data])]:
            r["sections"].append({"heading": gtitle(g), "columns": cols, "rows": rs, "flags_col": 7})

    elif kind == "sprint":
        sp = resolve_sprint(sprint or "hiện tại", project)
        if sp.get("backlog"):
            raise ResolveError({"error": "Backlog không phải sprint; dùng report=issues với sprint='backlog'."})
        items = jira.search(f"sprint = {sp['id']} ORDER BY status, priority DESC", 500)
        if status == "open":
            shown = [i for i in items if i.get("status_category") != "done"]
        else:
            shown = items
        cats = [i.get("status_category") or "new" for i in items]
        end = _parse_dt(sp.get("end"))
        cols = ["Mã", "Tiêu đề", "Trạng thái", "Người làm", "Ưu tiên", "Hạn", "Cảnh báo"]
        data = [(_issue_group(i, group_by or "assignee"),
                 [i["key"], i.get("summary"), i.get("status"), _who(i.get("assignee")), i.get("priority"), i.get("duedate") or "",
                  ["QUÁ HẠN"] if i.get("duedate") and i.get("status_category") != "done" and i["duedate"] < today else []])
                for i in shown]
        group_by = group_by or "assignee"
        r.update(title=title or f"Báo cáo sprint {sp.get('name')}",
                 subtitle=" · ".join(x for x in [sp.get("board_name"), f"{(sp.get('start') or '')[:10]} → {(sp.get('end') or '')[:10]}",
                                                 "chỉ việc chưa xong" if status == "open" else "mọi việc"] if x),
                 summary=[["Tổng việc", len(items)], ["Đã xong", cats.count("done")], ["Đang làm", cats.count("indeterminate")],
                          ["Chưa làm", cats.count("new")], ["% xong", f"{round(100 * cats.count('done') / len(items)) if items else 0}%"]]
                 + ([["Ngày còn lại", (end.date() - date.today()).days]] if end else []),
                 source=f"Jira · sprint id {sp['id']}")
        for g, rs in _group(data, group_by):
            r["sections"].append({"heading": gtitle(g), "columns": cols, "rows": rs, "flags_col": 6, "key_col": 0})

    elif kind == "table":
        cols = [str(c) for c in _as_list(columns)]
        if not cols or not rows:
            raise ResolveError({"error": "report=table cần columns và rows (mỗi hàng một chuỗi, các ô cách nhau bởi ' | ')"})
        body = [[c.strip() for c in str(x).split("|")] for x in _as_list(rows)]
        body = [(b + [""] * len(cols))[:len(cols)] for b in body]
        r.update(title=title or "Báo cáo", sections=[{"heading": None, "columns": cols, "rows": body}],
                 summary=[[str(x).split(":", 1)[0].strip(), str(x).split(":", 1)[1].strip()] for x in _as_list(summary) if ":" in str(x)],
                 source="Do trợ lý tổng hợp từ dữ liệu trong cuộc trò chuyện")
    else:
        raise ResolveError({"error": "report phải là issues / monitor / important / sprint / table"})
    if note:
        r["note"] = (r.get("note") + " · " if r.get("note") else "") + note
    rid = exports.save(r)
    count = sum(len(s["rows"]) for s in r["sections"])
    return {"download_url": exports.url(rid), "title": r["title"], "rows": count,
            "groups": len(r["sections"]) if group_by and group_by != "none" else None,
            "note": "File PDF đã tạo. Đưa link dạng [📄 Tải PDF](download_url) vào câu trả lời."}


# ======================= Bảng công cụ =======================
# write=True: thao tác thay đổi dữ liệu Jira -> hỏi xác nhận trước khi chạy
TOOLS = {
    "jira_search": {
        "fn": lambda jql, max_results=20: jira.search(jql, max_results),
        "write": False,
        "desc": "Tìm issue Jira bằng JQL. Ví dụ: 'project = ABC AND assignee = nam AND statusCategory != Done'.",
        "params": {"jql": ("string", "Câu JQL", True), "max_results": ("integer", "Số kết quả tối đa", False)},
    },
    "jira_get_issue": {
        "fn": lambda key: jira.get_issue(key), "write": False,
        "desc": "Xem chi tiết một issue (mô tả, bình luận gần nhất).",
        "params": {"key": ("string", "Mã issue, vd ABC-123", True)},
    },
    "my_profile": {
        "fn": my_profile, "write": False,
        "desc": "Thông tin người đang dùng: vai trò, nhóm, phạm vi project và thành viên phụ trách.", "params": {},
    },
    "team_update": {
        "fn": apply_team, "write": True, "prepare": prep_team_update, "refresh_prompt": True,
        "desc": "Cập nhật NHÓM trong danh bạ local (dùng khi Jira không có thông tin nhóm): tạo nhóm, đặt trưởng nhóm, "
                "thêm/bỏ thành viên, project, biệt danh, kênh Mattermost, đổi tên, xoá. Không ghi team = nhóm do người dùng "
                "làm trưởng nhóm (chưa có thì tạo mới, người dùng là trưởng nhóm). Vd 'nhóm tôi gồm Lan, Tuấn'.",
        "params": {"team": ("string", "Tên nhóm (bỏ trống = nhóm của tôi)", False),
                   "add_members": ("array", "Tên người cần thêm", False),
                   "remove_members": ("array", "Tên người cần bỏ", False),
                   "lead": ("string", "Trưởng nhóm (mặc định: người dùng khi tạo mới)", False),
                   "add_projects": ("array", "Project nhóm phụ trách", False),
                   "remove_projects": ("array", "Bỏ project", False),
                   "add_aliases": ("array", "Biệt danh của nhóm", False),
                   "channel": ("string", "Kênh Mattermost của nhóm", False),
                   "rename": ("string", "Tên mới", False), "delete": ("boolean", "Xoá nhóm", False)},
    },
    "project_manage": {
        "fn": apply_projects, "write": True, "prepare": prep_project_manage, "refresh_prompt": True,
        "desc": "Khai báo Team Lead QUẢN LÝ project trong danh bạ local (dùng khi Jira không có thông tin này). "
                "Vd 'tôi quản lý dự án bán hàng và nhân sự', 'tôi không quản lý HR nữa'. Ghi đè Project Lead của Jira.",
        "params": {"projects": ("array", "Tên / mã project", True),
                   "action": ("string", "add (mặc định) hoặc remove", False),
                   "manager": ("string", "Team Lead (mặc định: người dùng)", False)},
    },
    "member_update": {
        "fn": apply_member, "write": True, "prepare": prep_member_update, "refresh_prompt": True,
        "desc": "Cập nhật THÀNH VIÊN trong danh bạ local: vai trò (pm/lead/dev/auto), biệt danh, tài khoản Mattermost/Gitea. "
                "Vd 'gọi Nguyễn Văn Nam là Nam béo', 'tôi là trưởng nhóm'. KHÔNG dùng để thêm người vào nhóm (dùng "
                "team_update); chỉ gọi khi người dùng yêu cầu rõ vai trò / biệt danh / tài khoản.",
        "params": {"person": ("string", "Tên người (bỏ trống = tôi)", False),
                   "role": ("string", "pm (= Team Lead, quản lý dự án) / lead (= Leader, trưởng nhóm quản lý nhóm thành viên) / dev / auto", False),
                   "add_aliases": ("array", "Biệt danh thêm", False), "remove_aliases": ("array", "Biệt danh bỏ", False),
                   "mattermost": ("string", "Username Mattermost", False), "gitea": ("string", "Username Gitea", False)},
    },
    "product_add": {
        "fn": apply_product, "write": True, "prepare": prep_product_add, "refresh_prompt": True,
        "desc": "THÊM SẢN PHẨM mới vào một project (sản phẩm chưa có Component trên Jira), kèm ký hiệu, tên gọi, nhóm, repo. "
                "Vd 'dự án bán hàng có thêm sản phẩm Ví điện tử, ký hiệu WAL, gọi là ví'.",
        "params": {"project": ("string", "Mã hoặc tên project", True), "name": ("string", "Tên sản phẩm", True),
                   "code": ("string", "Ký hiệu ngắn (vd PAY, WAL); dùng để gắn repo và nhãn Jira", False),
                   "aliases": ("array", "Tên gọi khác", False), "team": ("string", "Nhóm phụ trách", False),
                   "owner": ("string", "Người phụ trách", False), "channel": ("string", "Kênh Mattermost", False),
                   "add_repos": ("array", "Repo thuộc sản phẩm", False),
                   "add_repo_patterns": ("array", "Gắn mọi repo có tên chứa chuỗi này", False)},
    },
    "product_update": {
        "fn": apply_product, "write": True, "prepare": prep_product_update, "refresh_prompt": True,
        "desc": "Cập nhật SẢN PHẨM trong danh bạ local: ký hiệu, tên gọi (thêm/bỏ), đổi tên hiển thị, nhóm, người phụ trách, "
                "kênh, gắn repo; xoá sản phẩm local.",
        "params": {"product": ("string", "Tên / ký hiệu sản phẩm", True),
                   "code": ("string", "Ký hiệu mới", False),
                   "add_aliases": ("array", "Thêm tên gọi", False), "remove_aliases": ("array", "Bỏ tên gọi", False),
                   "rename": ("string", "Tên hiển thị mới", False),
                   "team": ("string", "Nhóm phụ trách", False), "owner": ("string", "Người phụ trách", False),
                   "channel": ("string", "Kênh Mattermost", False), "add_repos": ("array", "Repo cần gắn", False),
                   "add_repo_patterns": ("array", "Gắn mọi repo có tên chứa chuỗi này", False),
                   "delete": ("boolean", "Xoá sản phẩm (chỉ sản phẩm local)", False)},
    },
    "note_add": {
        "fn": note_add, "write": False, "refresh_prompt": True,
        "desc": "Ghi chú / NHẮC NHỞ cá nhân của người dùng (lưu local). Vd 'nhắc tôi mai 9h gọi khách', 'note: thứ 2 review "
                "PR của Lan'. Tự quy đổi ngày tương đối sang YYYY-MM-DD. Có thể gắn người, issue, project, sản phẩm.",
        "params": {"text": ("string", "Nội dung", True), "due": ("string", "Ngày nhắc YYYY-MM-DD", False),
                   "time": ("string", "Giờ nhắc HH:MM", False), "people": ("array", "Người liên quan", False),
                   "issues": ("array", "Mã issue liên quan", False), "project": ("string", "Project", False),
                   "product": ("string", "Sản phẩm", False)},
    },
    "note_list": {
        "fn": note_list, "write": False,
        "desc": "Xem ghi chú / nhắc nhở. when: due (đến hạn hôm nay + quá hạn), upcoming (sắp tới), nodate, open (mọi ghi "
                "chú chưa xong, mặc định), done, all. Lọc theo từ khoá, người, issue, project, sản phẩm.",
        "params": {"when": ("string", "due / upcoming / nodate / open / done / all", False),
                   "query": ("string", "Từ khoá", False), "people": ("array", "Người", False),
                   "issues": ("array", "Mã issue", False), "project": ("string", "Project", False),
                   "product": ("string", "Sản phẩm", False)},
    },
    "note_update": {
        "fn": note_update, "write": False, "refresh_prompt": True,
        "desc": "Cập nhật ghi chú theo số #: action=done (đánh dấu xong, mặc định) / reopen / edit (sửa text, due, time — vd "
                "dời sang mai) / delete.",
        "params": {"ids": ("array", "Số ghi chú, vd [3, 5]", True),
                   "action": ("string", "done / reopen / edit / delete", False),
                   "text": ("string", "Nội dung mới", False), "due": ("string", "Ngày mới YYYY-MM-DD", False),
                   "time": ("string", "Giờ mới HH:MM", False)},
    },
    "important_list": {
        "fn": important_list, "write": False,
        "desc": "Xem danh sách NHIỆM VỤ QUAN TRỌNG của người dùng (tab 'Nhiệm vụ quan trọng'): từng việc kèm trạng thái, "
                "người làm, hạn, nguồn (Jira / thêm thủ công), comment mới nhất trên Jira, cảnh báo; và các quy tắc tự cập nhật "
                "(id w1, w2...). Lọc theo hạn: 'việc quá hạn' -> due=['overdue']; 'sắp đến hạn' (trong 1 tuần) -> ['soon']; "
                "'chưa đến hạn' -> ['later']; 'không có hạn' -> ['nodate']. Sắp xếp: sort=due (theo thời hạn) / assignee (theo người làm).",
        "params": {"only_open": ("boolean", "Chỉ việc chưa xong", False),
                   "due": ("array", "overdue / soon / later / nodate (bỏ trống = tất cả)", False),
                   "sort": ("string", "added (mặc định) / due / assignee", False)},
    },
    "important_add": {
        "fn": important_add, "write": False, "refresh_prompt": True,
        "desc": "THÊM vào nhiệm vụ quan trọng (danh sách cá nhân, không sửa Jira): mã issue ('đánh dấu ABC-12 là quan trọng'), "
                "một lần theo JQL ('thêm mọi việc Highest của project X'), hoặc việc ngoài Jira (text), kèm lịch nhắc nếu cần "
                "('việc quan trọng: gọi khách VNPay, nhắc 9h sáng mỗi ngày làm việc' -> text, remind_at='09:00', repeat=weekdays). "
                "Muốn TỰ ĐỘNG cập nhật định kỳ thì dùng important_watch.",
        "params": {"issues": ("array", "Mã issue, vd ['ABC-12']", False),
                   "jql": ("string", "JQL để thêm một lần các việc khớp", False),
                   "text": ("string", "Việc ngoài Jira", False), "note": ("string", "Lý do / ghi chú", False),
                   "max_items": ("integer", "Số việc tối đa khi thêm theo JQL (mặc định 30)", False),
                   "remind_at": ("string", "Nhắc lúc 'YYYY-MM-DD HH:MM' hoặc chỉ 'HH:MM' (tự quy đổi 'mai 9h', 'thứ 2 8h30')", False),
                   "repeat": ("string", "none (một lần, mặc định) / daily / weekdays (T2–T6) / weekly / interval", False),
                   "every_minutes": ("integer", "repeat=interval: mỗi N phút (2 tiếng = 120)", False)},
    },
    "important_remind": {
        "fn": important_remind, "write": False, "refresh_prompt": True,
        "desc": "LỊCH NHẮC cho một nhiệm vụ quan trọng ĐÃ CÓ (theo số # hoặc mã issue): đặt / đổi giờ và kiểu lặp, tắt / bật "
                "(enabled), bỏ (off=true). Tới giờ nhắn riêng Mattermost (nếu bật) và hiện ở thanh Nhắc nhở trên web, lặp tới khi "
                "người dùng bấm Xong. Vd 'nhắc #3 mỗi sáng 9h' -> id=3, remind_at='09:00', repeat=daily; 'nhắc ABC-7 2 tiếng một lần' "
                "-> issue=ABC-7, repeat=interval, every_minutes=120; 'thôi nhắc #3' -> off=true.",
        "params": {"id": ("string", "Số nhiệm vụ, vd 3", False), "issue": ("string", "Hoặc mã issue", False),
                   "remind_at": ("string", "'YYYY-MM-DD HH:MM' hoặc 'HH:MM'", False),
                   "repeat": ("string", "none / daily / weekdays / weekly / interval", False),
                   "every_minutes": ("integer", "repeat=interval: số phút", False),
                   "enabled": ("boolean", "Bật / tắt tạm", False), "off": ("boolean", "Bỏ lịch nhắc", False)},
    },
    "important_remove": {
        "fn": important_remove, "write": False, "refresh_prompt": True,
        "desc": "BỎ khỏi nhiệm vụ quan trọng theo số # hoặc mã issue; done=true bỏ mọi việc đã xong. Các quy tắc tự cập nhật ĐANG CÓ "
                "sẽ không thêm lại việc đã bỏ (thêm lại bằng important_watch(id, restore_removed=true); xoá quy tắc thì hết chặn).",
        "params": {"ids": ("array", "Số nhiệm vụ, vd [2, 5]", False), "issues": ("array", "Mã issue", False),
                   "done": ("boolean", "Bỏ mọi việc đã xong", False)},
    },
    "important_watch": {
        "fn": important_watch, "write": False, "refresh_prompt": True,
        "desc": "QUY TẮC TỰ CẬP NHẬT nhiệm vụ quan trọng: cứ interval_minutes phút lấy việc theo project / value stream / "
                "sản phẩm / JQL, thêm việc mới, cập nhật trạng thái, bỏ việc không còn khớp. Vd 'cập nhật các nhiệm vụ thuộc "
                "project VS1 10 phút 1 lần' -> project=VS1, interval_minutes=10; 'việc ưu tiên cao của VS1 mỗi 30 phút' -> "
                "project=VS1, jql='ưu tiên cao', interval_minutes=30. jql nhận điều kiện tiếng Việt gần đúng (vd 'ưu tiên cao, quá hạn, "
                "của Lan, sprint hiện tại') hoặc JQL thật; cụm khác được tự khớp với loại issue / trạng thái / component / phiên bản / "
                "trường tuỳ chỉnh THẬT của project, vd 'các nhiệm vụ BGĐ Viện giao trong project C3' -> project=C3, jql='BGĐ Viện giao' "
                "(tự ra issuetype = \"Phiếu giao việc từ BGĐ Viện\"). Truyền nguyên văn cụm người dùng nói, không tự bịa tên loại. "
                "Trả 'options' nghĩa là khớp nhiều giá trị: hỏi người dùng chọn rồi gọi lại với jql='loại: <tên>'. Có id (vd w1): sửa chu kỳ / phạm vi, "
                "bật/tắt (enabled), hoặc xoá (delete=true). Chỉ đọc Jira.",
        "params": {"id": ("string", "Id quy tắc cần sửa / xoá (bỏ trống = tạo mới)", False),
                   "project": ("string", "Mã / tên project hoặc tên value stream", False),
                   "product": ("string", "Sản phẩm", False),
                   "jql": ("string", "Điều kiện thêm: tiếng Việt gần đúng ('ưu tiên cao, quá hạn, của Lan') hoặc JQL; ghép AND với project", False),
                   "interval_minutes": ("integer", "Chu kỳ, phút (mặc định 10; '1 giờ' = 60)", False),
                   "max_items": ("integer", "Số việc tối đa (mặc định 50)", False),
                   "only_open": ("boolean", "Chỉ việc chưa Done (mặc định true)", False),
                   "name": ("string", "Tên quy tắc", False), "enabled": ("boolean", "Bật / tắt", False),
                   "delete": ("boolean", "Xoá quy tắc", False),
                   "restore_removed": ("boolean", "Có id: thêm lại các việc người dùng đã 'Bỏ' khỏi danh sách (quy tắc đang chặn)", False)},
    },
    "important_refresh": {
        "fn": important_refresh, "write": False,
        "desc": "Cập nhật NGAY nhiệm vụ quan trọng từ Jira: một quy tắc (id) hoặc tất cả.",
        "params": {"id": ("string", "Id quy tắc (bỏ trống = tất cả)", False)},
    },
    "export_pdf": {
        "fn": export_pdf, "write": False,
        "desc": "XUẤT / IN PDF: tạo FILE PDF (A4 ngang) và trả download_url để người dùng tải về. "
                "report: issues (danh sách việc Jira theo project / VS / sản phẩm / nhóm / người / sprint / JQL; mặc định việc chưa xong), "
                "monitor (kèm cờ Gitea: chưa code, đứng yên, PR...), important (nhiệm vụ quan trọng), sprint (báo cáo sprint, nhóm theo người), "
                "table (bảng tự soạn từ dữ liệu ĐÃ lấy bằng công cụ khác: columns + rows 'ô 1 | ô 2'). Vd 'in pdf các nhiệm vụ còn tồn tại "
                "của project VS1' -> report=issues, project=VS1; '... theo từng người' -> group_by=assignee. Luôn đưa link vào câu trả lời.",
        "params": {"report": ("string", "issues (mặc định) / monitor / important / sprint / table", False),
                   "title": ("string", "Tiêu đề bản in (bỏ trống = tự đặt)", False),
                   "project": ("string", "Mã / tên project hoặc value stream", False),
                   "product": ("string", "Sản phẩm", False), "team": ("string", "Nhóm", False),
                   "assignee": ("array", "Người làm (tên / biệt danh)", False),
                   "sprint": ("string", "'hiện tại', 'tiếp theo', tên sprint, 'backlog'", False),
                   "jql": ("string", "Điều kiện thêm: tiếng Việt gần đúng ('ưu tiên cao, quá hạn', 'BGĐ Viện giao' -> tự khớp loại / trạng thái / "
                                     "trường thật của project) hoặc JQL; ghép AND", False),
                   "status": ("string", "open (chưa xong, mặc định) / done / all", False),
                   "group_by": ("string", "none / assignee / status / priority / project / sprint / type", False),
                   "max_issues": ("integer", "Số việc tối đa (mặc định 300)", False),
                   "columns": ("array", "report=table: tên cột", False),
                   "rows": ("array", "report=table: mỗi hàng một chuỗi, ô cách nhau ' | '", False),
                   "summary": ("array", "report=table: số liệu tóm tắt dạng 'Nhãn: giá trị'", False),
                   "note": ("string", "Ghi chú in ở đầu trang", False),
                   "due": ("array", "report=important: lọc hạn overdue / soon / later / nodate", False),
                   "sort": ("string", "report=important: added / due / assignee", False)},
    },
    "resolve_member": {
        "fn": resolve_member_tool, "write": False,
        "desc": "Tra danh bạ: tên gọi / biệt danh / tên không dấu -> username Jira (có thể kèm nhóm, vd 'Nam backend').",
        "params": {"query": ("string", "Tên như người dùng gõ", True), "team": ("string", "Tên nhóm để thu hẹp", False)},
    },
    "resolve_project": {
        "fn": resolve_project_tool, "write": False,
        "desc": "Tra danh bạ: tên / biệt danh project -> mã project Jira.",
        "params": {"query": ("string", "Tên project như người dùng gõ", True)},
    },
    "team_overview": {
        "fn": team_overview, "write": False,
        "desc": "Thành viên một nhóm và khối lượng việc đang mở của từng người (gợi ý ai rảnh để giao việc).",
        "params": {"team": ("string", "Tên hoặc biệt danh nhóm", True)},
    },
    "jira_find_user": {
        "fn": lambda query: jira.find_users(query), "write": False,
        "desc": "Tìm user trực tiếp trên Jira (chỉ dùng khi danh bạ không có người đó).",
        "params": {"query": ("string", "Tên, username hoặc email", True)},
    },
    "jira_list_projects": {
        "fn": lambda: jira.list_projects(), "write": False,
        "desc": "Liệt kê các project Jira.", "params": {},
    },
    "jira_create_issue": {
        "fn": lambda **kw: create_issue_with_sprint(**kw), "write": True, "prepare": prep_create,
        "desc": "Tạo issue mới (giao việc).",
        "params": {
            "project": ("string", "Mã hoặc tên project (tự quy đổi theo danh bạ)", True),
            "summary": ("string", "Tiêu đề công việc", True),
            "product": ("string", "Sản phẩm (tên/biệt danh): tự suy ra project và gắn component", False),
            "sprint": ("string", "Đưa vào sprint: 'hiện tại', 'tiếp theo' hoặc tên sprint", False),
            "description": ("string", "Mô tả chi tiết, tiêu chí hoàn thành", False),
            "issuetype": ("string", "Task / Bug / Story... (mặc định Task)", False),
            "assignee": ("string", "Người nhận việc: username, tên hoặc biệt danh (tự quy đổi)", False),
            "priority": ("string", "Highest/High/Medium/Low/Lowest", False),
            "start_date": ("string", "Ngày bắt đầu YYYY-MM-DD (vd 'từ thứ 2' -> ngày đó)", False),
            "duedate": ("string", "Ngày kết thúc / hạn chót YYYY-MM-DD", False),
            "labels": ("array", "Danh sách nhãn", False),
            "program_increment": ("string", "Program Increment: tên lựa chọn, hoặc nhập tương đối 'PI hiện tại', 'PI tới', "
                                            "'PI 3', 'PI của sprint 2.3'. Project bắt buộc PI mà chưa nhập thì công cụ trả danh sách để hỏi", False),
            "notify": ("boolean", "Nhắn Mattermost cho người nhận việc (mặc định true; false nếu người dùng bảo không báo)", False),
        },
    },
    "jira_assign": {
        "fn": lambda key, assignee: jira.assign(key, assignee), "write": True, "prepare": prep_assign,
        "desc": "Giao / chuyển người thực hiện issue.",
        "params": {"key": ("string", "Mã issue", True), "assignee": ("string", "Username, tên hoặc biệt danh", True),
                   "notify": ("boolean", "Nhắn Mattermost cho người nhận (mặc định true)", False)},
    },
    "jira_update": {
        "prepare": edit_prep("updated"),
        "fn": lambda key, **f: jira.update_fields(key, {k: ({"name": v} if k == "priority" else v) for k, v in f.items() if v is not None}),
        "write": True,
        "desc": "Cập nhật tiêu đề, mô tả, ngày bắt đầu, ngày kết thúc (hạn chót), độ ưu tiên hoặc Program Increment của issue.",
        "params": {"key": ("string", "Mã issue", True), "summary": ("string", "Tiêu đề mới", False),
                   "description": ("string", "Mô tả mới", False),
                   "start_date": ("string", "Ngày bắt đầu mới YYYY-MM-DD", False),
                   "duedate": ("string", "Ngày kết thúc / hạn chót mới YYYY-MM-DD", False),
                   "priority": ("string", "Độ ưu tiên", False),
                   "program_increment": ("string", "Program Increment mới (tên hoặc 'PI hiện tại', 'PI tới', 'PI 3')", False),
                   "notify": ("boolean", "Nhắn Mattermost cho người làm (mặc định true)", False)},
    },
    "jira_transition": {
        "prepare": edit_prep("transitioned"),
        "fn": lambda key, to_status: jira.transition(key, to_status), "write": True,
        "desc": "Chuyển trạng thái issue (vd 'In Progress', 'Done').",
        "params": {"key": ("string", "Mã issue", True), "to_status": ("string", "Tên trạng thái đích", True),
                   "notify": ("boolean", "Nhắn Mattermost cho người làm (mặc định true)", False)},
    },
    "jira_comment": {
        "prepare": edit_prep("commented"),
        "fn": lambda key, body: jira.add_comment(key, body), "write": True,
        "desc": "Thêm bình luận vào issue (vd nhắc tiến độ).",
        "params": {"key": ("string", "Mã issue", True), "body": ("string", "Nội dung", True),
                   "notify": ("boolean", "Nhắn Mattermost cho người làm (mặc định true)", False)},
    },
    "jira_program_increments": {
        "fn": lambda project, issuetype=None: program_increments_of(project, issuetype),
        "write": False,
        "desc": "Liệt kê các Program Increment chọn được khi tạo issue trong một project, và project có bắt buộc PI không.",
        "params": {"project": ("string", "Project", True), "issuetype": ("string", "Loại issue (mặc định Task)", False)},
    },
    "jira_sprints": {
        "fn": list_sprints, "write": False,
        "desc": "Liệt kê sprint đang chạy / sắp tới (Jira Software) của một project hoặc các project trong phạm vi.",
        "params": {"project": ("string", "Mã / tên project", False),
                   "state": ("string", "active,future (mặc định) / closed", False)},
    },
    "sprint_report": {
        "fn": sprint_report, "write": False,
        "desc": "BÁO CÁO SPRINT: tổng việc, % xong, đang làm / chưa làm, theo từng người, số ngày còn lại. "
                "Mặc định sprint đang chạy.",
        "params": {"sprint": ("string", "'hiện tại' (mặc định), 'tiếp theo', tên hoặc id sprint", False),
                   "project": ("string", "Mã / tên project", False)},
    },
    "sprint_move": {
        "fn": apply_sprint_move, "write": True, "prepare": prep_sprint_move,
        "desc": "Đưa issue vào sprint (hiện tại / tiếp theo / theo tên) hoặc trả về backlog.",
        "params": {"issues": ("array", "Mã issue", True),
                   "sprint": ("string", "'hiện tại', 'tiếp theo', tên sprint, hoặc 'backlog'", True),
                   "project": ("string", "Project (để chọn đúng board)", False)},
    },
    "sprint_calendar": {
        "fn": sprint_calendar_show, "write": False,
        "desc": "LỊCH SPRINT (PI / Iteration, vd Sprint 2.3 = PI2 Iteration 3) kèm ngày bắt đầu / kết thúc, sprint hiện tại, "
                "sprint tiếp theo, nguồn (Confluence) và lần đồng bộ gần nhất.", "params": {},
    },
    "sprint_calendar_sync": {
        "fn": sprint_calendar_sync, "write": False, "refresh_prompt": True,
        "desc": "Đồng bộ NGAY lịch sprint từ trang Confluence đã cấu hình (bảng HTML, hoặc ảnh bảng thì nhờ model đọc ảnh).",
        "params": {},
    },
    "sprint_calendar_set": {
        "fn": apply_calendar_set, "write": True, "prepare": prep_calendar_set,
        "desc": "Nhập / sửa lịch sprint qua chat. Mỗi dòng 'PI.Iteration ngày_bắt_đầu ngày_kết_thúc', vd '2.3 30/11/2026 11/12/2026'.",
        "params": {"rows": ("array", "Các dòng lịch", True), "mode": ("string", "merge (mặc định) / replace", False)},
    },
    "confluence_settings": {
        "fn": apply_confluence, "write": True, "prepare": prep_confluence,
        "desc": "Đặt link trang Confluence chứa lịch sprint và/hoặc tài khoản đăng nhập. KHÔNG nhận mật khẩu: bảo người dùng "
                "gõ '/confluence password <mật khẩu>' trong khung chat (được xử lý tại máy, không gửi qua LLM).",
        "params": {"page_url": ("string", "Link trang Confluence", False), "username": ("string", "Tài khoản Confluence", False)},
    },
    "vs_list": {
        "fn": vs_list, "write": False,
        "desc": "Danh sách VALUE STREAM (VS): Team Lead của từng VS, project, kênh, và sprint Jira của VS ứng với sprint hiện tại.",
        "params": {},
    },
    "vs_update": {
        "fn": apply_vs, "write": True, "prepare": prep_vs_update, "refresh_prompt": True,
        "desc": "Khai báo / sửa VS: Team Lead của VS (thêm/bỏ), mã VS, tên gọi, project, chuỗi nhận diện sprint Jira của VS, kênh. "
                "Vd 'Team Lead của VS Payment là Hoà và Nam'.",
        "params": {"vs": ("string", "Tên VS", True), "add_pms": ("array", "Team Lead cần thêm", False),
                   "remove_pms": ("array", "Team Lead cần bỏ", False), "code": ("string", "Mã VS", False),
                   "remove_projects": ("array", "Bỏ project khỏi VS (kể cả mã sai / không còn trên Jira)", False),
                   "add_aliases": ("array", "Tên gọi khác", False), "add_projects": ("array", "Project của VS", False),
                   "sprint_match": ("array", "Chuỗi có trong tên sprint Jira của VS (vd 'VS Payment')", False),
                   "channel": ("string", "Kênh Mattermost của VS", False), "delete": ("boolean", "Xoá VS", False)},
    },
    "schedule_list": {
        "fn": schedule_list, "write": False,
        "desc": "Danh sách quy tắc lập lịch nhiệm vụ: mô tả, lần chạy tới, lần chạy gần nhất.", "params": {},
    },
    "schedule_add": {
        "fn": apply_schedule_add, "write": True, "prepare": prep_schedule_add,
        "desc": "LẬP LỊCH nhiệm vụ theo mốc sprint. Vd 'trước khi kết thúc sprint 2 ngày, 9h, tổng hợp việc còn lại của VS gửi "
                "Team Lead của VS' -> event=sprint_end, offset_days=-2, time=09:00, action=vs_remaining; 'nhắc Team Lead đóng sprint 7h sáng "
                "ngày cuối sprint' -> event=sprint_end, offset_days=0, time=07:00, action=remind_close.",
        "params": {"event": ("string", "sprint_end / sprint_start / daily", True),
                   "offset_days": ("integer", "Số ngày so với mốc (âm = trước)", False),
                   "time": ("string", "Giờ HH:MM", True),
                   "action": ("string", "vs_remaining / remind_close / message", True),
                   "vs": ("array", "Tên VS, hoặc ['all'] (mặc định mọi VS)", False),
                   "people": ("array", "Người nhận thêm (action=message)", False),
                   "channel": ("string", "Kênh Mattermost (action=message)", False),
                   "message": ("string", "Nội dung (action=message); dùng được {sprint} {start} {end}", False),
                   "via": ("string", "dm (mặc định) / channel (đăng kênh của VS)", False),
                   "name": ("string", "Tên quy tắc", False)},
    },
    "schedule_update": {
        "fn": apply_schedule_update, "write": True, "prepare": prep_schedule_update,
        "desc": "Sửa / bật / tắt / xoá một quy tắc lập lịch theo id (vd r2).",
        "params": {"id": ("string", "Id quy tắc", True), "enabled": ("boolean", "Bật / tắt", False),
                   "time": ("string", "Giờ mới", False), "offset_days": ("integer", "Số ngày mới", False),
                   "vs": ("array", "VS áp dụng", False), "delete": ("boolean", "Xoá", False)},
    },
    "schedule_preview": {
        "fn": schedule_preview, "write": False,
        "desc": "Xem trước tin mà một quy tắc sẽ gửi (không gửi), cho sprint hiện tại hoặc một sprint cụ thể.",
        "params": {"id": ("string", "Id quy tắc", True), "sprint": ("string", "Mã sprint, vd 2.3", False)},
    },
    "schedule_send_now": {
        "fn": apply_schedule_send, "write": True, "prepare": prep_schedule_send,
        "desc": "Chạy ngay một quy tắc và gửi tin (có xác nhận).",
        "params": {"id": ("string", "Id quy tắc", True), "sprint": ("string", "Mã sprint, vd 2.3", False)},
    },
    "ui_settings": {
        "fn": ui_settings, "write": False,
        "desc": "Hiện / ẩn tab Giám sát trên giao diện web. Vd 'hiện tab giám sát' -> show_monitor=true, 'ẩn tab giám sát' -> false, "
                "'để mặc định' -> auto (Scrum Master ẩn, vai trò khác hiện). Chỉ đổi giao diện; công cụ monitor trong chat vẫn dùng được.",
        "params": {"show_monitor": ("string", "true / false / auto", True)},
    },
    "mm_send": {
        "mm": True,
        "fn": lambda _plan: notify.send(_plan), "write": True, "prepare": prep_message,
        "desc": "Gửi tin Mattermost tới người cụ thể (nhắn riêng), một nhóm, nhóm phụ trách một sản phẩm, hoặc một kênh. "
                "Nhóm/sản phẩm có kênh thì đăng vào kênh kèm @mention; không có kênh thì nhắn riêng từng người.",
        "params": {"message": ("string", "Nội dung (Markdown)", True),
                   "people": ("array", "Tên / biệt danh người nhận", False),
                   "team": ("string", "Tên nhóm", False), "product": ("string", "Tên sản phẩm", False),
                   "channel": ("string", "Tên kênh Mattermost", False),
                   "issue": ("string", "Mã issue liên quan (tự gắn link)", False),
                   "via": ("string", "channel (mặc định nếu có kênh) hoặc dm (nhắn riêng từng người)", False),
                   "mention": ("boolean", "@mention người nhận khi đăng kênh (mặc định true)", False)},
    },
    "mm_nudge": {
        "mm": True,
        "fn": lambda _plan: notify.send(_plan), "write": True, "prepare": prep_nudge,
        "desc": "GIỤC TIẾN ĐỘ qua Mattermost: tự lấy các việc quá hạn / đứng yên / chưa có code (hoặc mọi việc đang mở) "
                "của người, nhóm hoặc sản phẩm, rồi nhắn riêng từng người hoặc đăng vào kênh kèm @mention.",
        "params": {"people": ("array", "Tên / biệt danh người cần giục", False),
                   "team": ("string", "Tên nhóm", False), "product": ("string", "Tên sản phẩm", False),
                   "note": ("string", "Lời nhắn thêm của người dùng", False),
                   "via": ("string", "dm (mặc định, nhắn riêng) hoặc channel (đăng kênh của nhóm/sản phẩm)", False),
                   "only_flagged": ("boolean", "Chỉ việc có cảnh báo (mặc định true); false = mọi việc đang mở", False)},
    },
    "resolve_channel": {
        "mm": True,
        "fn": lambda query: {k: v for k, v in resolve_channel(query).items() if k in ("ref", "display_name", "purpose")},
        "write": False, "desc": "Tra kênh Mattermost theo tên / tên hiển thị.",
        "params": {"query": ("string", "Tên kênh", True)},
    },
    "gitea_list_repos": {
        "fn": list_repos, "write": False,
        "desc": "Liệt kê repo Gitea (kèm project, nhóm, biệt danh). Lọc được theo project hoặc nhóm.",
        "params": {"project": ("string", "Mã hoặc tên project", False), "team": ("string", "Tên nhóm", False)},
    },
    "list_products": {
        "fn": list_products, "write": False,
        "desc": "Liệt kê sản phẩm (component) của một hoặc mọi project, kèm repo, nhóm, người phụ trách.",
        "params": {"project": ("string", "Mã hoặc tên project", False)},
    },
    "resolve_product": {
        "fn": lambda query, project=None: {k: v for k, v in resolve_product(query, project).items()
                                            if k in ("id", "name", "project", "component", "repos", "team", "owner")},
        "write": False,
        "desc": "Tra danh bạ: tên / biệt danh sản phẩm -> project, component, repo.",
        "params": {"query": ("string", "Tên sản phẩm như người dùng gõ", True),
                   "project": ("string", "Project để thu hẹp", False)},
    },
    "resolve_repo": {
        "fn": lambda query: {"query": query, "repo": resolve_repo(query)}, "write": False,
        "desc": "Tra danh bạ: tên / biệt danh repo -> owner/repo.",
        "params": {"query": ("string", "Tên repo như người dùng gõ", True)},
    },
    "gitea_recent_commits": {
        "fn": lambda repo, branch=None, limit=20: gitea.commits(resolve_repo(repo), branch, limit), "write": False,
        "desc": "Xem commit gần đây của một repo/branch.",
        "params": {"repo": ("string", "owner/repo hoặc tên/biệt danh repo", True), "branch": ("string", "Tên branch", False),
                   "limit": ("integer", "Số commit", False)},
    },
    "gitea_pulls": {
        "fn": lambda repo, state="open": gitea.pulls(resolve_repo(repo), state, 50), "write": False,
        "desc": "Xem pull request của một repo.",
        "params": {"repo": ("string", "owner/repo hoặc tên/biệt danh repo", True), "state": ("string", "open / closed / all", False)},
    },
    "monitor": {
        "fn": monitor, "write": False,
        "desc": "BÁO CÁO GIÁM SÁT (mặc định trong phạm vi vai trò của người dùng): đối chiếu issue Jira đang mở với commit/branch/PR trên Gitea, gắn cờ "
                "việc chưa bắt đầu code, đứng yên, quá hạn, PR đã merge mà chưa Done...",
        "params": {"jql": ("string", "JQL lọc issue (bỏ trống = phạm vi phụ trách của người dùng)", False),
                   "team": ("string", "Chỉ xem việc của một nhóm (tên/biệt danh nhóm)", False),
                   "project": ("string", "Chỉ xem một project (mã hoặc tên)", False),
                   "product": ("string", "Chỉ xem một sản phẩm (tên/biệt danh)", False),
                   "sprint": ("string", "Chỉ xem việc trong sprint: 'hiện tại', tên sprint, hoặc 'backlog'", False),
                   "max_issues": ("integer", "Số issue tối đa", False)},
    },
    "issue_progress": {
        "fn": issue_progress, "write": False,
        "desc": "Tiến độ chi tiết của MỘT issue: thông tin Jira + toàn bộ commit/branch/PR liên quan.",
        "params": {"key": ("string", "Mã issue", True)},
    },
    "user_workload": {
        "fn": user_workload, "write": False,
        "desc": "Khối lượng việc đang mở của một người + commit gần đây của họ trên Gitea.",
        "params": {"username": ("string", "Username, tên hoặc biệt danh", True)},
    },
}


# ======================= Thao tác trực tiếp từ giao diện (tab Giám sát) =======================
UI_ACTIONS = {"transition": "jira_transition", "comment": "jira_comment", "dates": "jira_update", "assign": "jira_assign",
              "sprint": "sprint_move"}


def run_direct(action: str, args: dict, execute: bool) -> dict:
    """Chạy một thao tác người dùng bấm trên web, đi qua đúng prepare của công cụ (quy đổi tên, luật vai trò,
    soạn thông báo Mattermost). execute=False: chỉ trả nội dung xem trước để hiện khung xác nhận."""
    name = UI_ACTIONS.get(action)
    if not name:
        raise ValueError(f"Thao tác không hỗ trợ: {action}")
    tool = TOOLS[name]
    args = {k: v for k, v in args.items() if v not in (None, "")}
    if not notify.enabled() or name == "sprint_move":
        args.pop("notify", None)
    args, show = tool["prepare"](args)
    show = {k: v for k, v in show.items()}
    if not execute:
        return {"preview": show, "title": {"jira_transition": "Chuyển trạng thái", "jira_comment": "Thêm bình luận",
                                           "jira_update": "Sửa ngày", "jira_assign": "Giao lại",
                                           "sprint_move": "Chuyển sprint"}[name]}
    after = args.pop("_after", None)
    result = tool["fn"](**args)
    if after:
        result = {**result, "mattermost": after_write(after, result, args)}
    return {"result": result}


def openai_schema() -> list[dict]:
    """Mattermost tắt (MM_ENABLED=false / chưa cấu hình) => ẩn công cụ và tham số notify để LLM không nhắc tới."""
    out = []
    mm = notify.enabled()
    for name, t in TOOLS.items():
        if t.get("mm") and not mm:
            continue
        props, required = {}, []
        for p, (typ, desc, req) in t["params"].items():
            if p == "notify" and not mm:
                continue
            props[p] = {"type": typ, "description": desc}
            if typ == "array":
                props[p]["items"] = {"type": "string"}
            if req:
                required.append(p)
        out.append({"type": "function", "function": {
            "name": name, "description": t["desc"],
            "parameters": {"type": "object", "properties": props, "required": required},
        }})
    return out
