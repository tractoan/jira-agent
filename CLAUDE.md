# jira-agent — ghi chú cho Claude Code

Repo gồm hai gói: `pm-agent/` (trợ lý trên máy người dùng, phần lớn ghi chú dưới đây) và `ci-checker/` (chạy trên Jenkins).
Đường dẫn bên dưới tính từ `pm-agent/` trừ khi ghi khác.

Trợ lý AI giúp Team Lead (quản lý dự án) / Leader (trưởng nhóm) / Scrum Master giao việc trên Jira và giám sát trên Gitea,
chat qua web (tiếng Việt). **Thuật ngữ công ty:** "Team Lead" = quản lý dự án (mã vai trò nội bộ `pm`), "Leader" = trưởng nhóm
quản lý nhóm thành viên (mã `lead`). Chữ hiển thị KHÔNG dùng "PM"; mã nội bộ giữ nguyên để cấu hình cũ vẫn chạy.
Tài liệu thiết kế đầy đủ: `docs/THIET_KE_HE_THONG.md` (đọc mục liên quan trước khi sửa). Hướng dẫn người dùng: `README.md`.
`ci-checker/` (chạy trên Jenkins, kiểm tra từng commit) có bản `jira_client.py` riêng, cũ hơn (chưa có `PROXY_BYPASS`, PI, sprint).

## Hạ tầng (không đổi được)
- Jira Server **7.10.2**: REST v2 + Agile `/rest/agile/1.0`, Basic auth. Trường Sprint của Jira 7 là chuỗi `...Sprint@x[id=..,state=..,name=..]`.
- Gitea API v1 (token). Mattermost API v4: tài khoản/mật khẩu **hoặc** `MM_TOKEN` (token ưu tiên). Confluence REST (Basic auth).
- LLM: Ollama `qwen3.6-27b` sau **LiteLLM** (OpenAI-compatible, tool calling). Server do người khác quản lý, chỉ có API key.
- Máy người dùng và Jenkins chạy **Windows**; hỗ trợ **Python 3.9 đến 3.13** (`config.PY_TESTED`; ngoài khoảng chỉ cảnh báo); mạng nội bộ có thể không có Internet.

## Quy ước bắt buộc
- Chỉ dùng thư viện chuẩn + `requests` + `reportlab` (chỉ để tạo file PDF, import trong hàm của `exports.py`; giữ `<5` vì 5.x không chạy
  trên Python 3.9). Web là `http.server` (không framework); giao diện là một file `static/index.html`.
- Mọi module có `from __future__ import annotations`; không dùng cú pháp mới hơn 3.9 (match, `X | Y` ngoài annotation...).
- Đọc / ghi file bằng UTF-8 (`.env` đọc utf-8-sig). File `.bat` dùng CRLF, chú thích không dấu, có `chcp 65001`.
- Chuỗi hiển thị cho người dùng, mô tả công cụ, system prompt: **tiếng Việt**.
- Thao tác ghi (Jira, Mattermost, danh bạ, lịch, `.env`) phải đi qua `prepare` → khung xác nhận. `--report` chỉ đọc.
  Ngoại lệ cá nhân không cần xác nhận: ghi chú (`notes.json`), nhiệm vụ quan trọng (`important.json`), `ui_settings`.
- **Mật khẩu không bao giờ đi qua LLM**: lệnh `/confluence ...` xử lý tại máy (`web.local_command`), lịch sử che `••••••••`.
- Không commit: `.env`, `user_map.json`, `notes.json`, `directory.cache.json`, `schedule_state.json`, `sprint_calendar.json`, `important.json`, `exports/`.

## Cấu trúc chính
- `agent.py`: system prompt (tính ngày mỗi cuộc trò chuyện), vòng lặp tool-calling (tối đa 12 bước), gộp nhiều thao tác ghi
  trong một lượt thành **một** xác nhận (`_run_batch`).
- `tools.py`: bảng `TOOLS` (56 công cụ; cờ `write`, `prepare`, `refresh_prompt`, `mm`). Hàm phụ phải định nghĩa **trước**
  bảng `TOOLS`. Ngoại lệ điều khiển: `ResolveError` (trả ứng viên để LLM hỏi lại), `NoChange` (bỏ qua xác nhận),
  `roles.PolicyError` (chặn theo vai trò).
- `directory.py` (+ `sync_directory.py`): danh bạ project / sản phẩm / nhóm / người / repo / kênh / value stream;
  `directory.cache.json` tự đồng bộ, `directory.json` khai báo tay, gộp theo khoá; khớp tên mờ không dấu (`norm`).
- `roles.py`: vai trò `sm` / `pm` (Team Lead) / `lead` (Leader) / `dev` (`canon_role` nhận cả `teamlead`, `leader`…), phạm vi
  giám sát, bảng `POLICY` (allow / warn / deny).
- `jira_client.py`, `gitea_client.py`, `mattermost_client.py`, `notify.py`, `notes.py`, `confluence_client.py`,
  `sprint_calendar.py` (lịch PI/Iteration: PI2 + Iteration 3 = Sprint 2.3), `value_streams.py`, `scheduler.py` (lịch nhắc),
  `important.py` (nhiệm vụ quan trọng, lịch nhắc cho từng việc, quy tắc tự cập nhật theo chu kỳ phút),
  `exports.py` (file PDF bằng reportlab: `export_pdf` / nút Tải PDF → `exports/<id>.json` + `.pdf` → tải `/export/<id>.pdf`;
  font tiếng Việt tự dò hoặc `PDF_FONT`).
- `web.py` + `static/index.html`: Trò chuyện luôn ở nửa trái, các tab Nhiệm vụ quan trọng / Tự động hoá / Giám sát / Scrum ở nửa phải (thanh kéo `#splitter`; ≤ 720 px chuyển tab như cũ). `main.py`: CLI, `--report`, `--run-schedules`.

## Những điểm dễ sai
- **Program Increment và Sprint là hai trường khác nhau, và không phải project nào cũng dùng.** Không tự hỏi; project không
  dùng thì "bỏ qua" (ghi rõ trên khung xác nhận) chứ không chặn tạo issue. PI tương đối ("PI hiện tại / tới") quy đổi theo
  lịch sprint Confluence, không theo trường Sprint của Jira.
- Start date / End date là custom field (Jira 7 không có sẵn); trường không có trên Screen thì ghi lại không kèm và cảnh báo.
- Biến môi trường không được kết thúc bằng `_PROXY` (requests hiểu nhầm là proxy) — dùng `PROXY_BYPASS`.
- `PERFORMANCE_WARNINGS` **mặc định false** (`config.perf_warnings()`, chỉ bật khi `true`): khi tắt không đưa số liệu / xếp hạng hiệu suất theo từng người vào
  dữ liệu trả cho LLM hay giao diện; tính năng mới có tổng hợp theo người phải tôn trọng cờ này.
- Điều kiện lọc việc gõ tự nhiên: `tools._condition_jql(text, projects)` (mẫu sẵn → giá trị thật của project qua
  `JiraClient.jql_values` / `_match_jira_value`). Không để LLM tự đoán tên loại / trường; mơ hồ thì trả `options` để hỏi lại.
- Mã project đưa vào JQL phải qua `resolve_project` / `check_project_key` (kiểm với `jira.visible_projects`); thao tác BỎ
  project dùng `_resolve_for_remove` để gỡ được mã sai. Phạm vi mặc định lọc trước project không xem được (`_split_visible`),
  không để một project lỗi làm hỏng cả tab. Thông báo lỗi trên giao diện dùng `quiet()` (gọn, bấm mới xem chi tiết).
- Vòng nền (`important.tick`, `scheduler.tick`): mỗi bước phải chạy độc lập, lỗi một bước (vd Mattermost) không được chặn
  các bước khác; ghi lỗi để hiện trên giao diện chứ không chỉ `print`.
- Lịch nhắc: tính theo ngày làm việc, gửi bù trong `SCHEDULE_GRACE_HOURS`, chống gửi trùng bằng `schedule_state.json` + khoá.

## Kiểm thử
Chưa có bộ test chính thức. Cách đã dùng: dựng server giả (`http.server`) cho Jira / Confluence / Mattermost, giả LLM bằng
cách thay `agent.LLM`, chạy hàm `prep_*` / công cụ trực tiếp; giao diện kiểm bằng Playwright. Chạy thử trên **mọi** phiên bản
3.9, 3.10, 3.11, 3.12, 3.13 (cài `requirements.txt` vào venv trống cho từng bản). Sau khi sửa, cập nhật README, `.env.example` và `docs/THIET_KE_HE_THONG.md` (thêm dòng lịch sử phiên bản; hiện tại v1.30).
