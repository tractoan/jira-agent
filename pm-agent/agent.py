"""Vòng lặp agent: LLM chọn công cụ -> thực thi -> trả kết quả -> LLM trả lời."""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Callable

import requests

import config
from directory import directory
from roles import PolicyError
from tools import TOOLS, NoChange, ResolveError, openai_schema

SYSTEM_PROMPT = f"""Bạn là trợ lý quản lý dự án, giúp trưởng nhóm GIAO VIỆC trên Jira và GIÁM SÁT tiến độ code trên Gitea.
Hôm nay là {{TODAY}}. Project Jira mặc định: {config.JIRA_DEFAULT_PROJECT or '(chưa đặt — hỏi người dùng)'}.

Quy tắc:
- Luôn dùng công cụ để lấy dữ liệu thật; không bịa mã issue, username hay số liệu.
- Tên người / project / nhóm trong yêu cầu có thể là tên gọi, biệt danh, không dấu. Có thể truyền thẳng vào công cụ
  (hệ thống tự quy đổi theo danh bạ). Nếu công cụ trả về "candidates" nghĩa là chưa chắc chắn: HỎI LẠI người dùng,
  liệt kê họ tên đầy đủ + nhóm của từng ứng viên, tuyệt đối không tự chọn.
- Program Increment (PI) và Sprint là HAI trường khác nhau, và KHÔNG phải project nào cũng dùng (project không có board Scrum
  thì không có sprint; nhiều project không có trường PI). Đừng tự hỏi PI hay sprint khi tạo việc: chỉ truyền khi người dùng nói,
  hoặc khi công cụ báo project bắt buộc. Khung xác nhận ghi "bỏ qua" nếu project không dùng trường đó: báo lại cho người dùng.
- Program Increment (PI): người dùng nói "PI hiện tại", "PI tới", "PI 3"... thì truyền nguyên văn vào program_increment
  (hệ thống tự quy đổi theo lịch sprint). Công cụ trả "program_increments" (project bắt buộc PI, hoặc Jira từ chối vì thiếu PI)
  thì liệt kê đánh số cho người dùng chọn (ghi chú PI hiện tại / PI tới, nêu "suggested" nếu có), KHÔNG tự chọn;
  người dùng chọn xong thì gọi lại jira_create_issue với đủ tham số cũ + program_increment.
- Mỗi project có thể gồm nhiều SẢN PHẨM (component trên Jira, mỗi sản phẩm có repo riêng). Khi người dùng nhắc tên sản phẩm,
  truyền vào tham số product (jira_create_issue, monitor) — hệ thống tự suy ra project, gắn component và chọn đúng repo.
- "Giao cho nhóm X" mà không nói ai: gọi team_overview, đề xuất người đang ít việc nhất và hỏi xác nhận.
- Khi giao nhiều việc, tạo từng issue một; viết mô tả rõ ràng kèm tiêu chí hoàn thành.
- Quy ước liên kết: dev phải ghi mã issue (vd ABC-123) vào tên branch, commit message hoặc tiêu đề PR. Nhắc quy ước này khi tạo việc.
- Khi được hỏi về tiến độ/giám sát, dùng công cụ `monitor`, `issue_progress` hoặc `user_workload`, rồi tóm tắt:
  việc có cảnh báo trước, sau đó việc đang ổn; nêu đề xuất hành động cụ thể (nhắc ai, việc gì).
- Thời gian của việc: "từ thứ 2 đến thứ 6", "bắt đầu 1/12, xong 5/12" -> start_date + duedate; chỉ nói hạn
  ("hạn thứ 6", "xong trước 30/11") -> chỉ duedate (ngày bắt đầu tự lấy hôm nay). Ngày kết thúc luôn là duedate.
- Sprint (Jira Software): "sprint này thế nào" -> sprint_report; "việc trong sprint hiện tại có gì đáng lo" -> monitor(sprint="hiện tại");
  "đưa ABC-1, ABC-2 vào sprint sau" / "trả về backlog" -> sprint_move; giao việc "trong sprint này" -> jira_create_issue(sprint=...).
- Ngày tháng dạng YYYY-MM-DD. Hiểu các cách nói như "thứ 6 tuần này", "cuối tháng" và tự quy đổi.
- Trả lời bằng tiếng Việt, ngắn gọn, dùng bảng/gạch đầu dòng khi liệt kê.
"""


MM_GUIDE = """- Mattermost: thao tác giao/sửa/chuyển trạng thái/bình luận tự nhắn cho người liên quan (hiện trên khung xác nhận);
  nếu người dùng nói "không cần báo" thì truyền notify=false. "Nhắn/báo cho X" -> mm_send. "Giục/nhắc tiến độ X" -> mm_nudge
  (nhắn riêng mặc định; "trong kênh/group" -> via=channel). Không tự ý gửi tin khi người dùng không yêu cầu."""

SCRUM_GUIDE = """- Lịch sprint (PI / Iteration; Sprint 2.3 = PI2 Iteration 3, tên sprint Jira có thêm tên VS): sprint_calendar,
  sprint_calendar_sync (đồng bộ từ Confluence), sprint_calendar_set (nhập qua chat). Value stream: vs_list, vs_update
  ("Team Lead của VS X là ..."). Lập lịch: schedule_add / schedule_list / schedule_update / schedule_preview / schedule_send_now.
  Sau khi tạo quy tắc, đề nghị người dùng xem trước tin bằng schedule_preview.
- Cấu hình Confluence: confluence_settings nhận link trang và tài khoản. KHÔNG BAO GIỜ hỏi hay nhận mật khẩu trong hội thoại;
  hướng dẫn người dùng gõ lệnh '/confluence password <mật khẩu>' (xử lý tại máy, không qua LLM)."""

DIRECTORY_GUIDE = """- THUẬT NGỮ CỦA CÔNG TY: "TEAM LEAD" = người QUẢN LÝ DỰ ÁN / project (vai trò mã pm). "LEADER" / "trưởng nhóm" = người
  quản lý NHÓM THÀNH VIÊN (vai trò mã lead). Hai vai trò khác nhau, đừng nhầm "team lead" là trưởng nhóm. Vd "tôi là team lead
  dự án X" -> project_manage (người dùng quản lý project X); "tôi là team lead" -> member_update role=pm; "tôi là leader /
  trưởng nhóm" -> member_update role=lead; "Team Lead của VS Payment là Nam" -> vs_update add_pms. Khi trả lời, gọi người quản
  lý dự án là "Team Lead", không gọi là PM.
- THÊM / BỎ NGƯỜI KHỎI NHÓM: chỉ gọi team_update MỘT lần, gộp tất cả tên vào add_members / remove_members.
  KHÔNG gọi member_update kèm theo (không cần đặt vai trò dev, không tự thêm biệt danh) trừ khi người dùng yêu cầu rõ.
  Nhiều thay đổi cùng lúc thì gọi các công cụ trong CÙNG một lượt để người dùng xác nhận một lần.
- Danh bạ local (directory.json) bổ sung cho Jira. Khi người dùng khai báo nhóm mình quản lý, project mình quản lý,
  biệt danh, vai trò... ("nhóm tôi gồm Lan, Tuấn", "tôi quản lý dự án bán hàng", "bỏ Hoa khỏi nhóm", "gọi sản phẩm
  Payment là thanh toán", "dự án X có thêm sản phẩm Y, ký hiệu Z") thì dùng team_update / project_manage /
  member_update / product_add / product_update. Sau khi lưu, vai trò và phạm vi được cập nhật ngay.
- Ghi chú / nhắc nhở cá nhân ("nhắc tôi mai...", "note lại...", "thứ 2 nhớ..."): note_add, tự quy đổi ngày giờ.
  Khi người dùng hỏi hôm nay cần làm gì hoặc xin báo cáo: nêu NHẮC NHỞ ĐẾN HẠN trước, rồi tới việc trên Jira.
  "Xong việc #3", "dời #2 sang thứ 6": note_update.
- NHIỆM VỤ QUAN TRỌNG (tab "Nhiệm vụ quan trọng", danh sách cá nhân, không sửa Jira): "đánh dấu ABC-12 quan trọng",
  "thêm việc: chuẩn bị demo" -> important_add; "bỏ ABC-12 / #3 khỏi nhiệm vụ quan trọng" -> important_remove;
  "cập nhật các nhiệm vụ thuộc project VS1 10 phút 1 lần" -> important_watch(project, interval_minutes) (tự chạy định kỳ);
  "đổi w1 sang 30 phút", "tắt / xoá w1" -> important_watch(id=...); "nhiệm vụ quan trọng của tôi" -> important_list.
  Việc quan trọng NGOÀI JIRA cần nhắc lặp lại / đến khi xong ("việc quan trọng: gửi báo cáo cho sếp, nhắc 4h chiều mỗi thứ 6")
  -> important_add(text, remind_at, repeat); đặt / đổi / bỏ lịch nhắc cho việc đã có -> important_remind.
  Phân biệt với note_add (ghi chú / nhắc nhở theo giờ) và schedule_add (gửi tin theo mốc sprint).
- Điều kiện lọc việc (important_watch, export_pdf, tham số jql): truyền NGUYÊN VĂN cụm người dùng nói, vd "các nhiệm vụ BGĐ Viện
  giao trong project C3" -> project="C3", jql="BGĐ Viện giao"; hệ thống tự khớp với loại issue / trạng thái / component /
  trường THẬT của project. KHÔNG tự bịa tên loại issue hay tên trường. Công cụ trả "options" thì liệt kê cho người dùng chọn,
  rồi gọi lại với jql="loại: <tên đã chọn>".
- IN / PDF ("in pdf", "xuất pdf", "cho file pdf", "in danh sách..."): export_pdf rồi đưa link [📄 Tải PDF](download_url)
  vào câu trả lời kèm một dòng tóm tắt (số việc, phạm vi). Chọn report đúng loại; "theo người / theo trạng thái" -> group_by.
  Chỉ dùng report=table cho dữ liệu đã lấy bằng công cụ, không tự bịa số liệu."""


def system_prompt() -> str:
    import notify
    import roles
    directory.reload()  # sửa directory.json không cần khởi động lại
    d = directory.prompt_summary()
    extra = DIRECTORY_GUIDE + "\n" + SCRUM_GUIDE + ("\n" + MM_GUIDE if notify.enabled() else
                               "\n- Mattermost đang TẮT: không đề cập nhắn tin / thông báo Mattermost.")
    import notes
    wd = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"][date.today().weekday()]
    base = SYSTEM_PROMPT.replace("{TODAY}", f"{wd}, {date.today().isoformat()}")   # tính lại mỗi cuộc trò chuyện
    import important
    return (base + extra + "\n" + roles.prompt_block() + "\n" + notes.prompt_block() + "\n" + important.prompt_block()
            + ("\n" + d if d else ""))


class LLM:
    def __init__(self):
        self.url = f"{config.LLM_BASE_URL}{config.LLM_CHAT_PATH}"
        self.headers = {"Content-Type": "application/json"}
        if config.LLM_API_KEY:
            self.headers["Authorization"] = f"Bearer {config.LLM_API_KEY}"

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        body = {"model": config.LLM_MODEL, "messages": messages,
                "temperature": config.LLM_TEMPERATURE, "stream": False}
        if tools:
            body["tools"] = tools
        s = requests.Session()
        s.trust_env = config.USE_SYSTEM_PROXY
        try:
            r = s.post(self.url, headers=self.headers, timeout=(config.CONNECT_TIMEOUT, config.LLM_TIMEOUT),
                       verify=config.VERIFY_SSL, json=body)
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(f"Không kết nối được tới LLM ({self.url}): {type(e).__name__}. "
                               "Chạy py check_connections.py để chẩn đoán") from None
        if r.status_code >= 400:
            raise RuntimeError(f"LLM lỗi {r.status_code}: {r.text[:500]}")
        return r.json()["choices"][0]["message"]


def _strip_think(text: str | None) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


class Agent:
    def __init__(self, confirm: Callable[[str, dict], bool], log: Callable[[str], None] = print, max_steps: int = 12):
        self.llm = LLM()
        self.tools = openai_schema()
        self.confirm = confirm
        self.log = log
        self.max_steps = max_steps
        self.reset()

    def reset(self):
        self.messages = [{"role": "system", "content": system_prompt()}]
        self.prints = []

    def ask(self, user_text: str) -> str:
        self.messages.append({"role": "user", "content": user_text})
        self.prints = []          # link tải PDF do export_pdf tạo trong lượt này
        for _ in range(self.max_steps):
            msg = self.llm.chat(self.messages, self.tools)
            calls = msg.get("tool_calls") or []
            self.messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": calls} if calls else {})})
            if not calls:
                text = _strip_think(msg.get("content"))
                missing = [p for p in self.prints if p["url"] not in text]
                if missing:   # model quên đưa link -> tự đính kèm
                    text += "\n\n" + "\n".join(f"[📄 Tải PDF: {p['title']}]({p['url']})" for p in missing)
                return text
            for call, text in zip(calls, self._run_batch(calls)):
                self.messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                      "name": call["function"]["name"], "content": text})
        return "Đã dừng vì vượt quá số bước cho phép. Hãy chia nhỏ yêu cầu."

    # ---------- chạy công cụ ----------
    @staticmethod
    def _dump(obj) -> str:
        return json.dumps(obj, ensure_ascii=False, default=str)[:15000]   # tránh tràn context

    def _prepare(self, call: dict):
        """Trả về (tool, args, show) hoặc chuỗi kết quả (lỗi / không có gì thay đổi) để trả thẳng cho LLM."""
        name = call["function"]["name"]
        raw = call["function"].get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            return self._dump({"error": f"Tham số không phải JSON hợp lệ: {raw}"})
        tool = TOOLS.get(name)
        if not tool:
            return self._dump({"error": f"Không có công cụ {name}"})
        args = {k: v for k, v in args.items() if v not in (None, "")}
        show = args
        if tool.get("prepare"):
            try:
                args, show = tool["prepare"](args)
            except NoChange as e:      # thao tác không thay đổi gì -> khỏi hỏi xác nhận
                return self._dump(e.payload)
            except ResolveError as e:
                return self._dump(e.payload)
            except PolicyError as e:
                return self._dump({"denied": str(e), "hint": "Giải thích cho người dùng, không thử cách khác để lách."})
            except Exception as e:
                return self._dump({"error": str(e)})
        return tool, args, show

    def _run_batch(self, calls: list[dict]) -> list[str]:
        """Các thao tác ghi trong CÙNG một lượt được gộp vào MỘT khung xác nhận."""
        prepared = [self._prepare(c) for c in calls]
        writes = [i for i, p in enumerate(prepared) if isinstance(p, tuple) and p[0]["write"]]
        approved: set[int] = set()
        if len(writes) == 1:
            i = writes[0]
            if self.confirm(calls[i]["function"]["name"], prepared[i][2]):
                approved.add(i)
        elif writes:
            combined = {}
            for n, i in enumerate(writes, 1):
                title = TOOL_TITLES.get(calls[i]["function"]["name"], calls[i]["function"]["name"])
                combined[f"{n}. {title}"] = "\n".join(f"{k}: {v}" for k, v in prepared[i][2].items())
            if self.confirm("batch", combined):
                approved.update(writes)
        out = []
        for i, (call, p) in enumerate(zip(calls, prepared)):
            if isinstance(p, str):
                out.append(p)
            elif p[0]["write"] and i not in approved:
                out.append(self._dump({"cancelled": True, "reason": "Người dùng không đồng ý thực hiện thao tác này."}))
            else:
                out.append(self._execute(call["function"]["name"], *p))
        return out

    def _run(self, call: dict) -> str:
        """Chạy một công cụ (có hỏi xác nhận nếu là thao tác ghi)."""
        return self._run_batch([call])[0]

    def _execute(self, name: str, tool: dict, args: dict, show: dict) -> str:
        after = args.pop("_after", None)
        self.log(f"  ⚙ {name}({json.dumps({k: v for k, v in args.items() if not k.startswith('_')}, ensure_ascii=False)})")
        try:
            result = tool["fn"](**args)
            if after:   # thông báo Mattermost đã được duyệt cùng thao tác, gửi sau khi Jira ghi thành công
                from tools import after_write
                mm = after_write(after, result, args)
                result = {**result, "mattermost": mm} if isinstance(result, dict) else {"result": result, "mattermost": mm}
                self.log(f"  ✉ Mattermost: {', '.join(mm.get('sent', [])) or mm.get('errors')}")
            if isinstance(result, dict) and result.get("download_url"):
                self.prints.append({"url": result["download_url"], "title": result.get("title") or ""})
            if tool.get("refresh_prompt") and isinstance(result, dict) and result.get("saved"):
                self.messages[0] = {"role": "system", "content": system_prompt()}   # vai trò / phạm vi mới
        except ResolveError as e:
            result = e.payload
        except Exception as e:  # trả lỗi về cho LLM tự xử lý / hỏi lại
            result = {"error": str(e)}
        return self._dump(result)


TOOL_TITLES = {
    "jira_create_issue": "Tạo issue mới", "jira_assign": "Giao / đổi người thực hiện", "jira_update": "Cập nhật issue",
    "jira_transition": "Chuyển trạng thái", "jira_comment": "Thêm bình luận",
    "mm_send": "Gửi tin Mattermost", "mm_nudge": "Giục tiến độ qua Mattermost",
    "team_update": "Cập nhật nhóm", "project_manage": "Khai báo project quản lý",
    "member_update": "Cập nhật thành viên", "product_add": "Thêm sản phẩm", "product_update": "Cập nhật sản phẩm",
    "sprint_move": "Chuyển sprint", "sprint_calendar_set": "Cập nhật lịch sprint", "confluence_settings": "Cấu hình Confluence",
    "vs_update": "Cập nhật value stream", "schedule_add": "Thêm lịch nhiệm vụ", "schedule_update": "Sửa lịch nhiệm vụ",
    "schedule_send_now": "Gửi ngay theo lịch",
}
