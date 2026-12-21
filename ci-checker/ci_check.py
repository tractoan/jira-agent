"""Kiểm tra commit trong Jenkins: đối chiếu với Jira, ghi kết quả lên Jira + Gitea, (tuỳ chọn) AI review.

Chạy ở thư mục gốc workspace (repo dự án) của Jenkins:
    python .ci-checker/ci_check.py                      # tự đọc GIT_COMMIT, GIT_PREVIOUS_SUCCESSFUL_COMMIT, BRANCH_NAME, BUILD_URL...
    python ci_check.py --from abc123 --to HEAD --repo team/backend --dry-run

Mã thoát: 0 = sạch | 3 = có cảnh báo (Jenkins đánh dấu UNSTABLE) | 1 = vi phạm khi bật CI_STRICT
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import config
from gitea_client import GiteaClient, GiteaError
from jira_client import JiraClient, JiraError


def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


CI_STRICT = env_bool("CI_STRICT", False)              # commit không có mã issue hợp lệ => FAIL build
CI_JIRA_COMMENT = env_bool("CI_JIRA_COMMENT", True)   # bình luận danh sách commit + link build vào issue
CI_AUTO_TRANSITION = env_bool("CI_AUTO_TRANSITION", True)  # issue đang "To Do" có commit => chuyển In Progress
CI_IN_PROGRESS = os.environ.get("CI_IN_PROGRESS_STATUS", "In Progress")
CI_GITEA_STATUS = env_bool("CI_GITEA_STATUS", True)   # gắn trạng thái kiểm tra lên commit trong Gitea
CI_AI_REVIEW = env_bool("CI_AI_REVIEW", False)        # gửi diff + yêu cầu issue cho LLM nhận xét
CI_AI_MAX_DIFF = int(os.environ.get("CI_AI_MAX_DIFF", "12000"))
CI_MAX_COMMITS = int(os.environ.get("CI_MAX_COMMITS", "50"))
CI_IGNORE = re.compile(os.environ.get("CI_IGNORE_PATTERN", r"^(Merge |Revert |\[skip-jira\])"), re.I)
_keys = [k.strip().upper() for k in os.environ.get("CI_PROJECT_KEYS", config.JIRA_DEFAULT_PROJECT).split(",") if k.strip()]
KEY_RE = re.compile(rf"(?<![A-Za-z0-9])((?:{'|'.join(map(re.escape, _keys))})-\d+)(?![0-9])" if _keys
                    else r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]+-\d+)(?![0-9])", re.I)


# ---------------- Git ----------------
def git(*args: str) -> str:
    return subprocess.run(["git", "-c", "i18n.logOutputEncoding=utf-8", *args], capture_output=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def commit_range(frm: str | None, to: str) -> list[dict]:
    rng = to
    if frm:
        try:
            git("merge-base", "--is-ancestor", frm, to)
            rng = f"{frm}..{to}"
        except subprocess.CalledProcessError:
            frm = None  # lịch sử bị viết lại (force push) => chỉ kiểm commit cuối
    args = ["log", "--no-merges", f"--max-count={CI_MAX_COMMITS if frm else 1}",
            "--format=%H%x1f%an%x1f%ae%x1f%B%x1e", rng]
    out = []
    for rec in git(*args).split("\x1e"):
        if rec.strip():
            sha, name, email, msg = rec.strip("\n").split("\x1f", 3)
            out.append({"sha": sha, "author": name, "email": email, "message": msg.strip()})
    return out


def repo_from_url(url: str) -> str:
    path = re.sub(r"\.git$", "", url.rstrip("/"))
    path = re.split(r"[:/]", path)
    return "/".join(path[-2:])


# ---------------- Kiểm tra ----------------
def same_person(assignee: str, commit: dict) -> bool:
    m = next((x for x in config.MEMBERS if x["username"].lower() == assignee.lower()), None)
    if m and m.get("email") and m["email"].lower() == commit["email"].lower():
        return True
    cands = {assignee.lower(), config.USER_MAP.get(assignee, assignee).lower()}
    if m and m.get("email"):
        cands.add(m["email"].split("@")[0].lower())
    who = {commit["author"].lower(), commit["email"].split("@")[0].lower()}
    return bool(cands & who)


def ai_review(issue: dict, shas: list[str]) -> str | None:
    import llm
    diff = ""
    for sha in shas:
        diff += git("show", "--stat", "--patch", "--format=commit %h %s", sha)
        if len(diff) > CI_AI_MAX_DIFF:
            diff = diff[:CI_AI_MAX_DIFF] + "\n... (diff đã bị cắt bớt)"
            break
    prompt = (
        f"Yêu cầu công việc {issue['key']}: {issue['summary']}\n"
        f"Mô tả:\n{issue.get('description') or '(không có)'}\n\n"
        f"Thay đổi code:\n```\n{diff}\n```\n\n"
        "Hãy review ngắn gọn bằng tiếng Việt (tối đa 200 từ), dùng gạch đầu dòng kiểu Jira (*):\n"
        "* Mức độ đáp ứng yêu cầu (Đạt / Một phần / Chưa rõ) và lý do\n"
        "* Lỗi tiềm ẩn hoặc rủi ro bảo mật (nếu có)\n"
        "* Phần còn thiếu: test, xử lý lỗi, tài liệu\n"
        "Không khen chung chung. Không bịa nội dung không có trong diff."
    )
    return llm.chat(prompt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="frm", default=os.environ.get("GIT_PREVIOUS_SUCCESSFUL_COMMIT") or os.environ.get("GIT_PREVIOUS_COMMIT"))
    ap.add_argument("--to", default=os.environ.get("GIT_COMMIT", "HEAD"))
    ap.add_argument("--repo", default=os.environ.get("CI_REPO") or repo_from_url(os.environ.get("GIT_URL", "")))
    ap.add_argument("--branch", default=os.environ.get("BRANCH_NAME") or re.sub(r"^origin/", "", os.environ.get("GIT_BRANCH", "")))
    ap.add_argument("--dry-run", action="store_true", help="Chỉ in báo cáo, không ghi lên Jira/Gitea")
    a = ap.parse_args()

    build_url = os.environ.get("BUILD_URL", "")
    build_name = f"{os.environ.get('JOB_NAME', 'local')} #{os.environ.get('BUILD_NUMBER', '-')}"
    jira, gitea = JiraClient(), GiteaClient()

    commits = commit_range(a.frm, a.to)
    branch_keys = {k.upper() for k in KEY_RE.findall(a.branch or "")}
    issues: dict[str, dict | None] = {}
    violations, warnings, by_key = [], [], {}

    def issue(key):
        if key not in issues:
            try:
                issues[key] = jira.get_issue(key)
            except JiraError:
                issues[key] = None
        return issues[key]

    for c in commits:
        short, first = c["sha"][:10], c["message"].splitlines()[0][:100]
        if CI_IGNORE.search(c["message"]):
            continue
        keys = {k.upper() for k in KEY_RE.findall(c["message"])}
        if not keys and branch_keys:
            keys = branch_keys
            warnings.append(f"{short} \"{first}\": không ghi mã issue trong commit, dùng mã từ branch {a.branch}")
        if not keys:
            violations.append(f"{short} \"{first}\" ({c['author']}): không có mã issue Jira")
            continue
        for k in keys:
            i = issue(k)
            if not i:
                violations.append(f"{short}: {k} không tồn tại trên Jira (hoặc bot không có quyền xem)")
                continue
            by_key.setdefault(k, []).append(c)
            if i["status_category"] == "done":
                warnings.append(f"{short}: commit vào {k} đã ở trạng thái {i['status']}")
            if i["assignee"] and not same_person(i["assignee"], c):
                warnings.append(f"{short}: {c['author']} commit vào {k} được giao cho {i['assignee']} (kiểm tra user_map.json nếu cùng một người)")
            if not i["assignee"]:
                warnings.append(f"{k} chưa có người được giao")

    # ---------- Ghi kết quả ----------
    actions, reviews = [], {}
    for k, cs in by_key.items():
        i = issues[k]
        if CI_AUTO_TRANSITION and i["status_category"] == "new" and not a.dry_run:
            try:
                jira.transition(k, CI_IN_PROGRESS)
                actions.append(f"{k}: {i['status']} → {CI_IN_PROGRESS}")
            except JiraError as e:
                warnings.append(f"Không tự chuyển {k} sang {CI_IN_PROGRESS}: {e}")
        if CI_AI_REVIEW:
            try:
                reviews[k] = ai_review(i, [c["sha"] for c in cs])
            except Exception as e:
                warnings.append(f"AI review {k} lỗi: {e}")
        if CI_JIRA_COMMENT and not a.dry_run:
            lines = [f"*[Jenkins]* [{build_name}|{build_url}] — repo {a.repo}, branch {a.branch or '?'}"]
            for c in cs:
                lines.append(f"* [{c['sha'][:10]}|{config.GITEA_URL}/{a.repo}/commit/{c['sha']}] "
                             f"{c['message'].splitlines()[0][:120]} — _{c['author']}_")
            if reviews.get(k):
                lines += ["", "*AI review (tham khảo):*", reviews[k]]
            try:
                jira.add_comment(k, "\n".join(lines))
                actions.append(f"{k}: đã bình luận {len(cs)} commit")
            except JiraError as e:
                warnings.append(f"Không bình luận được vào {k}: {e}")

    state = "failure" if violations and CI_STRICT else "warning" if violations or warnings else "success"
    summary = (f"{len(commits)} commit, {len(by_key)} issue; "
               f"{len(violations)} vi phạm, {len(warnings)} cảnh báo")
    if CI_GITEA_STATUS and not a.dry_run and commits and a.repo:
        try:
            gitea.set_commit_status(a.repo, commits[0]["sha"], state, summary, build_url)
        except GiteaError as e:
            print(f"[!] {e}", file=sys.stderr)

    # ---------- Báo cáo ----------
    rep = [f"# Kiểm tra Jira — {build_name}", f"Repo `{a.repo}` · branch `{a.branch}` · {summary}", ""]
    for title, items in (("Vi phạm", violations), ("Cảnh báo", warnings), ("Đã thực hiện", actions)):
        if items:
            rep += [f"## {title}"] + [f"- {x}" for x in items] + [""]
    for k, r in reviews.items():
        rep += [f"## AI review {k}", r or "", ""]
    if not (violations or warnings):
        rep.append("Tất cả commit đều gắn với issue hợp lệ.")
    text = "\n".join(rep)
    print(text)
    Path("ci-jira-report.md").write_text(text, encoding="utf-8")

    sys.exit(1 if state == "failure" else 3 if state == "warning" else 0)


if __name__ == "__main__":
    main()
