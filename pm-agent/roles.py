"""Vai trò người dùng: xác định bạn là ai, phạm vi phụ trách và quyền thao tác theo vai trò.

Xác định vai trò (ưu tiên từ trên xuống):
  1. ME_ROLE trong .env (pm / lead / dev)          - ép vai trò cho máy này
  2. "role" của bạn trong directory.json           - vd {"username": "namnv", "role": "lead"}
  3. Là "manager"/"lead" của project (Jira Project Lead hoặc ghi trong directory.json) -> pm
  4. Là "lead" của một nhóm trong directory.json   -> lead
  5. Còn lại                                       -> dev

LƯU Ý: Jira vẫn áp dụng quyền của tài khoản JIRA_USER. Nên để mỗi người chạy pm-agent bằng tài khoản Jira
của chính mình: Jira tự chặn thao tác vượt quyền, và lịch sử issue ghi đúng người thực hiện.
Các luật dưới đây là lớp bảo vệ thêm của agent, sửa được trong POLICY.
"""
from __future__ import annotations

import config
from directory import directory

# Thuật ngữ công ty: "Team Lead" = người QUẢN LÝ DỰ ÁN (mã nội bộ "pm"); "Leader" = trưởng nhóm, quản lý NHÓM THÀNH VIÊN
# (mã "lead"). Mã nội bộ giữ nguyên để .env (ME_ROLE) và directory.json ("role") cũ vẫn chạy.
ROLE_LABEL = {"sm": "Scrum Master", "pm": "Team Lead", "lead": "Leader", "dev": "Developer"}
_ROLE_ALIASES = {"pm": "pm", "teamlead": "pm", "team lead": "pm", "team_lead": "pm", "team-lead": "pm", "tl": "pm",
                 "project manager": "pm", "quan ly du an": "pm", "quản lý dự án": "pm",
                 "lead": "lead", "leader": "lead", "truong nhom": "lead", "trưởng nhóm": "lead",
                 "sm": "sm", "scrum master": "sm", "scrum": "sm", "dev": "dev", "developer": "dev"}


def canon_role(v) -> str:
    """'teamlead' / 'team lead' / 'TL' -> 'pm'; 'leader' / 'trưởng nhóm' -> 'lead'; không rõ -> ''."""
    return _ROLE_ALIASES.get(str(v or "").strip().lower(), "")

# Luật cho thao tác ghi: "allow" | "warn" (cho làm nhưng cảnh báo rõ trên khung xác nhận) | "deny"
POLICY = {
    "sm":   {"assign_others": "warn",  "assign_outside_scope": "warn", "edit_others_issue": "warn",  "comment_others_issue": "allow",
             "nudge_others": "allow", "nudge_outside_scope": "allow", "manage_schedule": "allow", "manage_vs": "allow"},
    "pm":   {"assign_others": "allow", "assign_outside_scope": "warn", "edit_others_issue": "allow", "comment_others_issue": "allow",
             "nudge_others": "allow", "nudge_outside_scope": "warn", "manage_schedule": "allow", "manage_vs": "allow"},
    "lead": {"assign_others": "allow", "assign_outside_scope": "warn", "edit_others_issue": "warn",  "comment_others_issue": "allow",
             "nudge_others": "allow", "nudge_outside_scope": "warn", "manage_schedule": "warn", "manage_vs": "warn"},
    "dev":  {"assign_others": "deny",  "assign_outside_scope": "deny", "edit_others_issue": "deny",  "comment_others_issue": "warn",
             "nudge_others": "deny",  "nudge_outside_scope": "deny", "manage_schedule": "deny", "manage_vs": "deny"},
}

ROLE_GUIDE = {
    "sm": ("Người dùng là SCRUM MASTER. Ưu tiên: lịch sprint (PI / Iteration) và mốc kết thúc, tiến độ sprint của từng "
           "value stream (VS), việc còn lại trước khi hết sprint, nhắc Team Lead của VS đóng sprint, lập lịch nhắc tự động. "
           "Báo cáo theo VS và theo sprint."),
    "pm": ("Người dùng là TEAM LEAD (người quản lý dự án; KHÁC leader / trưởng nhóm quản lý nhóm thành viên). Ưu tiên: tiến độ tổng thể từng project, việc trễ hạn / có nguy cơ trễ, "
           "phân bổ nguồn lực giữa các nhóm, rủi ro cần báo lên. Báo cáo theo project, có số liệu tổng hợp."),
    "lead": ("Người dùng là LEADER (trưởng nhóm, quản lý nhóm thành viên; KHÁC Team Lead quản lý dự án). Ưu tiên: ai trong nhóm đang kẹt (không có commit), PR chờ review, "
             "ai đang ít việc để giao thêm, việc sắp đến hạn. Báo cáo theo từng thành viên trong nhóm."),
    "dev": ("Người dùng là DEVELOPER. Ưu tiên: việc của chính họ hôm nay, hạn sắp tới, PR của họ đang chờ review, "
            "issue đã merge nhưng chưa chuyển Done. Xưng hô thân thiện, ngắn gọn. Không giao việc cho người khác."),
}


# PERFORMANCE_WARNINGS=false: trọng tâm theo VIỆC, không theo hiệu suất từng người
ROLE_GUIDE_NO_PERF = {
    "pm": ("Người dùng là TEAM LEAD (người quản lý dự án; KHÁC leader / trưởng nhóm quản lý nhóm thành viên). Ưu tiên: tiến độ tổng thể từng project, việc trễ hạn / có nguy cơ trễ, "
           "khối lượng việc giữa các nhóm, rủi ro cần báo lên. Báo cáo theo project, có số liệu tổng hợp theo việc."),
    "lead": ("Người dùng là LEADER (trưởng nhóm, quản lý nhóm thành viên; KHÁC Team Lead quản lý dự án). Ưu tiên: việc đang đứng yên (chưa có commit), PR chờ review, việc sắp đến hạn, "
             "việc chưa giao. Báo cáo theo việc / theo project của nhóm."),
}
NO_PERF_RULE = (
    "CẢNH BÁO HIỆU SUẤT CÁ NHÂN ĐANG TẮT (PERFORMANCE_WARNINGS=false): KHÔNG xếp hạng, so sánh hay đánh giá hiệu suất từng "
    "người (vd ai quá hạn nhiều nhất, ai chậm nhất, ai ít commit, ai đang kẹt, ai làm kém, tỉ lệ trễ của từng người), kể cả "
    "khi tự đếm được từ dữ liệu. Báo cáo theo VIỆC và theo project / sprint; nêu việc cần xử lý chứ không quy cho người. "
    "Vẫn được: liệt kê việc của một người khi được hỏi, gợi ý người đang ít việc để giao thêm, giục tiến độ khi người dùng "
    "yêu cầu. Nếu người dùng hỏi kiểu xếp hạng / so sánh người: trả lời ngắn rằng cảnh báo hiệu suất cá nhân đang tắt "
    "trong cấu hình, và đề nghị xem danh sách việc quá hạn / đứng yên theo project.")


class PolicyError(Exception):
    pass


def me() -> str:
    return (config.ME or config.JIRA_USER or "").strip()


def managers_of(project: dict) -> set[str]:
    """Team Lead của project: "manager" khai báo local (chuỗi hoặc danh sách) được ưu tiên; không có thì dùng Project Lead của Jira."""
    m = project.get("manager")
    if m:
        return {x.lower() for x in ([m] if isinstance(m, str) else m)}
    return {project["lead"].lower()} if project.get("lead") else set()


def profile(username: str | None = None) -> dict:
    """Hồ sơ + phạm vi phụ trách. Phạm vi = HỢP của:
       - project người này quản lý (Team Lead: "manager" local hoặc Project Lead Jira),
       - thành viên các nhóm người này làm trưởng nhóm (mọi project).
    Một người có thể vừa là Team Lead vừa là trưởng nhóm."""
    u = username or me()
    m = directory.member(u) or {"username": u}
    managed = sorted(p["key"] for p in directory.data["projects"] if u.lower() in managers_of(p))
    led = [t for t in directory.data["teams"] if (t.get("lead") or "").lower() == u.lower()]
    teams = directory.teams_of(u)

    role = canon_role(config.ME_ROLE if not username else "") or canon_role(m.get("role")) or (
        "pm" if managed else "lead" if led else "dev")
    role = role if role in ROLE_LABEL else "dev"
    if role == "sm":
        vs_projects = sorted({p for v in directory.data.get("value_streams", []) for p in v.get("projects", [])})
        all_projects = sorted(p["key"] for p in directory.data["projects"])
        projects = vs_projects or all_projects
        return {"username": u, "display_name": m.get("display_name") or u, "role": "sm", "role_label": ROLE_LABEL["sm"],
                "teams": teams, "teams_led": [], "managed_projects": projects, "lead_members": [],
                "projects": projects, "members": sorted(x["username"] for x in directory.data["members"] if x.get("active", True))}
    if role == "lead" and not led:          # ép vai trò lead nhưng chưa khai báo nhóm: dùng nhóm mình là thành viên
        led = [t for t in directory.data["teams"] if t["name"] in teams]
    if role == "pm" and not managed:        # ép vai trò Team Lead nhưng chưa khai báo project: mọi project
        managed = sorted(p["key"] for p in directory.data["projects"])

    lead_members = sorted({x for t in led for x in t.get("members", [])} | ({u} if led else set()))
    team_projects = sorted({p for t in led for p in t.get("projects", [])})
    if role == "dev":
        members, projects = [u], sorted(set(m.get("projects", [])))
    else:
        proj_members = {x["username"] for x in directory.data["members"] if x.get("active", True)
                        and x["username"].lower() != "admin" and set(x.get("projects", [])) & set(managed)}
        members = sorted(proj_members | set(lead_members) | {u})
        projects = sorted(set(managed) | set(team_projects))

    parts = [ROLE_LABEL["pm"]] if managed and role != "dev" else []
    if led and role != "dev":
        parts.append(f"{ROLE_LABEL['lead']} ({', '.join(t['name'] for t in led)})")
    label = " · ".join(parts) or ROLE_LABEL[role]
    return {"username": u, "display_name": m.get("display_name") or u, "role": role, "role_label": label,
            "teams": teams, "teams_led": [t["name"] for t in led],
            "managed_projects": managed if role != "dev" else [], "lead_members": lead_members if role != "dev" else [],
            "projects": projects, "members": members}


def scope_jql(p: dict | None = None) -> str:
    """Phạm vi giám sát mặc định: việc trong project quản lý (kể cả chưa giao ai) HOẶC việc của thành viên nhóm mình."""
    p = p or profile()
    parts = []
    if p["managed_projects"]:
        parts.append("project in (" + ", ".join(p["managed_projects"]) + ")")
    if p["lead_members"]:
        parts.append("assignee in (" + ", ".join(f'"{x}"' for x in p["lead_members"]) + ")")
    if not parts:
        parts.append(f'assignee = "{p["username"]}"')
    cond = parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"
    return f"{cond} AND statusCategory != Done ORDER BY priority DESC, duedate ASC"


def show_monitor_tab(p: dict | None = None) -> bool:
    """Tab Giám sát trên web: UI_SHOW_MONITOR=true/false cố định; để trống thì ẩn với Scrum Master."""
    v = str(config.UI_SHOW_MONITOR or "").strip().lower()
    if v in ("1", "true", "yes", "on", "co", "có"):
        return True
    if v in ("0", "false", "no", "off", "khong", "không"):
        return False
    return (p or profile()).get("role") != "sm"


def scope_text(p: dict | None = None) -> str:
    p = p or profile()
    if p.get("role") == "sm":
        import value_streams as vsm
        n = len(vsm.all_vs())
        return (f"{n} value stream" if n else "mọi board Scrum") + (
            " (project " + ", ".join(p["managed_projects"]) + ")" if p["managed_projects"] else "")
    bits = []
    if p["managed_projects"]:
        bits.append("project " + ", ".join(p["managed_projects"]))
    if p["lead_members"]:
        bits.append(f"{len(p['lead_members'])} thành viên nhóm " + ", ".join(p["teams_led"]))
    return " + ".join(bits) or "việc của bạn"


def _apply(rule: str, msg: str, warnings: list[str]):
    if rule == "deny":
        raise PolicyError(msg + " — vai trò hiện tại không được phép. Hãy nhờ leader / Team Lead.")
    if rule == "warn":
        warnings.append(msg)


def check_assign(assignee: str | None, project: str | None = None) -> list[str]:
    """Kiểm tra trước khi giao việc. Trả về danh sách cảnh báo (rỗng = ổn); vượt quyền thì raise PolicyError."""
    p, w = profile(), []
    rules = POLICY[p["role"]]
    if assignee and assignee.lower() != p["username"].lower():
        _apply(rules["assign_others"], f"Giao việc cho người khác ({assignee})", w)
        if p["role"] != "dev" and assignee not in p["members"]:
            _apply(rules["assign_outside_scope"], f"{assignee} không thuộc phạm vi bạn phụ trách", w)
    if project and p["projects"] and project not in p["projects"] and p["role"] != "dev":
        _apply(rules["assign_outside_scope"], f"Project {project} không thuộc phạm vi bạn phụ trách", w)
    return w


def check_edit(issue: dict, action: str = "edit") -> list[str]:
    """Sửa / chuyển trạng thái (action="edit") hoặc bình luận (action="comment") issue của người khác."""
    p, w = profile(), []
    owner = (issue.get("assignee") or "").lower()
    if owner == p["username"].lower() or (issue.get("reporter") or "").lower() == p["username"].lower():
        return w
    rule = POLICY[p["role"]]["comment_others_issue" if action == "comment" else "edit_others_issue"]
    if p["role"] == "lead" and issue.get("assignee") in p["members"]:
        rule = "allow"  # issue của thành viên trong nhóm
    _apply(rule, f"{issue['key']} đang giao cho {issue.get('assignee') or 'chưa ai'}, không phải của bạn", w)
    return w


def check_manage(kind: str) -> list[str]:
    """kind: schedule | vs — lập lịch nhiệm vụ, khai báo VS / Team Lead của VS."""
    w = []
    _apply(POLICY[profile()["role"]][f"manage_{kind}"],
           "Lập lịch nhiệm vụ" if kind == "schedule" else "Sửa danh sách VS / Team Lead của VS", w)
    return w


def check_nudge(usernames: list[str]) -> list[str]:
    """Giục tiến độ người khác: Team Lead / leader được; ngoài phạm vi thì cảnh báo; dev không được."""
    p, w = profile(), []
    others = [u for u in usernames if u.lower() != p["username"].lower()]
    if not others:
        return w
    rules = POLICY[p["role"]]
    _apply(rules["nudge_others"], "Giục tiến độ người khác", w)
    outside = [u for u in others if u not in p["members"]]
    if outside:
        _apply(rules["nudge_outside_scope"], f"{', '.join(outside)} không thuộc phạm vi bạn phụ trách", w)
    return w


def prompt_block() -> str:
    p = profile()
    lines = [
        f"NGƯỜI ĐANG DÙNG: {p['display_name']} (username {p['username']}), vai trò {p['role_label']}.",
        "Khi người dùng nói 'tôi', 'mình', 'em', 'của tôi' là chỉ người này; 'nhóm tôi/nhóm mình' là "
        + (", ".join(p["teams_led"] or p["teams"]) or "nhóm của họ") + ".",
        f"Phạm vi giám sát: {scope_text(p)}"
        + (f" (thành viên nhóm: {', '.join(p['lead_members'])})" if p["lead_members"] and len(p["lead_members"]) <= 30 else "")
        + ". Khi không nói rõ phạm vi, công cụ monitor tự lấy TẤT CẢ việc đang mở trong phạm vi này "
          "(project quản lý, kể cả việc chưa giao ai, và mọi việc của thành viên nhóm ở bất kỳ project nào).",
        ROLE_GUIDE[p["role"]] if config.perf_warnings() else ROLE_GUIDE_NO_PERF.get(p["role"], ROLE_GUIDE[p["role"]]),
    ]
    if not config.perf_warnings():
        lines.append(NO_PERF_RULE)
    return "\n".join(lines)
