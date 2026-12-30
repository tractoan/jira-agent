"""Value Stream (VS): danh sách VS, Team Lead của từng VS, tìm sprint Jira của VS theo mã sprint (vd 2.3).

Khai báo trong directory.json (qua chat bằng vs_update, hoặc sửa tay):
  "value_streams": [{"name": "Payment", "code": "PAY", "aliases": ["thanh toán"], "pms": ["hoapm"],
                     "projects": ["ABC"], "sprint_match": ["VS Payment", "PAY"], "channel": "vs-payment"}]
Sprint Jira thuộc VS khi tên sprint chứa một trong: sprint_match / code / name / aliases, VÀ chứa mã sprint (2.3).
"""
from __future__ import annotations

import re

import sprint_calendar
from directory import directory, norm


def all_vs() -> list[dict]:
    return directory.data.get("value_streams", [])


def get(name: str) -> dict | None:
    q = norm(name or "")
    for v in all_vs():
        if q in {norm(v["name"]), norm(v.get("code") or ""), *[norm(a) for a in v.get("aliases", [])]} - {""}:
            return v
    ranked = sorted(((v, directory._score(name, [v["name"], v.get("code") or "", *v.get("aliases", [])], set()))
                     for v in all_vs()), key=lambda t: -t[1])
    return ranked[0][0] if ranked and ranked[0][1] >= 0.85 and (len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= 0.08) else None


def tokens(v: dict) -> list[str]:
    xs = v.get("sprint_match") or [v["name"], v.get("code") or "", *v.get("aliases", [])]
    return [x.lower() for x in xs if x and len(x) >= 2]


def _name_has(token: str, sprint_name: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", sprint_name.lower()) is not None


class SprintIndex:
    """Gom sprint của mọi board Scrum (hoặc board của project VS) một lần cho cả lượt chạy."""

    def __init__(self, jira, states: str = "active,future,closed"):
        self.jira, self.states, self._by_project, self._all = jira, states, {}, None

    def sprints(self, projects: list[str] | None) -> list[dict]:
        if projects:
            out = []
            for p in projects:
                if p not in self._by_project:
                    self._by_project[p] = self.jira.project_sprints(p, self.states)
                out += self._by_project[p]
            return out
        if self._all is None:
            seen, self._all = set(), []
            for b in self.jira.boards():
                if b.get("type") not in (None, "scrum"):
                    continue
                for sp in self.jira.board_sprints(b["id"], self.states):
                    if sp["id"] not in seen:
                        seen.add(sp["id"])
                        self._all.append({**sp, "board_name": b["name"]})
        return self._all

    def for_vs(self, v: dict, code: str) -> list[dict]:
        rx = sprint_calendar.code_regex(code)
        return [s for s in self.sprints(v.get("projects")) if rx.search(s["name"])
                and any(_name_has(t, s["name"]) for t in tokens(v))]
