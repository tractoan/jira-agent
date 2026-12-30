# Tài liệu thiết kế: Hệ thống trợ lý AI quản lý công việc Jira + Gitea

| | |
|---|---|
| Phiên bản | 1.14 (Program Increment khi tạo / sửa issue) |
| Ngày | 11/12/2026 |
| Thành phần | `pm-agent` (trợ lý quản lý), `ci-checker` (kiểm tra commit trên Jenkins) |
| Hạ tầng | Jira Server 7.10.2, Confluence, Gitea, Jenkins, Mattermost, LiteLLM → Ollama (qwen3.6-27b), Windows |

**Lịch sử thay đổi**

| Phiên bản | Nội dung |
|---|---|
| 1.0 | Kiến trúc hai thành phần (pm-agent, ci-checker); giao việc, giám sát, web, báo cáo sáng, triển khai Windows; danh bạ tự đồng bộ; vai trò người dùng |
| 1.1 | Tầng sản phẩm: Project → Sản phẩm (Component Jira) → Repo |
| 1.2 | Mattermost: thông báo thay đổi task, nhắn tin, giục tiến độ |
| 1.30 | Thuật ngữ công ty: vai trò quản lý dự án gọi là **Team Lead** (mã nội bộ vẫn `pm`), trưởng nhóm quản lý nhóm thành viên gọi là **Leader** (mã `lead`); đổi mọi chữ "PM" / "Project Manager" hiển thị (giao diện, tin nhắn, mô tả công cụ, system prompt, tài liệu, PDF); `roles.canon_role` nhận `teamlead` / `team lead` / `tl` → `pm`, `leader` / `trưởng nhóm` → `lead` (ME_ROLE, `role` trong danh bạ, `member_update`); system prompt dặn không nhầm "team lead" với trưởng nhóm |
| 1.29 | Tab Giám sát **luôn hiện việc của các project xem được**: `monitor` lọc TRƯỚC các project quản lý không xem được (`_split_visible` theo `visible_projects`) rồi mới dựng JQL phạm vi; `_search_tolerant` còn làm lưới an toàn; kết quả có `skipped_projects` (mã + nơi khai báo) và ghi chú ngắn. Giao diện: thông báo lỗi / bỏ qua **thu gọn** (`details.quiet`: một dòng nhỏ, bấm mới xem chi tiết) ở dòng phạm vi giám sát, lỗi tải bảng, lỗi quy tắc tự cập nhật, lỗi vòng nền, lỗi lịch nhắc |
| 1.28 | **Kiểm tra mã project với Jira** (lỗi "The value … does not exist for the field 'project'"): `JiraClient.visible_projects` (cache 10 phút), `project_by_key` (mã cũ sau khi đổi mã); `tools.check_project_key` gắn vào `resolve_project` (cả khi danh bạ chưa đồng bộ — chữ gõ tự do không còn đi thẳng vào JQL) và các project của value stream; mã sai → `ResolveError(missing_project)` kèm project gần giống và nơi khai báo (`_where_declared`). `JiraError.missing_projects` + lời giải thích tiếng Việt; phạm vi giám sát / PDF mặc định bỏ mã sai và ghi chú (`_search_tolerant`, `_drop_projects`); lỗi quy tắc tự cập nhật rõ ràng; gỡ được mã sai khỏi nhóm / VS / project quản lý (`_resolve_for_remove`, `vs_update.remove_projects`); `check_connections.py` có mục "Mã project trong danh bạ" |
| 1.27 | Sửa: xoá quy tắc tự cập nhật rồi tạo lại quy tắc giống hệt mà các việc từng bấm "Bỏ" không quay lại (danh sách chặn chung, không mất khi xoá quy tắc). Nay danh sách chặn tính theo từng quy tắc (`excluded[id]`), xoá quy tắc thì hết chặn, có nút "Thêm lại việc đã bỏ" trên bảng quy tắc; mã quy tắc không dùng lại; tự chuyển đổi file cũ |
| 1.26 | **Khớp điều kiện với dữ liệu thật của Jira**: cụm không có trong mẫu sẵn (vd "BGĐ Viện giao") được so với danh mục giá trị của project — loại issue, trạng thái, component, phiên bản, độ ưu tiên, giá trị trường tuỳ chỉnh dạng chọn (`JiraClient.jql_values`, cache 10 phút) — bằng độ phủ từ không dấu (`tools._match_jira_value`) → `issuetype = "Phiếu giao việc từ BGĐ Viện"`; khớp nhiều giá trị ngang nhau → `options` để chọn (form: nút chọn; chat: hỏi lại), cú pháp chính xác `loại: X`, `<tên trường>: X`; dùng cho quy tắc tự cập nhật và `export_pdf`; system prompt dặn truyền nguyên văn cụm, không bịa tên loại |
| 1.25 | **Sửa lỗi quy tắc tự cập nhật không chạy**: trước đây vòng nền chạy nhắc nhở → quy tắc → làm mới trong một khối, nên một lỗi ở bước nhắc nhở (vd Mattermost lỗi) làm mọi quy tắc bị bỏ qua mãi; nay mỗi bước / mỗi quy tắc chạy độc lập (`important._step`), lỗi ghi vào `LOOP.errors`. Trạng thái vòng nền (`loop_status`: lần kiểm tra gần nhất, lỗi) hiện trên tab Tự động hoá; tab tự tải lại 30 giây; chạy quy tắc cập nhật mốc "Cập nhật lúc". **Nhập gần đúng** cho form quy tắc: project / value stream gõ gần đúng, không chắc thì trả ứng viên (cả VS) để bấm chọn, có gợi ý (datalist); điều kiện tiếng Việt tự nhiên → JQL (`tools._condition_jql`), JQL thật giữ nguyên; nút **Kiểm tra** (`op=rule_preview` → `important_watch_preview`: điều kiện đã hiểu, JQL, số việc khớp, mẫu) |
| 1.24 | `PERFORMANCE_WARNINGS` **mặc định `false`** (tắt cảnh báo hiệu suất theo từng người); chỉ bật khi đặt `true` / `1` / `yes` / `on` |
| 1.23 | `PERFORMANCE_WARNINGS=false` tắt cảnh báo / so sánh / xếp hạng hiệu suất theo từng người: `_member_summary` bỏ số cảnh báo, quá hạn, commit gần nhất và xếp theo tên; `ROLE_GUIDE_NO_PERF` (Team Lead, trưởng nhóm) + luật `NO_PERF_RULE` trong system prompt (cả báo cáo sáng); thẻ thành viên và gợi ý nhanh trên web (`/api/me` → `ui.perf_warnings`). Cờ trên từng việc giữ nguyên |
| 1.22 | Tab Nhiệm vụ quan trọng: **sắp xếp** theo thời hạn / người làm (dòng tiêu đề từng người); **lọc theo hạn** nhiều lựa chọn (quá hạn / sắp đến hạn / chưa đến hạn / không có hạn), "sắp đến hạn" = trong `IMPORTANT_SOON_DAYS` ngày (mặc định 7), bấm ô số liệu để lọc nhanh, nhớ lựa chọn; cột **Nguồn** ghi rõ Jira (thêm thủ công / tự cập nhật wN) hay thêm thủ công ngoài Jira; cột **Comment mới nhất** lấy từ Jira (`JiraClient.search(..., with_comment=True)`, `last_comment`); `important.select()` dùng chung cho chat (`important_list(due, sort)`), PDF (`export_pdf(report=important, due, sort)`) và giao diện |
| 1.21 | Hỗ trợ **Python 3.9 đến 3.13**: đã chạy thử đầy đủ trên 3.9.25, 3.10.20, 3.11.15, 3.12.13, 3.13.18 (cài `requirements.txt` vào môi trường trống, biên dịch, import mọi module của pm-agent và ci-checker, các bài kiểm thử nhiệm vụ quan trọng / nhắc nhở / xuất PDF, PDF nhiều trang, khởi động web); `config.PY_TESTED` + `python_warning()` cảnh báo (không chặn) khi chạy ngoài khoảng, in ở web, CLI và `check_connections.py`; `tai-thu-vien-py39.bat` chỉ nhận phiên bản 3.9–3.13 và đã tải thử được bản Windows 64-bit cho cả 5 phiên bản |
| 1.20 | **File PDF tạo ở máy chủ** bằng thư viện **reportlab** (thay in qua trình duyệt): `exports.render_pdf` dựng A4 ngang (dải tiêu đề, ô số liệu tô màu theo mức độ, bảng lặp hàng tiêu đề, dòng xen màu, cờ đỏ / cam, trạng thái và hạn tô màu, đầu trang thu gọn từ trang 2, chân trang nguồn + "Trang x / y"); tải tại `/export/<id>.pdf` (tên file không dấu); nút **⬇ Tải PDF** trên tab Nhiệm vụ quan trọng / Giám sát / Scrum gửi đúng bảng đang hiển thị lên `POST /api/pdf`; `export_pdf` trả `download_url`; font TrueType tiếng Việt tự dò (Segoe UI / Arial / Tahoma / DejaVu…) hoặc `PDF_FONT`; `check_connections.py` và `cai-offline.bat` kiểm tra tạo PDF; `requirements.txt` thêm `reportlab>=4.1,<5`; `tai-thu-vien-py39.bat <phiên bản Python>` tải bản Windows 64-bit (pillow không có bản thuần Python) |
| 1.19 | **In / PDF từ chat**: công cụ `export_pdf` (report = `issues` / `monitor` / `important` / `sprint` / `table`; lọc project / value stream / sản phẩm / nhóm / người / sprint / JQL / trạng thái; `group_by`), lưu `exports/<id>.json` (30 ngày), trang `/print/<id>` dựng sẵn để In / Lưu PDF; agent tự đính link nếu model quên; nút **In / Lưu PDF** trên tab Giám sát (in đúng bộ lọc đang chọn); hàm chung `_projects_of` (project hoặc value stream); 56 công cụ |
| 1.18 | Nút **In / Lưu PDF** trên tab Nhiệm vụ quan trọng và tab Scrum: bản in riêng (`@media print`, A4 ngang) chỉ gồm tab đó, kèm tiêu đề, người in, thời điểm (và lúc lấy dữ liệu Jira); ẩn khung chat, nút, form, cột thao tác; giữ màu cờ; lưu PDF bằng hộp thoại in của trình duyệt (không thêm thư viện) |
| 1.17 | **Nhắc nhở nhiệm vụ quan trọng**: gắn lịch nhắc (một lần / hằng ngày / ngày làm việc / hằng tuần / mỗi N phút) cho việc ngoài Jira hoặc issue trong danh sách; tới giờ nhắn riêng Mattermost (nếu bật), hiện ở thanh **Đến giờ nhắc** trên khung chat (Xong / Để sau) và thông báo trình duyệt, lặp tới khi Xong; máy tắt thì nhắc bù một lần; tham số `remind_at` / `repeat` / `every_minutes` cho `important_add`, công cụ `important_remind`; phần Nhắc nhở trên tab Tự động hoá (form thêm, Tắt / Xoá); 55 công cụ |
| 1.16 | Giao diện chia đôi: **Trò chuyện** luôn ở nửa trái, các tab khác ở nửa phải, thanh kéo giữa đổi kích thước (chuột / chạm / phím ← →, nhấp đúp để chia đôi, nhớ trong `localStorage`); nửa phải hẹp thì bảng hiện dạng thẻ (container query); điện thoại vẫn chuyển tab như cũ. Tab **Tự động hoá** gom lịch nhắc theo sprint (chuyển từ tab Scrum) và quy tắc tự cập nhật nhiệm vụ quan trọng, có form thêm và nút xoá; thêm / xoá lịch nhắc qua `prepare` → xem trước → Đồng ý |
| 1.15 | Tab **Nhiệm vụ quan trọng**: danh sách cá nhân (`important.json`), thêm / bỏ qua chat (`important_add`, `important_remove`, `important_list`); quy tắc tự cập nhật theo chu kỳ phút (`important_watch`: project / value stream / sản phẩm / JQL, vd "project VS1 10 phút 1 lần"), chạy nền trong `web.py` và `--run-schedules`; `important_refresh`; cờ quá hạn / sắp đến hạn / chưa giao / vừa đổi trạng thái; `IMPORTANT_REFRESH_MINUTES`; 54 công cụ |
| 1.14 | Trường **Program Increment**: tự dò hoặc `JIRA_PI_FIELD`; tham số `program_increment` cho `jira_create_issue` / `jira_update`, nhập tương đối theo lịch sprint (PI hiện tại / tới / trước / sprint 2.3); project bắt buộc PI mà chưa nhập thì liệt kê lựa chọn trước khi xác nhận; Jira từ chối vì thiếu PI thì trả danh sách để chọn lại; `jira_program_increments`; PI và Sprint xử lý độc lập, project không dùng trường nào thì bỏ qua trường đó (ghi rõ trên khung xác nhận) chứ không chặn việc tạo issue; 49 công cụ |
| 1.13 | Tab Giám sát ẩn mặc định với Scrum Master; `UI_SHOW_MONITOR` (trống = theo vai trò, true/false) và công cụ `ui_settings` để bật/tắt qua chat, áp dụng ngay không tải lại trang; 48 công cụ |
| 1.12 | Vai trò **Scrum Master** (`sm`); lịch sprint PI/Iteration đọc từ Confluence hằng ngày (bảng HTML, hoặc ảnh qua LLM đọc ảnh), nhập tay qua chat; value stream và Team Lead của VS qua chat; ghép sprint Jira theo VS + mã sprint; bộ lập lịch nhiệm vụ theo mốc sprint (ngày làm việc, gửi bù, chống gửi trùng); lệnh `/confluence` xử lý tại máy, mật khẩu không qua LLM; tab Scrum; `--run-schedules`, `--sync-calendar`; 47 công cụ |
| 1.11 | Sprint (Jira Software): tự dò trường Sprint, đọc giá trị dạng chuỗi của Jira 7; API Agile (board, sprint, chuyển sprint / backlog); `sprint_report`, `jira_sprints`, `sprint_move`; tạo issue vào sprint; `monitor(sprint=…)`; cờ cảnh báo theo sprint; lọc và chuyển sprint trên tab Giám sát |
| 1.10 | Tab Giám sát: thao tác trực tiếp trên từng issue (chuyển trạng thái theo workflow, sửa ngày, giao lại, bình luận, nhắn Mattermost), xem trước + xác nhận, dùng chung `prepare`/luật vai trò với chat |
| 1.9 | Ghi ngày bắt đầu và ngày kết thúc vào custom field Start/End date (tự dò theo tên hoặc cấu hình `JIRA_START_DATE_FIELD`, `JIRA_END_DATE_FIELD`); mặc định ngày bắt đầu = hôm nay; trường chưa có trên Screen thì vẫn tạo issue và cảnh báo; `check_jira_fields.py` |
| 1.8 | Hỗ trợ Python 3.9 (`from __future__ import annotations` ở mọi module; hàm đọc ngày giờ ISO chịu được `Z`, phần lẻ giây bất kỳ, `+0700`, thiếu múi giờ); đã chạy thử toàn bộ trên Python 3.9.25 và 3.13 |
| 1.7 | Nhiều thao tác ghi trong một lượt → **một** khung xác nhận; thao tác không thay đổi gì (`NoChange`) trả kết quả ngay, không hỏi; hướng dẫn model chỉ dùng `team_update` khi thêm/bỏ người khỏi nhóm |
| 1.6 | Phạm vi giám sát = hợp (project quản lý, kể cả việc chưa giao) ∪ (mọi việc của thành viên nhóm, mọi project); một người vừa Team Lead vừa trưởng nhóm; tổng hợp theo thành viên (kể cả người trống việc), bộ lọc trên tab Giám sát; Jira search nhiều trang, `MONITOR_MAX_ISSUES` |
| 1.5 | Ghi chú / nhắc nhở cá nhân (`notes.json`, dải nhắc trên web, nhắn Mattermost đúng giờ); thêm sản phẩm local qua prompt, ký hiệu sản phẩm (khớp tên, gắn repo, nhãn `sp-<ký hiệu>` cố định); sửa lỗi ngày hôm nay chỉ tính lúc khởi động |
| 1.4 | Mattermost là tuỳ chọn (`MM_ENABLED`); 4 công cụ cập nhật danh bạ local qua prompt (nhóm, project quản lý, thành viên, sản phẩm); Team Lead khai báo local ghi đè Project Lead của Jira |
| 1.3 | Mattermost đăng nhập bằng tài khoản/mật khẩu (tự đăng nhập lại khi hết phiên); chẩn đoán kết nối, `PROXY_BYPASS`, `CONNECT_TIMEOUT`; mục Xử lý sự cố; xác định vai trò khi Jira không phân biệt role |

---

## 1. Mục tiêu

1. **Giao việc bằng ngôn ngữ tự nhiên** trên Jira: tạo issue, giao người, đổi hạn và ưu tiên, chuyển trạng thái, bình luận.
2. **Giám sát việc thực hiện** bằng cách đối chiếu issue trên Jira với commit, branch và PR trên Gitea, rồi tự phát hiện việc đứng yên, quá hạn hoặc quên cập nhật.
3. **Kiểm tra tự động mỗi commit** trong pipeline Jenkins: quy ước mã issue, cập nhật Jira, gắn trạng thái lên Gitea, và AI review (tuỳ chọn).
4. **Hiểu ngữ cảnh người dùng**: tên gọi, biệt danh, nhóm, sản phẩm, vai trò (Team Lead, trưởng nhóm, dev).
5. **Liên lạc qua Mattermost**: tự thông báo khi task thay đổi; nhắn cho người, nhóm, sản phẩm hoặc kênh; giục tiến độ.

**Nguyên tắc thiết kế**

- **Con người duyệt mọi thao tác ghi do LLM đề xuất.** Agent tương tác không ghi gì vào Jira khi chưa có xác nhận.
- **Phần chạy tự động phải đoán trước được.** ci-checker chạy theo luật cố định; LLM chỉ viết phần nhận xét.
- **Dùng hạ tầng sẵn có.** Không thêm database hay dịch vụ mới; chỉ cần Python, gói `requests` và `reportlab` (tạo file PDF).
- **Hỏng một phần không làm sập cả hệ thống.** Jira hay LLM lỗi thì dùng dữ liệu cũ hoặc bỏ qua bước đó, kèm báo lỗi rõ ràng.

**Ngoài phạm vi phiên bản này**

- Đăng nhập LDAP/AD hoặc phân quyền nhiều người dùng trên cùng một web.
- Ghi dữ liệu lên Gitea, ngoài việc gắn trạng thái commit.
- Tự động merge hoặc đóng PR.

---

## 2. Kiến trúc tổng thể

Hệ thống gồm **hai thành phần độc lập**, dùng chung một phần mã client:

| | pm-agent | ci-checker |
|---|---|---|
| Vai trò | Trợ lý quản lý: giao việc, theo dõi, báo cáo | Kiểm tra từng commit, AI review |
| Kích hoạt | Người dùng ra lệnh (web/CLI); báo cáo chạy theo lịch | Webhook push từ Gitea qua Jenkins |
| Ra quyết định | LLM tự chọn công cụ (agent đúng nghĩa) | Luật cố định; LLM chỉ viết nhận xét |
| Ghi vào Jira | Chỉ khi người dùng bấm Đồng ý | Tự động: bình luận, To Do → In Progress |
| Ghi vào Gitea | Không | Gắn trạng thái commit |
| Mattermost | Thông báo thay đổi, nhắn tin, giục tiến độ (qua xác nhận) | Không |
| Cần LLM | Luôn cần | Chỉ khi `CI_AI_REVIEW=true` |

```mermaid
flowchart LR
    U[Người dùng<br/>trình duyệt / CLI] --> PA

    subgraph PA[pm-agent]
        UI[web.py / main.py] --> AG[agent.py<br/>vòng lặp tool-calling]
        AG --> TL[tools.py<br/>công cụ + giám sát]
        AG --> RL[roles.py<br/>vai trò, luật]
        TL --> DR[directory.py<br/>danh bạ, khớp tên]
        TL --> CL[jira_client / gitea_client]
    end

    subgraph CI[ci-checker]
        CC[ci_check.py] --> CC2[jira_client / gitea_client / llm.py]
    end

    G[(Gitea)] -- webhook --> J[Jenkins] --> CI
    CL --> JR[(Jira 7.10.2)]
    CL --> G
    AG --> LL[LiteLLM] --> OL[Ollama<br/>qwen3.6-27b]
    TL --> MM[(Mattermost)]
    CC2 --> JR
    CC2 --> G
    CC2 -. AI review .-> LL
```

---

## 3. Triển khai theo thiết bị

```mermaid
flowchart TB
    subgraph L[Máy local của bạn - Windows]
        B[Trình duyệt] --> W[pm-agent web.py :8000]
    end
    subgraph JS[Server Jenkins - Windows]
        C1[ci-checker: mỗi commit]
        C2[pm-agent --report: báo cáo sáng]
    end
    subgraph EX[Server sẵn có]
        GI[(Gitea)]
        JI[(Jira 7.10.2)]
        MMS[(Mattermost)]
        subgraph LLM[Server LLM - người khác quản lý]
            LI[LiteLLM :4000] --> OLL[Ollama qwen3.6-27b]
        end
    end
    W --> GI & JI & LI & MMS
    C1 --> GI & JI & LI
    C2 --> GI & JI & LI
    GI -- webhook push --> JS
```

**Thành phần chạy trên từng thiết bị**

| Thiết bị | Chạy gì | Khi nào |
|---|---|---|
| Máy local | `pm-agent` (web hoặc CLI) | Khi bạn làm việc với trợ lý |
| Server Jenkins | `ci-checker`; job báo cáo sáng (dùng mã `pm-agent`) | Mỗi push; theo lịch 8h sáng thứ 2–6 |
| Gitea / Jira / LLM | Không cài thêm gì | Luôn bật |

Máy local và Jenkins **không cần kết nối với nhau**. Tắt máy local không ảnh hưởng tới kiểm tra commit hay báo cáo.

**API và kết nối mạng**

| API | Chạy trên | Địa chỉ | Bên gọi |
|---|---|---|---|
| Jira REST v2 | Server Jira | `http://jira:8080/rest/api/2/...` | pm-agent, ci-checker |
| Gitea API v1 | Server Gitea | `http://gitea:3000/api/v1/...` | pm-agent, ci-checker |
| OpenAI-compatible | LiteLLM | `http://litellm:4000/v1/chat/completions` | pm-agent, ci-checker (khi bật AI review) |
| Mattermost API v4 | Server Mattermost | `http://mattermost:8065/api/v4/...` (đăng nhập tài khoản hoặc token) | pm-agent |
| Webhook | Jenkins (plugin Gitea) | `http://jenkins:8080/gitea-webhook/post` | Gitea |
| Web trợ lý | Máy local | `http://localhost:8000` | Trình duyệt |

Các client (`jira_client.py`, `gitea_client.py`, lớp `LLM`) là thư viện chạy trong tiến trình gọi, không phải dịch vụ riêng.

**Mạng cần mở:** máy local và Jenkins gọi được tới Jira, Gitea và LiteLLM; máy local gọi được tới Mattermost; Gitea gọi được tới Jenkins. Nếu Windows cấu hình proxy công ty mà proxy không ra được server nội bộ, đặt `PROXY_BYPASS=true` (mục 15).

---

## 4. pm-agent

### 4.1 Cấu trúc mã

| File | Vai trò |
|---|---|
| `config.py` | Đọc `.env`; ép UTF-8 cho console Windows; đọc file có BOM |
| `jira_client.py` | Jira REST v2 (Basic auth): search, issue, user, project, transition, comment, group |
| `gitea_client.py` | Gitea API v1 (token): repo, commit, branch, PR; tìm hoạt động theo mã issue |
| `directory.py` | Danh bạ project/sản phẩm/nhóm/thành viên/repo; khớp tên mờ; tự đồng bộ |
| `sync_directory.py` | Lấy dữ liệu từ Jira và Gitea vào `directory.cache.json` |
| `roles.py` | Xác định người dùng và vai trò; phạm vi; luật thao tác (`POLICY`) |
| `notes.py` | Ghi chú / nhắc nhở: thêm, lọc, đến hạn, đánh dấu xong, dời ngày; vòng nhắc Mattermost đúng giờ |
| `mattermost_client.py` | Mattermost API v4: đăng nhập (tài khoản/mật khẩu hoặc token, tự đăng nhập lại khi hết phiên), người dùng, kênh, nhắn riêng, đăng kênh |
| `notify.py` | Soạn kế hoạch gửi (thông báo thay đổi, tin nhắn, giục tiến độ); xem trước; gửi |
| `check_mattermost.py` | Kiểm tra token, kênh, ánh xạ thành viên; gửi thử |
| `confluence_client.py` | Confluence REST: trang (body.storage), tệp đính kèm, tải ảnh; nhận link `pageId=`, `/pages/N`, `/display/SPACE/Title` |
| `sprint_calendar.py` | Phân tích bảng lịch sprint (HTML có rowspan; ảnh qua LLM), kiểm tra, lưu `sprint_calendar.json`, tra sprint hiện tại / theo mã, cộng ngày làm việc |
| `value_streams.py` | Value stream: tra mờ, chuỗi nhận diện, `SprintIndex` ghép sprint Jira theo VS + mã |
| `scheduler.py` | Lịch nhiệm vụ: quy tắc (`schedules.json`), tính lần chạy, soạn tin, gửi, dấu đã gửi (`schedule_state.json`), khoá, vòng chạy mỗi phút |
| `important.py` | Nhiệm vụ quan trọng: danh sách (`important.json`), quy tắc tự cập nhật, chạy quy tắc tới hạn, làm mới từ Jira, cờ cảnh báo; vòng chạy nền mỗi 30 giây |
| `exports.py` | File PDF (reportlab): kiểm tra / chuẩn hoá báo cáo, dò font tiếng Việt, dựng PDF, lưu `exports/<id>.json` + `.pdf`, dọn file quá 30 ngày |
| `tools.py` | 56 công cụ cho LLM (53 nếu tắt Mattermost); logic giám sát; quy đổi tên trước khi xác nhận |
| `agent.py` | System prompt; vòng lặp tool-calling; xác nhận thao tác ghi |
| `web.py` + `static/index.html` | Giao diện web (thư viện chuẩn của Python, không framework) |
| `main.py` | CLI: tương tác, `/confluence`, `--report`, `--yes`, `--run-schedules`, `--sync-calendar` |
| `check_llm.py` | Kiểm tra LiteLLM: model, chat, function calling |
| `check_jira_fields.py` | Liệt kê trường ngày trên Jira, trường đang dùng làm ngày bắt đầu/kết thúc, và kiểm tra Create Screen |
| `check_connections.py` | Chẩn đoán kết nối: DNS, cổng TCP, HTTP trực tiếp và qua proxy, đăng nhập |
| `start-web.bat`, `bao-cao.bat`, `chay-lich.bat` | Chạy trên Windows |
| `Jenkinsfile.report.example`, `Jenkinsfile.schedules.example` | Job báo cáo sáng / lịch nhắc trên Jenkins |

### 4.2 Vòng lặp agent

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant W as web.py
    participant A as agent.py
    participant L as LLM (LiteLLM)
    participant T as tools.py
    participant J as Jira

    U->>W: "Giao cho chị Lan sửa form đăng ký, hạn thứ 6"
    W->>A: ask(text)
    A->>L: messages + tool schema (56, hoặc 53 nếu tắt Mattermost)
    L-->>A: tool_call jira_create_issue(assignee="chị Lan", project="bán hàng", ...)
    A->>T: prepare: quy đổi tên + kiểm tra vai trò
    T-->>A: assignee=lanbt (Bùi Thị Lan), project=ABC, cảnh báo nếu có
    A->>W: chờ xác nhận (hiện khung Đồng ý/Huỷ)
    U->>W: Đồng ý
    W->>A: approved
    A->>J: POST /issue
    J-->>A: ABC-42
    A->>L: kết quả công cụ
    L-->>A: "Đã tạo ABC-42 ..."
    A-->>U: trả lời
```

**Tham số chính**

| Tham số | Giá trị | Lý do |
|---|---|---|
| `max_steps` | 12 vòng LLM cho mỗi yêu cầu | Chống lặp vô hạn; giới hạn thời gian chờ và độ dài ngữ cảnh |
| Giới hạn kết quả công cụ | 15.000 ký tự | Tránh tràn ngữ cảnh |
| Thẻ `<think>` | Bị lọc khỏi câu trả lời | Qwen3.6 mặc định bật thinking |
| Lỗi công cụ | Trả về cho LLM dạng `{"error": ...}` | LLM tự giải thích hoặc hỏi lại người dùng |

### 4.3 Danh sách công cụ

| Nhóm | Công cụ | Loại |
|---|---|---|
| Người dùng | `my_profile` | Đọc |
| Danh bạ | `resolve_member`, `resolve_project`, `resolve_product`, `resolve_repo`, `list_products`, `team_overview` | Đọc |
| Jira đọc | `jira_search`, `jira_get_issue`, `jira_find_user`, `jira_list_projects` | Đọc |
| Jira ghi | `jira_create_issue`, `jira_assign`, `jira_update`, `jira_transition`, `jira_comment` | **Ghi**: qua `prepare` và cần xác nhận |
| Gitea | `gitea_list_repos`, `gitea_recent_commits`, `gitea_pulls` | Đọc |
| Giám sát | `monitor`, `issue_progress`, `user_workload` | Đọc |
| Sprint | `jira_sprints`, `sprint_report` | Đọc |
| Sprint | `sprint_move` | **Ghi**: qua `prepare` và cần xác nhận |
| Program Increment | `jira_program_increments` | Đọc |
| Danh bạ local | `team_update`, `project_manage`, `member_update`, `product_add`, `product_update` | **Ghi `directory.json`**: qua `prepare` và cần xác nhận |
| Ghi chú | `note_add`, `note_list`, `note_update` | Ghi `notes.json` (cá nhân, không cần xác nhận) |
| Nhiệm vụ quan trọng | `important_list`, `important_add`, `important_remind`, `important_remove`, `important_watch`, `important_refresh` | Ghi `important.json` (cá nhân, không cần xác nhận); chỉ đọc Jira |
| In / PDF | `export_pdf` | Ghi `exports/<id>.json` + `.pdf` (file tải về, chỉ đọc Jira / Gitea); không cần xác nhận |
| Giao diện | `ui_settings` (ẩn / hiện tab Giám sát) | Ghi `UI_SHOW_MONITOR` vào `.env` (cá nhân, không cần xác nhận) |
| Scrum Master | `sprint_calendar`, `sprint_calendar_sync`, `vs_list`, `schedule_list`, `schedule_preview` | Đọc (đồng bộ lịch ghi `sprint_calendar.json`, giữ lịch cũ nếu lỗi) |
| Scrum Master | `sprint_calendar_set`, `confluence_settings`, `vs_update`, `schedule_add`, `schedule_update`, `schedule_send_now` | **Ghi** (lịch, `.env`, `directory.json`, `schedules.json`, gửi tin): qua `prepare` và cần xác nhận |
| Mattermost (ẩn khi tắt) | `resolve_channel` | Đọc |
| Mattermost (ẩn khi tắt) | `mm_send`, `mm_nudge` | **Gửi tin**: qua `prepare` và cần xác nhận |

**Xác nhận:**
- Mỗi lượt trả lời của LLM có thể gọi nhiều công cụ. Agent chạy `prepare` cho **tất cả**, rồi gộp các thao tác ghi vào **một** khung xác nhận (đánh số 1, 2, 3…). Đồng ý thì chạy hết, Huỷ thì huỷ hết.
- Nếu `prepare` thấy thao tác không làm thay đổi gì (người đã ở trong nhóm, vai trò như cũ, biệt danh đã có…), nó ném `NoChange`. Kết quả `{"unchanged": true}` được trả thẳng cho LLM, không hỏi người dùng.
- System prompt và mô tả công cụ dặn model chỉ dùng `team_update` khi thêm/bỏ người khỏi nhóm; `member_update` chỉ dùng khi người dùng yêu cầu rõ vai trò, biệt danh hay tài khoản.

**Bước `prepare` cho thao tác ghi** chạy **trước** bước xác nhận:

1. Quy đổi tên người, project, sản phẩm, repo và kênh theo danh bạ. Với sản phẩm: tự suy ra project, gắn component, hoặc nhãn `sp-...` nếu sản phẩm không có component. Nếu chưa chắc chắn, trả danh sách ứng viên để LLM hỏi lại; khung xác nhận không hiện.
2. Kiểm tra luật vai trò: không vi phạm, có cảnh báo (⚠ chữ đỏ trên khung xác nhận), hoặc bị chặn (`PolicyError`).
3. Tạo nội dung hiển thị có họ tên đầy đủ, ví dụ `lanbt (Bùi Thị Lan)`.
4. Soạn sẵn tin Mattermost sẽ gửi (thông báo thay đổi, tin nhắn, giục tiến độ) và hiện trên khung xác nhận. Tham số `notify=false` để không nhắn.

Sau khi Jira ghi thành công, agent mới gửi thông báo Mattermost đã được duyệt (bước `_after`), thay mã issue thật vào chỗ `{key}`.

**Ngày bắt đầu / ngày kết thúc** (`jira_create_issue`, `jira_update`: tham số `start_date`, `duedate`)

| Hạng mục | Thiết kế |
|---|---|
| Ngày kết thúc | Luôn ghi `duedate`; ghi thêm vào trường End date nếu có |
| Ngày bắt đầu | Ghi vào trường Start date (custom field). Jira 7 không có sẵn trường này |
| Chọn trường | `JIRA_START_DATE_FIELD` / `JIRA_END_DATE_FIELD` (ID hoặc tên) > tự dò theo tên trong `GET /rest/api/2/field` (kiểu `date`/`datetime`, custom). `JIRA_DATE_FIELDS_AUTO=false` để tắt tự dò |
| Định dạng | `date`: `YYYY-MM-DD`; `datetime`: `YYYY-MM-DDT00:00:00.000+0700` (múi giờ máy) |
| Mặc định | Có hạn mà không có ngày bắt đầu → ngày bắt đầu = hôm nay (`JIRA_DEFAULT_START_TODAY`) |
| Kiểm tra | Sai định dạng hoặc bắt đầu > kết thúc → trả lỗi để LLM hỏi lại |
| Trường không có trên Screen | Jira trả 400 → ghi lại không kèm custom field, kết quả có `warning` nhờ admin thêm trường vào Screen |

### 4.4 Giao diện web

| Endpoint | Chức năng |
|---|---|
| `GET /` | Trang giao diện |
| `GET /api/me` | Trạng thái đăng nhập, hồ sơ và vai trò, trạng thái danh bạ |
| `POST /api/login`, `/api/logout` | Đăng nhập bằng `WEB_PASSWORD`; cookie HMAC, HttpOnly, SameSite=Strict |
| `POST /api/ask` | Gửi yêu cầu; agent chạy trong luồng nền |
| `GET /api/poll` | Trình duyệt hỏi vòng trạng thái: `idle`, `running`, `confirm` |
| `POST /api/confirm` | Đồng ý hoặc huỷ thao tác ghi (chờ tối đa 10 phút) |
| `GET /api/report` | Bảng giám sát, chạy trực tiếp không qua LLM |
| `GET /api/issue/transitions?key=` | Trạng thái hiện tại, các bước chuyển theo workflow (kèm nhóm trạng thái), ngày hạn, trường ngày đang dùng |
| `POST /api/issue/action` | Thao tác trên issue: `action` = `transition` / `dates` / `assign` / `comment`, `args`, `execute`. `execute=false` trả nội dung xem trước; `true` thì ghi. Lỗi: 400 (không quy đổi được tên, ngày sai), 403 (vi phạm luật vai trò), 502 (Jira lỗi) |
| `POST /api/scrum/rule` | Lịch nhắc: `op` = `preview` / `send` / `toggle` / `add` (`rule`, `execute`) / `delete` (`id`, `execute`); không `execute` thì trả `preview` |
| `GET /export/<id>.pdf` | Tải file PDF (`Content-Disposition: attachment`, tên file không dấu; cần đăng nhập); mã sai / quá 30 ngày: 404 |
| `POST /api/pdf` | Nút Tải PDF: `report` (tiêu đề, phụ đề, ô số liệu, các bảng) do giao diện gửi đúng bảng đang hiển thị → kiểm tra / giới hạn (≤ 5000 dòng, ≤ 14 cột) → tạo file → `{url}`; báo cáo thiếu tiêu đề: 400 |
| `GET /api/important` | Nhiệm vụ quan trọng (kèm thông tin Jira lần cập nhật gần nhất, cờ) và quy tắc tự cập nhật (lần chạy gần nhất / tới) |
| `POST /api/important` | `op` = `remove` / `done` (việc ngoài Jira) / `refresh` (`id` quy tắc hoặc tất cả) / `rule_toggle` / `rule_delete` / `rule_add` (`rule`: project, jql, interval, name, only_open) / `remind_set` (`rule`: id hoặc text, note, date, time, repeat, every) / `remind_toggle` / `remind_off` / `ack` |
| `POST /api/sync` | Đồng bộ danh bạ ngay |
| `POST /api/reset` | Xoá ngữ cảnh hội thoại |

- Mỗi trình duyệt có một phiên riêng với agent và lịch sử riêng; phiên hết hạn sau 12 giờ.
- **Trò chuyện** luôn ở nửa trái; nửa phải là một trong các tab **Nhiệm vụ quan trọng** (mục 6.8), **Tự động hoá** (mục 8A.6), **Giám sát** (số liệu tổng hợp, cờ cảnh báo, nút "Hỏi trợ lý" trên từng dòng) và **Scrum**; kéo thanh giữa để đổi kích thước (mục 8A.7).
- Giao diện co giãn theo màn hình điện thoại và hỗ trợ chế độ tối.
- **File PDF** (`exports.py`, thư viện reportlab): báo cáo = tiêu đề, phụ đề (phạm vi / bộ lọc), người tạo, ô số liệu, ghi chú, các bảng (`columns`, `rows`, `flags_col`, `key_col`), nguồn. `render_pdf` dựng A4 ngang: dải tiêu đề màu; ô số liệu (nhãn có "quá hạn / cảnh báo / chưa giao / đến giờ / đứng yên" và giá trị khác 0 tô đỏ, "đã xong" tô xanh lá); mỗi nhóm có tiêu đề + số việc, không để tiêu đề lẻ cuối trang (`CondPageBreak`); bảng `LongTable` lặp hàng tiêu đề, dòng xen màu, ô tự xuống dòng, độ rộng cột theo trọng số tên cột; cột cảnh báo mỗi cờ một dòng `●` đỏ (nghiêm trọng) / cam; trạng thái tô màu theo nhóm; ngày ISO đổi `dd/mm/yyyy`, hạn đã qua tô đỏ; từ trang 2 có đầu trang thu gọn; chân trang ghi nguồn (JQL) và "Trang x / y" (canvas hai lượt). Metadata PDF: tiêu đề, tác giả. Font: TrueType có tiếng Việt, dò `PDF_FONT` → Segoe UI / Arial / Tahoma / Calibri (Windows) → DejaVu / Noto / Liberation (Linux); không có thì báo lỗi kèm cách đặt `PDF_FONT`.
- **Xuất PDF từ chat** ("xuất pdf các nhiệm vụ còn tồn tại thuộc project VS1, theo từng người"): `export_pdf` dựng báo cáo, `exports.save` tạo `exports/<id>.json` + `.pdf`, trả `download_url` (`/export/<id>.pdf`). `Agent.ask` ghi lại mọi `download_url` của lượt; câu trả lời cuối thiếu link thì tự thêm `[📄 Tải PDF: …](...)`. Khung chat hiện link `/export/....pdf` thành nút tải. `report=table` chỉ dùng cho dữ liệu đã lấy bằng công cụ khác (system prompt dặn không bịa số liệu); chân trang ghi "Do trợ lý tổng hợp".
- **⬇ Tải PDF** (tab Nhiệm vụ quan trọng, Giám sát, Scrum): tải lại dữ liệu, dựng báo cáo từ đúng bảng đang hiển thị (Giám sát: theo bộ lọc; Nhiệm vụ quan trọng: theo "Ẩn việc đã xong"), `POST /api/pdf`, rồi chuyển tới `url` để trình duyệt tải file (máy chủ gắn người tạo theo hồ sơ, không lấy từ trình duyệt). Tên file không dấu vì một số trình duyệt bỏ qua `filename*` (UTF-8).
- Mặc định `WEB_HOST=127.0.0.1`, chỉ máy local truy cập được.

### 4.5 Chế độ CLI

| Lệnh | Hành vi |
|---|---|
| `py main.py` | Trò chuyện tương tác; thao tác ghi hỏi `y/N` |
| `py main.py "..."` | Chạy một yêu cầu rồi thoát |
| `py main.py --report` | Báo cáo sáng, **chỉ đọc**: tự từ chối mọi thao tác ghi |
| `py main.py --yes "..."` | Tự đồng ý mọi thao tác ghi (cẩn thận khi dùng) |

---

## 5. Giám sát tiến độ

### 5.1 Quy ước liên kết code với issue

Dev ghi mã issue (`ABC-123`) vào ít nhất một trong ba chỗ: **tên branch** (`feature/ABC-123-login`), **commit message** (`ABC-123: ...`) hoặc **tiêu đề PR**. Biểu thức khớp không nhầm `ABC-1` với `ABC-10`.

### 5.2 Thuật toán

1. Lấy issue đang mở bằng JQL. Nếu người dùng không nói rõ phạm vi, dùng **phạm vi giám sát** của người dùng (mục 8.2):
   `(project in (<project quản lý>) OR assignee in (<thành viên nhóm>)) AND statusCategory != Done`.
   Jira được gọi nhiều trang. Tab web lấy tối đa `MONITOR_MAX_ISSUES` (500); công cụ `monitor` gọi từ chat mặc định 30 việc, kèm `total` để LLM biết còn bao nhiêu.
2. Chọn repo cần quét **cho từng issue**:
   - Issue có component hoặc nhãn sản phẩm: chỉ các repo của sản phẩm đó.
   - Không có: các repo của project.
   - Project chưa gắn repo nào: mọi repo đang giám sát.

   Sau đó gom lại để **mỗi repo chỉ quét một lần**, với đúng các issue cần tới repo đó.
3. Với mỗi repo: lấy branch, PR và `COMMIT_SCAN_LIMIT` commit gần nhất, cộng thêm commit trên các branch có tên chứa mã issue.
4. Gắn cờ cảnh báo, rồi sắp xếp: issue nhiều cờ lên đầu.

### 5.3 Cờ cảnh báo

| Cờ | Điều kiện |
|---|---|
| Đang làm nhưng chưa có code | Trạng thái thuộc nhóm `indeterminate`, không có commit hay branch nhắc mã issue |
| Không có commit mới N ngày | Đang làm, commit gần nhất cũ hơn `STALE_DAYS` (mặc định 3) |
| Quá hạn | `duedate` < hôm nay và chưa Done |
| PR đã merge nhưng issue chưa Done | Có PR merged, issue chưa ở trạng thái Done |
| N PR chờ review | Có PR đang mở |
| Người commit khác người được giao | Tác giả commit không khớp người được giao (đối chiếu qua danh bạ hoặc trường `gitea`) |
| Chưa giao người làm | Issue trong project quản lý chưa có assignee |
| Sprint kết thúc sau N ngày | Sprint đang chạy của issue còn ≤ `SPRINT_WARN_DAYS` ngày, issue chưa xong |
| SPRINT QUÁ HẠN | Sprint vẫn `active` nhưng đã qua ngày kết thúc |
| SPRINT ĐÃ ĐÓNG mà chưa xong | Sprint gần nhất của issue đã `closed`, issue chưa xong (bị bỏ lại) |

### 5.4 Sprint (Jira Software)

| Hạng mục | Thiết kế |
|---|---|
| Trường Sprint | `JIRA_SPRINT_FIELD` > tự dò trong `/rest/api/2/field` theo kiểu `com.pyxis.greenhopper.jira:gh-sprint` (hoặc custom field tên "Sprint") |
| Đọc giá trị | Jira 7 trả mảng chuỗi `...Sprint@x[id=12,state=ACTIVE,name=...,startDate=...,endDate=...]` → tách thành {id, name, state, start, end}; cũng nhận dạng dict (Jira mới hơn). Sprint "hiện tại" của issue: `active` > `future` sớm nhất > `closed` gần nhất |
| Board & sprint | `GET /rest/agile/1.0/board?projectKeyOrId=` (chỉ board Scrum) → `/board/{id}/sprint?state=active,future` |
| Chọn sprint | "hiện tại" → `active`; "tiếp theo" → `future` sớm nhất; tên → khớp mờ; số → id; "backlog". Nhiều board cùng khớp → hỏi lại |
| Chuyển | `POST /rest/agile/1.0/sprint/{id}/issue`, `POST /rest/agile/1.0/backlog/issue` (50 issue/lần) |
| Lọc JQL | `sprint in openSprints()`, `sprint = {id}`, `sprint is EMPTY` |
| Báo cáo | `sprint_report`: tổng, xong / đang làm / chưa làm theo nhóm trạng thái, % xong, số ngày còn lại, theo từng người |

### 5.4a Program Increment (PI)

PI (custom field) và Sprint (Jira Software) là **hai trường độc lập**; mỗi project có thể dùng cả hai, một, hoặc không trường nào. Agent không tự hỏi PI / sprint khi tạo việc, chỉ dùng khi người dùng nhắc hoặc project bắt buộc.

| Trường hợp | PI | Sprint |
|---|---|---|
| Project không dùng mà người dùng nhắc | Trường không có trên màn hình tạo và không issue nào của project có giá trị → không gửi, khung xác nhận ghi "bỏ qua: project X không dùng trường …" | Project không có board Scrum (`project_uses_sprint`, cache 10 phút) → "bỏ qua: project X không dùng sprint" |
| Có dùng nhưng chưa có giá trị | Không khớp → liệt kê để chọn | Có board nhưng không có sprint đang chạy / sắp tới → "bỏ qua", issue ở backlog |
| Jira từ chối giá trị đã gửi | Lỗi nhắc trường PI khi đã gửi PI → tạo lại không kèm PI, kèm `warning` | Tạo issue xong mới chuyển sprint; lỗi chuyển → `warning`, issue vẫn được tạo |

| Hạng mục | Thiết kế |
|---|---|
| Tìm trường | `JIRA_PI_FIELD` (ID hoặc tên) > tên custom field "Program Increment" / "PI" trong `GET /rest/api/2/field` |
| Lựa chọn | `allowedValues` của trường trong `createmeta` (tạo) / `editmeta` (sửa), bỏ lựa chọn bị tắt; cache 10 phút. Trường không có trên màn hình → lấy các giá trị đang dùng trong 200 issue gần nhất của project (`cf[N] is not EMPTY`) |
| Bắt buộc | `required` trong `createmeta` |
| Nhập tương đối | Số PI trong câu (`PI 3`, `3`, `sprint 2.3` → 2); "hiện tại / này" = PI của sprint đang chạy (hoặc sắp tới) theo lịch sprint; "tới / kế tiếp / next" +1; "sau nữa" +2; "trước / cũ" −1 (so khớp nguyên từ). Ghép với lựa chọn có cùng số PI (`PI3`, `PI 3 - 2027`…); trùng số ở nhiều năm → ưu tiên năm nay, rồi năm sau. Không khớp chắc → danh sách |
| Giá trị gửi | Chọn một / version: `{"id": …}`; chọn nhiều: `[{"id": …}]`; trường chữ: chuỗi |
| Thiếu PI | Trong `prepare`: project bắt buộc mà chưa nhập → `ResolveError` có `program_increments` (ghi chú PI hiện tại / PI tới) và `suggested`; LLM liệt kê đánh số cho người dùng chọn, không tự chọn. Lúc ghi: Jira trả 400 nhắc tới ID hoặc tên trường PI (vd luật workflow) → trả `{created: false, program_increments: …}` để chọn rồi tạo lại |
| Sửa | `jira_update(program_increment=…)` dùng `editmeta` |

### 5.5 Thao tác trực tiếp trên issue

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant W as Tab Giám sát
    participant S as web.py → tools.run_direct
    participant J as Jira
    U->>W: Thao tác ▾ trên ABC-1
    W->>S: GET /api/issue/transitions?key=ABC-1
    S->>J: GET /issue/ABC-1/transitions
    S-->>W: In Progress → Review / Done / Backlog
    U->>W: bấm "Review"
    W->>S: POST /api/issue/action (execute=false)
    S->>S: prepare của jira_transition: luật vai trò, soạn tin Mattermost
    S-->>W: xem trước (+ ⚠ nếu có)
    U->>W: Đồng ý
    W->>S: POST /api/issue/action (execute=true)
    S->>J: POST /issue/ABC-1/transitions
    S-->>W: kết quả → cập nhật dòng
```

| Thao tác | Công cụ dùng lại | Ghi chú |
|---|---|---|
| Chuyển trạng thái | `jira_transition` | Nút lấy từ workflow thật của issue; bước tới nhóm `done` có viền xanh; xong thì dòng bị làm mờ |
| Sửa ngày | `jira_update` (`start_date`, `duedate`) | Ghi Due Date + trường Start/End date (mục 4.3) |
| Giao lại | `jira_assign` | Tên/biệt danh quy đổi theo danh bạ |
| Chuyển sprint | `sprint_move` | Chọn sprint đang chạy / sắp tới của project hoặc Backlog |
| Bình luận | `jira_comment` | |
| Nhắn Mattermost | `notify` của các công cụ trên | Ô đánh dấu, chỉ hiện khi bật Mattermost |

Thao tác trên web không qua LLM, nhưng **đi qua đúng bước `prepare`** của công cụ tương ứng, nên có cùng luật vai trò, cùng cách quy đổi tên và cùng nội dung thông báo như khi ra lệnh bằng chat.

### 5.6 Tổng hợp theo thành viên

Khi giám sát theo phạm vi mặc định, kết quả có thêm `members`, mỗi người một dòng:
- **Ai được liệt kê:** thành viên nhóm mình (kể cả người không có việc nào → "đang trống việc"), mọi người có việc trong phạm vi, và một dòng "(chưa giao)".
- **Số liệu mỗi người:** số việc mở. Khi bật `PERFORMANCE_WARNINGS=true` (mặc định tắt) có thêm số việc có cảnh báo, số việc quá hạn, ngày commit gần nhất.
- **Thứ tự:** theo tên; khi bật `PERFORMANCE_WARNINGS=true` thì nhiều cảnh báo lên trước.

Tab Giám sát hiện các dòng này dưới dạng thẻ; bấm vào thẻ để lọc. Ngoài ra có bộ lọc theo project, theo người, và "chỉ việc có cảnh báo".

---

## 6. Danh bạ và khớp tên

### 6.1 Dữ liệu

| File | Ai ghi | Nội dung |
|---|---|---|
| `directory.cache.json` | Tự động; không commit | Từ Mattermost: tài khoản của thành viên, các kênh bot tham gia. Từ Jira: project (kèm Project Lead), component (= sản phẩm, kèm người phụ trách), thành viên (họ tên, email, project), nhóm từ group Jira. Từ Gitea: repo, có tự đoán project từ tên |
| `directory.json` | Người dùng; nên commit | Chỉ phần bổ sung: `aliases`, `gitea`, `role`, `manager`, `lead`, nhóm, sản phẩm (`repos`, `repo_patterns`, `team`), gắn repo với project, `monitor` |

Khi đọc, hai file được **ghép theo khoá**: `username`, `key`, `name`, `full_name`, và `id` = `PROJECT/component` cho sản phẩm. Trường khác rỗng trong `directory.json` được ưu tiên. File `user_map.json` cũ vẫn được đọc và chuyển thành trường `gitea`.

### 6.2 Cập nhật danh bạ local qua prompt

Dùng khi Jira không có thông tin nhóm, người quản lý project hay biệt danh. Mọi thao tác đi qua khung xác nhận và ghi vào `directory.json`.

| Công cụ | Ví dụ prompt | Ghi gì |
|---|---|---|
| `team_update` | "Nhóm tôi gồm Lan, Tuấn", "Bỏ Hoa khỏi nhóm BE", "Đổi tên nhóm thành Backend" | `teams[]`: `name`, `lead` (mặc định: người dùng khi tạo mới), `members`, `projects`, `aliases`, `channel`; đổi tên, xoá |
| `project_manage` | "Tôi quản lý dự án bán hàng", "Tôi không quản lý HR nữa" | `projects[].manager` (chuỗi hoặc danh sách) |
| `member_update` | "Gọi Nam là Nam béo", "Tôi là trưởng nhóm" | `members[]`: `role` (`pm`/`lead`/`dev`/`auto`), `aliases`, `mattermost`, `gitea` |
| `product_add` | "Dự án bán hàng có thêm sản phẩm Ví điện tử, ký hiệu WAL" | `products[]` mới: `id = PROJECT/tên` (cố định), `name`, `code`, `label = sp-<ký hiệu>` (cố định), `aliases`, `team`, `owner`, `channel`, `repos`, `repo_patterns` |
| `product_update` | "Payment ký hiệu PAY, gọi là thanh toán", "Đổi tên WAL", "Xoá WAL" | `code`, thêm/bỏ `aliases`, `name` (đổi tên hiển thị), `team`, `owner`, `channel`, `repos`, `repo_patterns`; xoá (chỉ sản phẩm local) |

**Quy tắc**

- Tên người, project, kênh, repo được quy đổi theo danh bạ; chưa rõ thì hỏi lại trước khi lưu.
- `team_update` không ghi tên nhóm thì sửa nhóm người dùng đang làm trưởng nhóm; nếu chưa có thì tạo `Nhóm <họ tên>`. Ghi tên một nhóm chưa có mà chỉ để bỏ người, đổi tên hay đặt kênh thì báo lỗi kèm danh sách nhóm, không tạo nhóm rỗng.
- Cảnh báo ⚠ khi sửa nhóm do người khác phụ trách, đặt người khác làm trưởng nhóm hay Team Lead, hoặc đổi vai trò của người khác.
- Ghi file kiểu nguyên tử (`.json.tmp` rồi đổi tên). Nếu `directory.json` lỗi cú pháp thì **từ chối ghi** để không mất dữ liệu sửa tay. Mục rỗng được dọn bớt.
- Sau khi lưu: nạp lại danh bạ, **cập nhật system prompt** của cuộc trò chuyện (vai trò, phạm vi mới), header web tự làm mới.

### 6.3 Đồng bộ tự động

| Thời điểm | Hành vi |
|---|---|
| `web.py` khởi động | Đồng bộ nếu dữ liệu cũ hơn `DIRECTORY_SYNC_HOURS` (mặc định 12 giờ) |
| Trong lúc web chạy | Kiểm tra mỗi 10 phút |
| Gặp tên lạ (không ứng viên nào đạt 0,85 điểm) | Đồng bộ ngay rồi tra lại; tối đa 10 phút một lần |
| `main.py` hoặc `--report` | Đồng bộ trước khi chạy nếu dữ liệu đã cũ |
| Nút "Đồng bộ danh bạ", `py sync_directory.py` | Đồng bộ ngay |

- File cache được ghi kiểu nguyên tử: ghi ra `.tmp` rồi đổi tên.
- Jira lỗi thì tiếp tục dùng cache cũ và hiện lỗi trên tab Giám sát.
- Gitea lỗi thì chỉ phần repo trống; phần Jira vẫn được cập nhật.

### 6.4 Sản phẩm (Project → Sản phẩm → Repo)

```mermaid
flowchart LR
    P[Project ABC<br/>Hệ thống bán hàng] --> S1[Sản phẩm Payment<br/>component Payment<br/>biệt danh: thanh toán]
    P --> S2[Sản phẩm Cart<br/>component Cart<br/>biệt danh: giỏ hàng]
    S1 --> R1[(team/abc-payment-service)]
    S2 --> R2[(team/abc-cart)]
    M[Project MOB] --> S3[Customer App] --> R3[(customer-app-android)] & R4[(customer-app-ios)]
```

| Hạng mục | Thiết kế |
|---|---|
| Nguồn | Component của từng project trên Jira (`GET /project/{key}/components`), cộng sản phẩm khai báo tay |
| Khoá | `id = PROJECT/component`, hoặc `PROJECT/tên` cho sản phẩm local (lưu cố định lúc tạo, không đổi khi đổi tên) |
| Ký hiệu (`code`) | Mã ngắn như PAY, WAL; gõ đúng ký hiệu là khớp chắc chắn; không trùng trong cùng project; dùng để tự gắn repo có tên chứa ký hiệu (≥ 2 ký tự, không phải từ chung) |
| Nguồn gốc | `source = jira` (Component) hoặc `local` (thêm qua prompt); sản phẩm Jira không xoá ở local được |
| Gắn repo | (1) danh sách `repos` khai báo tay; (2) `repo_patterns`: chuỗi con trong tên repo; (3) tự động: mọi từ có nghĩa của tên sản phẩm nằm trong tên repo. Bỏ các từ chung như app, web, api, service, core…; chỉ xét repo cùng project hoặc chưa gắn project |
| Suy ngược | Repo gắn với sản phẩm được tự gắn thêm project của sản phẩm |
| Tạo issue | Tham số `product` → set `project`, `components`; sản phẩm không có component thì gắn nhãn `label` đã lưu, hoặc `sp-<ký hiệu>`, hoặc `sp-<tên-không-dấu>` |
| Giám sát | `monitor(product=...)` → `project = X AND component = "C"` (hoặc `labels = "sp-..."`); chỉ quét repo của sản phẩm |
| Tra repo | `resolve_repo("thanh toán")`: sản phẩm có 1 repo → dùng luôn; nhiều repo → hỏi lại |

### 6.5 Thuật toán khớp tên

1. **Chuẩn hoá:** bỏ dấu tiếng Việt (`đ` → `d`), chữ thường, bỏ ký tự đặc biệt.
2. **Bỏ từ xưng hô**: anh, chị, em, bạn, cô, chú… Với project, nhóm và repo thì bỏ các từ như "dự án", "nhóm", "repo".
3. **Tính điểm** từ 0 đến 1 trên các tên của mỗi đối tượng (họ tên, username, email, tài khoản Gitea, biệt danh):

| Trường hợp | Điểm |
|---|---|
| Trùng khớp toàn bộ | 1,00 |
| Một từ, trùng **tên gọi** (từ cuối của họ tên Việt) | 0,90 |
| Nhiều từ, tất cả nằm trong họ tên | 0,88 |
| Repo: mọi từ của query có trong tên repo | 0,88 |
| Gõ sai nhẹ (SequenceMatcher) | ≤ 0,92 × độ giống |
| Trùng tên đệm, ví dụ "Minh" trong "Lê Minh Tuấn" | ≤ 0,80, nên **hỏi lại** |

4. **Gợi ý nhóm trong câu**, ví dụ "Nam backend", lọc ứng viên theo nhóm trước khi chấm điểm.
5. **Quyết định:** chọn ứng viên đầu nếu đạt ≥ 0,85 **và** cách ứng viên thứ hai ≥ 0,08 điểm; nếu không thì **hỏi lại** người dùng kèm danh sách ứng viên.

Cách viết "tôi", "mình", "em", "của tôi" (có dấu) được hiểu là người đang dùng; "Minh" không dấu vẫn là tên người.

### 6.6 Đưa danh bạ vào system prompt

Danh sách project, nhóm, thành viên (≤ 80 người), sản phẩm (≤ 80) và repo (≤ 60) được đưa vào system prompt để LLM hiểu ngữ cảnh. Nếu vượt ngưỡng, LLM được hướng dẫn dùng công cụ tra cứu. Sửa `directory.json` không cần khởi động lại; cuộc trò chuyện mới đọc bản mới.

---

### 6.7 Ghi chú và nhắc nhở

| Hạng mục | Thiết kế |
|---|---|
| Lưu trữ | `notes.json` cạnh mã (cá nhân, trong `.gitignore`); ghi kiểu nguyên tử; file lỗi cú pháp thì từ chối ghi |
| Trường | `id`, `text`, `due` (YYYY-MM-DD), `time` (HH:MM), `people`, `issues`, `project`, `product`, `created`, `done`, `done_at`, `notified` |
| Ngày giờ | LLM quy đổi "mai", "thứ 2 tuần sau"…; system prompt ghi rõ thứ và ngày hôm nay, **tính lại cho mỗi cuộc trò chuyện**; tool kiểm tra định dạng, sai thì trả lỗi để LLM sửa |
| Hiển thị | Dải "Nhắc nhở hôm nay" trên web (đến hạn + quá hạn, nút Xong); system prompt chứa tối đa 10 nhắc nhở đến hạn; báo cáo sáng liệt kê nhắc nhở |
| Nhắc đúng giờ | `web.py` chạy luồng nền mỗi 60 giây: ghi chú có giờ, đã tới giờ, chưa nhắc → nhắn riêng Mattermost cho người dùng, đánh dấu `notified`. Chỉ chạy khi bật Mattermost |
| Xác nhận | Không cần (dữ liệu cá nhân, sửa hoặc xoá lại dễ) |

### 6.8 Nhiệm vụ quan trọng

| Hạng mục | Thiết kế |
|---|---|
| Lưu trữ | `important.json` cạnh mã (cá nhân, trong `.gitignore`); ghi kiểu nguyên tử; khoá trong tiến trình |
| Nhiệm vụ | `id`, `key` (issue Jira) hoặc `text` (việc ngoài Jira), `manual` (thêm tay), `sources` (id quy tắc đã đưa vào), `note`, `snap` (summary, status, người làm, ưu tiên, hạn, sprint; `prev_status` + `changed_at` khi trạng thái đổi), `missing` |
| Thêm tay | `important_add`: mã issue (kiểm tra tồn tại trên Jira), một lần theo JQL, hoặc text |
| Bỏ | `important_remove` theo # / mã issue / mọi việc đã xong. Mã bị bỏ được ghi vào `excluded[<id quy tắc>]` của **mọi quy tắc đang có** → các quy tắc đó không thêm lại; quy tắc tạo **sau** thì vẫn thêm. **Xoá quy tắc thì xoá luôn danh sách chặn của nó** (tạo lại quy tắc giống hệt sẽ thêm lại đủ việc). Thêm tay → bỏ chặn ở mọi quy tắc. "Thêm lại việc đã bỏ" (`restore_excluded`, `important_watch(id, restore_removed)`, `op=rule_restore`) bỏ chặn rồi chạy lại quy tắc. Mã quy tắc tăng dần theo `next_rule`, không dùng lại mã đã xoá. File cũ (`excluded` là danh sách chung) được chuyển sang các quy tắc đang có; không còn quy tắc thì bỏ |
| Quy tắc | `important_watch`: `project` (mã / tên; không khớp project thì thử tên value stream → các project của VS), `product`, `jql` (ghép AND), `only_open` (mặc định thêm `statusCategory != Done`), `interval_minutes` (1 phút – 7 ngày, mặc định 10), `max_items` (mặc định 50). JQL được chạy thử trước khi lưu; sai thì báo lỗi, không lưu. Có `id` → sửa / bật / tắt / xoá |
| Mỗi lần chạy | Chạy JQL; việc khớp: thêm mới (nguồn = quy tắc) hoặc cập nhật `snap`; việc của quy tắc không còn khớp (vd đã Done): bỏ nguồn, nếu không còn nguồn nào và không thêm tay thì bỏ khỏi danh sách. Lỗi Jira ghi vào `last_error`, giữ danh sách cũ |
| Điều kiện gần đúng | `tools._condition_jql(text)`: câu có toán tử JQL (`=`, `~`, `in (`, `is empty`, `order by`…) giữ nguyên; còn lại tách theo `,` `;` `+` "và", bỏ dấu (`norm`), khớp bảng `_COND_RULES` (ưu tiên, hạn, trạng thái, loại, sprint, chưa giao) và mẫu có tham số (trong N ngày, cập nhật N ngày, nhãn, có chữ, của / giao cho <tên> → `resolve_user`); cụm không hiểu → `ResolveError` kèm phần đã hiểu, không lưu. `_watch_detail` ghép project + điều kiện + `statusCategory != Done` |
| Khớp giá trị Jira | `JiraClient.jql_values(projects)`: `GET /project/{k}` (loại), `/project/{k}/statuses`, `/components`, `/versions` (chưa lưu trữ), `/issue/createmeta?expand=projects.issuetypes.fields` (trường `customfield_*` có `allowedValues` → `cf[id] = "giá trị"`), `/priority`; không có project thì `/issuetype`, `/status`; bước nào lỗi bỏ qua; cache 10 phút. `_match_jira_value(cụm, projects)`: bỏ từ chung ("nhiệm vụ", "các", "do", "của"…), so từng từ không dấu (trùng hoặc tiền tố ≥ 3 ký tự), điểm = tỉ lệ từ của cụm có trong giá trị (+ 0,15 × tỉ lệ ngược để ưu tiên giá trị cụ thể); nhận khi ≥ 0,75; hai giá trị cách nhau < 0,05 → `ResolveError{options, phrase}`; tiền tố loại (`loại`, `trạng thái`, `component`, `phiên bản`, `ưu tiên`, hoặc tên trường) + `:` → khớp đúng loại đó. Gọi khi cụm không khớp `_COND_RULES`, và khi "của / do X" không phải tên người |
| Vòng nền | `tick`: nhắc nhở, đọc quy tắc, từng quy tắc, làm mới việc thêm tay — mỗi bước bọc `_step`, lỗi bước này không chặn bước khác; `LOOP` (started, last_tick, ticks, errors) → `loop_status()` → `GET /api/important` `loop` |
| Ai chạy | `web.py`: luồng nền mỗi 30 giây chạy quy tắc tới hạn; việc thêm tay làm mới mỗi `IMPORTANT_REFRESH_MINUTES` (mặc định 15, 0 = tắt). Khi web tắt: `--run-schedules` (`chay-lich.bat`) cũng chạy quy tắc tới hạn, theo nhịp của Task Scheduler |
| Cờ | QUÁ HẠN, Sắp đến hạn (trong `IMPORTANT_SOON_DAYS` ngày, mặc định 7: "hôm nay" / "ngày mai" / "còn N ngày"), CHƯA GIAO người làm, Vừa đổi trạng thái (trong 24 giờ), KHÔNG TÌM THẤY trên Jira |
| Trạng thái hạn | `due_state`: `overdue` (hạn < hôm nay), `soon` (hôm nay ≤ hạn ≤ hôm nay + `IMPORTANT_SOON_DAYS`), `later` (xa hơn), `nodate` (không có hạn, gồm mọi việc ngoài Jira) |
| Nguồn | `source()`: issue Jira → "Jira" kèm "thêm thủ công" (`manual`) và/hoặc "tự cập nhật wN" (`sources`); việc ngoài Jira → "Thêm thủ công (ngoài Jira)" |
| Comment mới nhất | `snap.last_comment` = {người viết (username + tên hiển thị), thời điểm, nội dung rút gọn 600 ký tự} — comment có `created` lớn nhất; lấy khi chạy quy tắc, làm mới, thêm issue (search thêm trường `comment`, hoặc `get_issue`) |
| Lọc / sắp xếp | `select(items, due, sort, only_open)`: `due` ⊂ {overdue, soon, later, nodate}; `sort` = `added` / `due` (hạn tăng dần, không hạn cuối) / `assignee` (A → Z, chưa giao cuối, rồi theo hạn). Giao diện làm y hệt ở trình duyệt, lưu `impView` trong `localStorage` |
| Hiển thị | Tab **Nhiệm vụ quan trọng** (thanh Sắp xếp / Hiển thị, số liệu theo trạng thái hạn — bấm để lọc nhanh, bảng có cột Hạn kèm số ngày còn / quá, Nguồn, Comment mới nhất, nút Bỏ / Xong), tự tải lại 30 giây một lần khi đang mở; bảng quy tắc (thêm, Chạy ngay / Tắt / Xoá) ở tab **Tự động hoá** (mục 8A.6); system prompt có số việc đang mở, tối đa 5 việc có cờ và danh sách quy tắc |
| Lịch nhắc | `remind` trên từng nhiệm vụ: `at` (lần đầu), `repeat` = `none` / `daily` / `weekdays` / `weekly` / `interval` (`every` phút), `enabled`, `next`, `last`, `fired_at` (đã nhắc, chưa xem), `count`. Chỉ giờ (`HH:MM`) = hôm nay, đã qua thì ngày mai; một lần trong quá khứ thì báo lỗi |
| Khi tới giờ | Vòng nền 30 giây (`fire_reminders`, cũng chạy trong `--run-schedules`): đặt `fired_at`, tính lần kế tiếp (bỏ T7/CN với `weekdays`; máy tắt lâu thì bỏ các lần đã lỡ, chỉ nhắc bù một lần), nhắn riêng Mattermost cho người dùng nếu bật. Việc đã xong không nhắc |
| Hiển thị nhắc | `GET /api/notes` trả `important` (nhắc đã tới giờ, chưa xem): thanh **Đến giờ nhắc** đầu khung chat, nút Xong (việc ngoài Jira) / Để sau (`op=ack`, vẫn nhắc ở lần tới); thông báo trình duyệt (xin quyền khi tạo nhắc trên form; trang tải lại mỗi 30 giây); cờ ĐẾN GIỜ NHẮC trên tab Nhiệm vụ quan trọng. Thêm / sửa: chat hoặc tab Tự động hoá (`op=remind_set` / `remind_toggle` / `remind_off`) |
| Xác nhận | Không cần (dữ liệu cá nhân; quy tắc chỉ đọc Jira; nhắc nhở chỉ nhắn cho chính người dùng) |

## 7. Mattermost (tuỳ chọn)

`MM_ENABLED=false`, hoặc chưa điền URL và tài khoản, thì Mattermost tắt hẳn:
- `mm_send`, `mm_nudge`, `resolve_channel` và tham số `notify` bị **ẩn khỏi danh sách công cụ** gửi cho LLM;
- system prompt ghi rõ Mattermost đang tắt;
- không gửi thông báo thay đổi task;
- đồng bộ danh bạ bỏ qua Mattermost.

### 7.1 Luồng gửi

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant A as agent.py
    participant T as tools.py / notify.py
    participant J as Jira
    participant M as Mattermost
    U->>A: "Giục tiến độ sản phẩm thanh toán trong group"
    A->>T: prepare mm_nudge(product="thanh toán", via="channel")
    T->>J: JQL component = "Payment", đang mở
    T->>T: giám sát (Gitea) → lọc việc có cảnh báo → gom theo người
    T-->>A: kế hoạch gửi + xem trước (kênh, @mention, nội dung)
    A->>U: khung xác nhận
    U->>A: Đồng ý
    A->>M: POST /posts (kênh ~thanh-toan)
```

### 7.2 Chức năng

| Chức năng | Người nhận | Hình thức |
|---|---|---|
| Thông báo thay đổi task (tự động, `MM_NOTIFY_ON_CHANGE`) | Người đang làm issue (bỏ qua nếu là chính bạn) | Nhắn riêng: giao việc, chuyển người, đổi hạn/ưu tiên/tiêu đề, chuyển trạng thái, bình luận |
| `mm_send` | Người cụ thể / nhóm / sản phẩm / kênh | Có kênh: đăng kênh kèm @mention; không có kênh, hoặc `via=dm`: nhắn riêng từng người |
| `mm_nudge` | Người / nhóm / sản phẩm | Mặc định chỉ việc có cảnh báo; nhắn riêng từng người danh sách việc của họ, hoặc một tin vào kênh có mục riêng cho từng người kèm @mention |

### 7.3 Ánh xạ danh bạ

| Dữ liệu | Nguồn |
|---|---|
| Tài khoản Mattermost của thành viên | Tự khớp khi đồng bộ (theo email, nếu không được thì theo username); ghi đè bằng `"mattermost"` trong `directory.json` |
| Kênh | Các kênh bot là thành viên (`ref = team/tên-kênh`), khớp mờ theo tên và tên hiển thị |
| Kênh của nhóm / sản phẩm | `"channel"` trong `directory.json`; sản phẩm không có kênh riêng thì dùng kênh của nhóm phụ trách |
| Người nhận theo sản phẩm | Thành viên của `team` phụ trách, hoặc `owner` (Component Lead trên Jira) |

### 7.4 Xác thực

| Cách | Cấu hình | Hoạt động |
|---|---|---|
| Tài khoản + mật khẩu (Mattermost không cho dùng token) | `MM_USER`, `MM_PASSWORD` | `POST /api/v4/users/login` → token phiên (header `Token`), giữ trong bộ nhớ, dùng chung cho cả tiến trình. Gặp 401 thì đăng nhập lại một lần rồi thử lại |
| Token bot / personal access token | `MM_TOKEN` | Header `Authorization: Bearer`; được ưu tiên nếu có |

Nên dùng một user riêng cho trợ lý, không bật MFA. Tài khoản bật MFA không đăng nhập qua API bằng mật khẩu được. Tài khoản đăng nhập qua SSO (GitLab, SAML) cũng không dùng được; tài khoản LDAP/AD thì dùng được.

### 7.5 An toàn

- Mọi tin đều qua khung xác nhận, hiện đúng nội dung sẽ gửi.
- `--report` (chạy tự động) không gửi được tin, vì mọi thao tác ghi bị từ chối.
- `MM_MAX_RECIPIENTS` (mặc định 30) giới hạn số người nhận nhắn riêng trong một lần gửi.
- Mật khẩu Mattermost chỉ nằm trong `.env` (đã có trong `.gitignore`); token phiên chỉ giữ trong bộ nhớ, không ghi ra đĩa.
- Luật vai trò: `nudge_others` (Team Lead / leader: allow; dev: deny), `nudge_outside_scope` (warn).
- Nội dung do người dùng nhập được chèn nguyên văn (không qua `str.format`), nên ký tự `{}` trong tiêu đề không làm hỏng tin.

## 8. Vai trò người dùng

### 8.1 Xác định vai trò

Người dùng là `ME`, hoặc `JIRA_USER` nếu để trống. Vai trò được xác định theo thứ tự ưu tiên:

1. `ME_ROLE` trong `.env`
2. Trường `role` của người dùng trong `directory.json` (khai báo được qua prompt bằng `member_update`)
3. Là `manager` của project trong `directory.json` (qua prompt bằng `project_manage`), hoặc là Project Lead trên Jira nếu project chưa khai báo `manager` → **Team Lead**
4. Là `lead` của một nhóm trong `directory.json` (qua prompt bằng `team_update`) → **Trưởng nhóm**
5. Còn lại → **Dev**

`ME_ROLE=sm` (Scrum Master) chỉ đặt tường minh, không tự suy ra; xem mục 8A.

**Khi Jira không phân biệt Team Lead, trưởng nhóm, dev:** agent vẫn chạy bình thường, vì vai trò lấy từ danh bạ chứ không lấy từ quyền Jira. Cần khai báo đủ để tránh xác định sai:

| Thiếu thông tin | Hậu quả | Khai báo trong `directory.json` |
|---|---|---|
| Project Lead trên Jira là admin, không phải Team Lead | Admin bị coi là Team Lead | `"projects": [{"key": "ABC", "manager": "<Team Lead>"}]` |
| Không có nhóm | Trưởng nhóm chỉ thấy việc của mình, giống dev | `"teams": [{"name": "...", "lead": "...", "members": [...]}]` |
| Không có thông tin gì | Mọi người là dev, không giao việc hay giục người khác được | `"members": [{"username": "...", "role": "lead"}]` hoặc `ME_ROLE` trong `.env` |

Luật vai trò của agent là lớp bảo vệ, không phải kiểm soát quyền thật: ai cũng đổi được `ME_ROLE`, hoặc vào thẳng web Jira. Muốn chặn thật thì cấu hình Permission Scheme theo Project Role trên Jira (Assign Issues, Edit Issues, Transition Issues).

### 8.2 Phạm vi và trọng tâm

**Phạm vi giám sát** là hợp của hai tập, và một người có thể vừa là Team Lead vừa là trưởng nhóm (nhãn "Team Lead · Leader (Backend)"):

| Tập | Gồm |
|---|---|
| Project quản lý | Mọi issue đang mở trong project có `manager` (local) hoặc Project Lead (Jira) là người dùng, kể cả issue chưa giao |
| Thành viên nhóm | Mọi issue đang mở của thành viên các nhóm người dùng làm `lead`, ở **bất kỳ** project nào |

Dev (hoặc người chưa khai báo gì): chỉ việc của mình.

| | Team Lead | Trưởng nhóm | Dev |
|---|---|---|---|
| Project | Các project quản lý (không có thì lấy tất cả) | Project của nhóm | Project được giao việc |
| Thành viên (dùng cho luật giao việc / giục) | Người trong project quản lý ∪ thành viên nhóm | Thành viên nhóm | Chính mình |
| JQL mặc định | `(project in (quản lý) OR assignee in (nhóm))`: dùng chung cho Team Lead và trưởng nhóm, lấy phần có khai báo | | `assignee = tôi` |
| Báo cáo tập trung vào | Tiến độ, trễ hạn, phân bổ nguồn lực | Ai kẹt, PR chờ review, ai ít việc | Việc hôm nay, hạn sắp tới, PR của mình |

**Cảnh báo hiệu suất cá nhân** — **mặc định tắt** (`PERFORMANCE_WARNINGS` trống hoặc `false`); chỉ bật khi `true` / `1` / `yes` / `on`. Đọc qua `config.perf_warnings()`; cần khởi động lại. Khi tắt:

| Chỗ | Khi tắt |
|---|---|
| `tools._member_summary` (thẻ thành viên tab Giám sát, kết quả `monitor` trả cho LLM) | Chỉ còn `user`, `name`, `in_team`, `open`; bỏ `flagged`, `overdue`, `last_commit`; xếp theo tên thay vì theo số cảnh báo |
| `roles.prompt_block` | Trọng tâm Team Lead / trưởng nhóm lấy `ROLE_GUIDE_NO_PERF` (theo việc, không "ai đang kẹt"); thêm `NO_PERF_RULE`: không xếp hạng / so sánh / đánh giá người kể cả khi tự đếm được, hỏi kiểu đó thì trả lời là đang tắt |
| Giao diện | `/api/me` trả `ui.perf_warnings`; thẻ thành viên chỉ hiện số việc; gợi ý "có ai đang kẹt" đổi thành "việc nào đang đứng yên" |
| Giữ nguyên | Cờ trên từng issue, `user_workload` (khi hỏi về một người), `team_overview` (gợi ý ai ít việc để giao), `mm_nudge` (người dùng chủ động) |

### 8.3 Luật thao tác (`POLICY` trong `roles.py`)

| Hành động | Team Lead | Trưởng nhóm | Dev |
|---|---|---|---|
| Giao việc cho người khác | allow | allow | **deny** |
| Giao việc ngoài phạm vi | warn | warn | **deny** |
| Sửa / chuyển trạng thái issue của người khác | allow | allow trong nhóm, warn ngoài nhóm | **deny** |
| Bình luận vào issue của người khác | allow | allow | warn |
| Giục tiến độ người khác | allow | allow | **deny** |
| Giục người ngoài phạm vi | warn | warn | **deny** |

`allow`: cho phép. `warn`: cho phép nhưng hiện ⚠ chữ đỏ trên khung xác nhận. `deny`: chặn, LLM giải thích cho người dùng.

Khi dev tạo việc mà không ghi người nhận, việc tự giao cho chính dev đó.

> **Lưu ý về bảo mật:** đây là lớp bảo vệ của agent. Quyền thật vẫn do Jira áp theo tài khoản `JIRA_USER`. Khuyến nghị mỗi người dùng **tài khoản Jira của chính mình**.

---

## 8A. Scrum Master: lịch sprint, value stream, lịch nhiệm vụ

### 8A.1 Lịch sprint

| Hạng mục | Thiết kế |
|---|---|
| Quy ước | PI*a* + Iteration *b* = **Sprint a.b** (vd PI2 Iteration 3 = Sprint 2.3). Lưu `{pi, iteration, code, name, start, end}` trong `sprint_calendar.json` |
| Nguồn | Trang Confluence `CONFLUENCE_PAGE`; REST `GET /rest/api/content/{id}?expand=body.storage,version`, Basic auth |
| Bảng HTML | Đọc mọi `<table>`, dựng lưới có `rowspan`/`colspan`; nhận cột theo tiêu đề (PI, Iteration, Start/Bắt đầu, End/Kết thúc) hoặc một cột "Sprint 2.3"; bỏ dòng không có ngày (IP, nghỉ lễ) |
| Bảng là ảnh | Không có bảng HTML → tải ảnh đính kèm của trang, gửi cho LLM (định dạng `image_url` data URI) với lời nhắc trả JSON; ngày chấp nhận nhiều định dạng. Tắt bằng `CALENDAR_VISION=false` |
| Ngày | `dd/mm/yyyy`, `dd/mm` (năm gần hôm nay nhất, xử lý vắt năm), `yyyy-mm-dd`, `12-Dec-2026`… |
| Kiểm tra | Cảnh báo ngày kết thúc trước ngày bắt đầu, trùng mã, chồng ngày (đọc ảnh có thể sai) |
| Lịch đồng bộ | Mỗi ngày lúc `CALENDAR_SYNC_TIME` (trong vòng lập lịch); nút "Đồng bộ" trên tab Scrum; `--sync-calendar` |
| Lỗi | Sai mật khẩu / mạng / không đọc được → **giữ lịch cũ**, báo lỗi; lưu kèm diff so với lần trước |
| Nhập tay | `sprint_calendar_set`: dòng `2.3 30/11 11/12`, gộp hoặc thay toàn bộ |

**Cấu hình Confluence và mật khẩu.** Mật khẩu không bao giờ đi qua LLM:

| Cách | Xử lý |
|---|---|
| `.env` | `CONFLUENCE_URL` (tuỳ chọn, mặc định suy từ link), `CONFLUENCE_PAGE`, `CONFLUENCE_USER`, `CONFLUENCE_PASSWORD` |
| Lệnh chat `/confluence url|user|password …` | `web.py`/`main.py` chặn trước khi tới agent, ghi `.env` bằng `config.save_env` (ghi nguyên tử, cập nhật biến đang chạy); lịch sử chat hiện `••••••••` |
| Form tab Scrum | POST thẳng `/api/scrum/confluence` → `.env` |
| `confluence_settings` (công cụ LLM) | Chỉ nhận link trang và tài khoản; mô tả công cụ và system prompt cấm hỏi mật khẩu |

### 8A.2 Value stream (VS)

`directory.json` → `value_streams`: `{name, code, aliases, pms[], projects[], sprint_match[], channel}` (gộp theo `name`).

**Ghép sprint Jira với VS:** tên sprint chứa một chuỗi nhận diện (`sprint_match`, mặc định tên / mã / biệt danh VS, so khớp nguyên từ) **và** mã sprint đứng riêng (`2.3` khớp `VS Payment Sprint 2.3`, không khớp `Sprint 2.31` hay `12.3`). Sprint lấy từ các board Scrum của project VS, hoặc mọi board Scrum nếu VS không khai báo project; `SprintIndex` gom một lần cho mỗi lượt chạy.

### 8A.3 Lịch nhiệm vụ

| Trường quy tắc | Giá trị |
|---|---|
| `event` | `sprint_end`, `sprint_start` (mốc lấy từ lịch sprint), `daily` |
| `offset` | Số ngày so với mốc, âm = trước; tính theo **ngày làm việc** khi `SCHEDULE_WORKDAYS=true` |
| `time` | HH:MM (giờ máy chạy) |
| `action` | `vs_remaining`: việc chưa xong (`statusCategory != Done`) trong sprint Jira của từng VS, nhóm theo người làm, gửi Team Lead của VS · `remind_close`: nhắc Team Lead đóng sprint, kèm số việc còn lại · `message`: tin tự do, biến `{sprint}` `{start}` `{end}` |
| `vs` | `all` hoặc danh sách VS; `via=channel` thì đăng kênh của VS và @Team Lead |

Ví dụ yêu cầu: "trước khi kết thúc sprint 2 ngày tổng hợp việc còn lại của VS gửi Team Lead" → `sprint_end, offset -2, 09:00, vs_remaining`; "7h sáng ngày cuối sprint nhắc Team Lead đóng sprint" → `sprint_end, offset 0, 07:00, remind_close`.

**Vòng chạy (`scheduler.tick`):**
1. Đồng bộ lịch sprint nếu tới `CALENDAR_SYNC_TIME` và hôm nay chưa đồng bộ.
2. Với mỗi quy tắc đang bật, tính các lần chạy rơi vào cửa sổ `[now − SCHEDULE_GRACE_HOURS, now]`.
3. Bỏ qua lần đã có trong `schedule_state.json` (khoá `rule|sprint` hoặc `rule|ngày`). Máy tắt đúng giờ, bật lại trong cửa sổ thì gửi bù; quá cửa sổ thì bỏ.
4. Soạn tin, gửi qua Mattermost; Mattermost tắt thì đưa vào ghi chú "Nhắc nhở hôm nay".
5. Ghi kết quả (người nhận, lỗi, ghi chú như "VS chưa khai báo Team Lead"). Dấu cũ hơn 120 ngày bị xoá.

File khoá `schedule.lock` (kẹt quá 10 phút thì bỏ) để web và Task Scheduler trên cùng máy không chạy chồng.

| Nơi chạy | Cách |
|---|---|
| Web đang mở | Luồng nền mỗi 60 giây |
| Máy local không mở web | Task Scheduler chạy `chay-lich.bat` (`main.py --run-schedules`) 15 phút/lần |
| Không phụ thuộc máy local | `Jenkinsfile.schedules.example`; workspace phải giữ `schedule_state.json`; chỉ chọn **một** nơi chạy |

Tạo / sửa quy tắc qua chat đều có khung xác nhận hiện mô tả và 2–3 lần chạy tới; `schedule_preview` và nút "Xem trước" cho xem đúng tin sẽ gửi; "Gửi ngay" có bước xác nhận.

### 8A.4 Vai trò `sm`

| | Scrum Master |
|---|---|
| Phạm vi | Project của các VS (chưa khai báo thì mọi project); thành viên: mọi người |
| Trọng tâm | Lịch sprint, mốc kết thúc, tiến độ sprint theo VS, nhắc Team Lead |
| POLICY | Giao việc / sửa issue người khác: warn; bình luận: allow; `manage_schedule`, `manage_vs`: allow (pm allow, lead warn, dev deny) |

### 8A.5 Giao diện: tab Scrum

Với vai trò `sm`, tab **Giám sát** ẩn mặc định (`roles.show_monitor_tab()`): `UI_SHOW_MONITOR=true/false` cố định, để trống thì theo vai trò; `/api/me` trả `ui.show_monitor`, giao diện đọc lại sau mỗi lượt chat nên đổi qua `ui_settings` có hiệu lực ngay. Chỉ ẩn giao diện; công cụ `monitor` và `/api/report` vẫn hoạt động.

Tab Scrum: bảng lịch sprint (sprint đang chạy tô màu, số ngày còn lại, cảnh báo, nguồn và lần đồng bộ), bảng VS và Team Lead, form Confluence. API: `GET /api/scrum`, `POST /api/scrum/sync`, `/api/scrum/confluence`.

### 8A.6 Giao diện: tab Tự động hoá

Gom các nhiệm vụ trợ lý tự chạy (đọc `GET /api/scrum` và `GET /api/important`):

| Phần | Nội dung | Thêm | Xoá |
|---|---|---|---|
| Lịch nhắc theo sprint (`schedules.json`) | Bảng quy tắc: lần chạy tới, lần gần nhất, Xem trước / Gửi ngay / Bật-Tắt / Xoá | Form (việc cần làm, mốc, số ngày trước/sau, giờ, VS, kênh / nội dung / người nhận khi gửi tin, gửi qua) → `POST /api/scrum/rule` `op=add` không `execute` trả nội dung xem trước của `prep_schedule_add` (luật vai trò, cảnh báo ⚠) → **Đồng ý lưu** gửi lại với `execute=true` | `op=delete`: xem trước của `prep_schedule_update(delete)` → **Đồng ý xoá** |
| Nhắc nhở nhiệm vụ quan trọng (`important.json`) | Bảng: nhiệm vụ, lịch, lần tới, gần nhất, số lần; Xong / Tắt-Bật / Xoá (chỉ bỏ lịch nhắc, giữ nhiệm vụ) | Form: chọn nhiệm vụ có sẵn hoặc nhập việc mới (không có trên Jira) + ghi chú, lặp lại, ngày, giờ, mỗi N giờ/phút → `POST /api/important` `op=remind_set` | `op=remind_off` (hộp xác nhận của trình duyệt) |
| Tự cập nhật nhiệm vụ quan trọng (`important.json`) | Bảng quy tắc: số việc, lần gần nhất / tới, Chạy ngay / Bật-Tắt / Xoá | Form (project hoặc VS, chu kỳ phút/giờ, JQL thêm, chỉ việc chưa xong) → `POST /api/important` `op=rule_add`; JQL chạy thử trước khi lưu | `op=rule_delete` (hộp xác nhận của trình duyệt; dữ liệu cá nhân) |

### 8A.7 Bố cục chia đôi

- `main` = `#view-chat` (rộng `--chat-w`, mặc định 50%) + `#splitter` + `#side` (các tab còn lại). Mỗi nửa tối thiểu 300 px.
- Thanh kéo: Pointer Events + `setPointerCapture`; phím ← → đổi 3%; nhấp đúp về 50%. Kích thước (`chatW`) và tab bên phải đang mở (`sideView`) lưu trong `localStorage`.
- `#side` là container (`container: side / inline-size`): khi nửa phải hẹp hơn 760 px, bảng Giám sát / Nhiệm vụ quan trọng hiện dạng thẻ như trên điện thoại.
- Màn hình ≤ 720 px: không chia đôi, hiện nút **Trò chuyện**, chuyển tab như trước (`#app[data-m]`).

---

## 9. ci-checker

### 9.1 Luồng xử lý

```mermaid
sequenceDiagram
    actor D as Dev
    participant G as Gitea
    participant J as Jenkins
    participant C as ci_check.py
    participant JI as Jira
    participant L as LiteLLM

    D->>G: git push
    G->>J: webhook
    J->>J: checkout repo dự án + repo ci-checker
    J->>C: chạy ở thư mục gốc workspace
    C->>C: git log từ GIT_PREVIOUS_SUCCESSFUL_COMMIT..GIT_COMMIT
    C->>JI: tra từng mã issue
    opt CI_AI_REVIEW
        C->>L: diff + mô tả issue
        L-->>C: nhận xét
    end
    C->>JI: bình luận (commit, link build, AI review); To Do → In Progress
    C->>G: trạng thái commit "jira-check" ✓/⚠/✗
    C-->>J: mã thoát 0 / 3 / 1 + ci-jira-report.md
```

### 9.2 Kiểm tra và hành động

| Bước | Chi tiết | Cấu hình |
|---|---|---|
| Lấy commit | Từ lần build thành công gần nhất (bỏ commit merge); nếu lịch sử bị viết lại thì chỉ lấy commit cuối; tối đa 50 | `CI_MAX_COMMITS` |
| Bỏ qua | Commit bắt đầu bằng `Merge`, `Revert`, `[skip-jira]` | `CI_IGNORE_PATTERN` |
| Mã issue | Lấy từ commit message; nếu không có thì lấy từ tên branch và **cảnh báo**; vẫn không có thì **vi phạm** | `CI_PROJECT_KEYS` |
| Đối chiếu Jira | Issue không tồn tại → vi phạm. Đã Done, người commit khác người được giao, hoặc chưa giao ai → cảnh báo | |
| Bình luận Jira | Danh sách commit (link Gitea), link build, AI review | `CI_JIRA_COMMENT` |
| Chuyển trạng thái | To Do → In Progress | `CI_AUTO_TRANSITION`, `CI_IN_PROGRESS_STATUS` |
| Trạng thái Gitea | `success` / `warning` / `failure` trên commit mới nhất | `CI_GITEA_STATUS` (token cần quyền ghi repo) |
| AI review | Diff (tối đa 12.000 ký tự) so với mô tả issue: mức đáp ứng, rủi ro, phần thiếu | `CI_AI_REVIEW`, `CI_AI_MAX_DIFF` |

**Kết quả build**

| Mã thoát | Ý nghĩa | Jenkins |
|---|---|---|
| 0 | Sạch | SUCCESS |
| 3 | Có cảnh báo, hoặc có vi phạm khi chưa bật strict | UNSTABLE |
| 1 | Có vi phạm khi `CI_STRICT=true` | FAILURE |

Báo cáo được lưu thành artifact `ci-jira-report.md`. Có thể chạy thử không ghi gì bằng `--dry-run`.

### 9.3 Triển khai

- Mã ci-checker nằm ở repo Gitea riêng (`devops/ci-checker`). Mỗi build, Jenkins checkout vào `.ci-checker/`, nên sửa ci-checker chỉ cần push.
- Credentials trong Jenkins: `jira-bot`, `gitea-token`, `gitea-cred`, `litellm-key`.
- Node Windows: bước `bat`, `chcp 65001`, `PYTHONUTF8=1`. Nên đặt `PYTHON` bằng đường dẫn đầy đủ, vì Jenkins chạy dưới tài khoản dịch vụ.
- Lộ trình khuyến nghị: chạy `CI_STRICT=false` trong 1–2 tuần, sau đó mới bật strict.

---

## 10. Báo cáo sáng

| Cách chạy | Chi tiết |
|---|---|
| Jenkins (khuyên dùng) | `Jenkinsfile.report.example`: `cron('H 8 * * 1-5')`, chạy `main.py --report`, lưu artifact `bao-cao-sang.md`, có đoạn mẫu gửi email |
| Windows Task Scheduler | `bao-cao.bat`, kết quả lưu vào `reports\YYYY-MM-DD.md` |

Báo cáo **chỉ đọc**, theo phạm vi và trọng tâm của vai trò người dùng, có truy xuất Jira, Gitea và LLM. Token Gitea cho job này chỉ cần quyền đọc.

---

## 11. LLM

| Hạng mục | Thiết kế |
|---|---|
| Kết nối | LiteLLM proxy theo chuẩn OpenAI: `POST {LLM_BASE_URL}/chat/completions`, `Authorization: Bearer <virtual key>` |
| Model | qwen3.6-27b trên Ollama; tên lấy đúng theo `GET /v1/models` của LiteLLM |
| Function calling | Bắt buộc với pm-agent. Admin LiteLLM nên khai báo `ollama_chat/` (không dùng `ollama/`) và bật `supports_function_calling` |
| Kiểm tra | `check_llm.py`: danh sách model, chat thường, function calling |

**Khuyến nghị vận hành**

| Hạng mục | Khuyến nghị | Lý do |
|---|---|---|
| `num_ctx` của Ollama | ≥ 32.768 | Mặc định quá nhỏ; schema 20 công cụ cộng kết quả giám sát sẽ bị cắt |
| `LLM_TEMPERATURE` | 0,6 (mã mặc định 0,2) | Qwen khuyến nghị 0,6–1,0; nhiệt độ quá thấp dễ khiến câu trả lời lặp |
| Chế độ thinking | Tắt cho giao việc, bật cho AI review | Mỗi vòng có thể mất 10–60 giây |
| `LLM_TIMEOUT` | 300 giây | Model 27B chạy chậm |
| Giới hạn key LiteLLM | Theo dõi lỗi 429 | Báo cáo và AI review gọi LLM nhiều lần |

---

## 12. Bảo mật

| Rủi ro | Biện pháp |
|---|---|
| LLM tự ghi sai vào Jira | Mọi thao tác ghi đi qua `prepare` và xác nhận của người dùng; `--report` chỉ đọc |
| Vượt quyền theo vai trò | `POLICY` chặn hoặc cảnh báo; Jira vẫn áp quyền thật của tài khoản |
| Lộ mật khẩu | `.env` nằm trong `.gitignore`; trên Jenkins dùng Credentials; không commit `user_map.json` hay cache |
| Truy cập web trái phép | Mặc định chỉ `127.0.0.1`; `WEB_PASSWORD` + cookie ký HMAC; đăng nhập sai bị chờ 1 giây |
| Quyền Gitea quá rộng | pm-agent chỉ cần token đọc; ci-checker cần quyền ghi chỉ để gắn trạng thái commit |
| Prompt injection từ nội dung issue/commit | Kết quả công cụ chỉ là dữ liệu; mọi thao tác ghi vẫn cần người duyệt |
| Lộ mật khẩu Confluence cho LLM | Lệnh `/confluence password` xử lý tại máy, không vào lịch sử gửi LLM; công cụ LLM không có tham số mật khẩu; form web ghi thẳng `.env` |
| Lịch nhắc gửi trùng / gửi nhầm | Dấu đã gửi theo `quy tắc|sprint`, khoá chạy, cửa sổ gửi bù có giới hạn; tạo/sửa quy tắc cần xác nhận; xem trước tin |
| Gửi tin hàng loạt hoặc nhầm người | Xem trước nội dung, danh sách người nhận và kênh trên khung xác nhận; `MM_MAX_RECIPIENTS`; luật `nudge_*`; tài khoản trợ lý chỉ đăng được vào kênh nó tham gia |
| HTTP không mã hoá | Chỉ dùng trong LAN; truy cập từ ngoài thì đặt sau Nginx/IIS có HTTPS |

---

## 13. Cấu hình

### 13.1 pm-agent (`.env`)

| Nhóm | Biến |
|---|---|
| LLM | `LLM_BASE_URL`, `LLM_CHAT_PATH`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TEMPERATURE`, `LLM_TIMEOUT` |
| Jira | `JIRA_URL`, `JIRA_USER`, `JIRA_PASSWORD`, `JIRA_DEFAULT_PROJECT`, `JIRA_SPRINT_FIELD`, `SPRINT_WARN_DAYS`, `JIRA_PI_FIELD`, `JIRA_START_DATE_FIELD`, `JIRA_END_DATE_FIELD`, `JIRA_DATE_FIELDS_AUTO`, `JIRA_DEFAULT_START_TODAY` |
| Gitea | `GITEA_URL`, `GITEA_TOKEN`, `GITEA_REPOS` (để trống thì dùng danh bạ) |
| Giám sát / mạng | `STALE_DAYS`, `MONITOR_MAX_ISSUES`, `COMMIT_SCAN_LIMIT`, `VERIFY_SSL`, `PROXY_BYPASS`, `CONNECT_TIMEOUT` |
| Web | `WEB_HOST`, `WEB_PORT`, `WEB_PASSWORD`, `UI_SHOW_MONITOR` |
| Danh bạ | `DIRECTORY_SYNC_HOURS`, `DIRECTORY_SYNC_PROJECTS`, `DIRECTORY_SYNC_GROUPS` |
| Người dùng | `ME`, `ME_ROLE` (`sm`/`pm`/`lead`/`dev`) |
| Scrum Master | `CONFLUENCE_URL`, `CONFLUENCE_PAGE`, `CONFLUENCE_USER`, `CONFLUENCE_PASSWORD`, `CALENDAR_SYNC_TIME`, `CALENDAR_VISION`, `SCHEDULE_WORKDAYS`, `SCHEDULE_GRACE_HOURS` |
| Mattermost (tuỳ chọn) | `MM_ENABLED`, `MM_URL`, `MM_USER`, `MM_PASSWORD` (hoặc `MM_TOKEN`), `MM_TEAM`, `MM_NOTIFY_ON_CHANGE`, `MM_MAX_RECIPIENTS` |

### 13.2 ci-checker (Jenkinsfile + Credentials)

| Nhóm | Biến |
|---|---|
| Kết nối | `JIRA_URL`, `JIRA_USER`, `JIRA_PASSWORD`, `GITEA_URL`, `GITEA_TOKEN`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| Hành vi | `CI_PROJECT_KEYS`, `CI_STRICT`, `CI_JIRA_COMMENT`, `CI_AUTO_TRANSITION`, `CI_IN_PROGRESS_STATUS`, `CI_GITEA_STATUS`, `CI_AI_REVIEW`, `CI_AI_MAX_DIFF`, `CI_MAX_COMMITS`, `CI_IGNORE_PATTERN` |
| Windows | `PYTHONUTF8=1`, `PYTHON` |

---

## 14. Yêu cầu và cài đặt

| | pm-agent | ci-checker |
|---|---|---|
| Hệ điều hành | Windows (cũng chạy được trên Linux) | Jenkins node Windows (có ghi chú cách đổi sang Linux) |
| Python | 3.9 – 3.13, 64-bit (khuyên dùng 3.12 / 3.13) | 3.9 – 3.13 |
| Gói pip | `requests`, `reportlab` (kéo theo `pillow`) | `requests` |
| Khác | Trình duyệt | `git` |

Đã chạy thử đủ 5 phiên bản 3.9 – 3.13. Python 3.9 đã hết hạn hỗ trợ bảo mật (10/2025), nên dùng 3.12 hoặc 3.13 khi có thể. `pip` tự chọn bản thư viện hợp với từng phiên bản:

| Python | requests | reportlab | pillow |
|---|---|---|---|
| 3.9 | 2.32.x | 4.5.x | 11.3.x |
| 3.10 | mới nhất | 4.5.x | 12.x |
| 3.11 – 3.13 | mới nhất | 4.5.x | mới nhất |

`reportlab` giữ bản 4.x (`<5`) cho mọi phiên bản: 5.x khai báo hỗ trợ 3.9 nhưng từ chối chạy trên 3.9. Python ngoài khoảng 3.9 – 3.13 vẫn chạy nhưng in cảnh báo (`config.python_warning()`).

Máy không có Internet: chạy `tai-thu-vien-py39.bat <phiên bản Python của máy đích>` trên máy có Internet (tải bản Windows 64-bit vào `wheels\`; `pillow` không có bản thuần Python nên phải đúng phiên bản), chép sang, rồi chạy `cai-offline.bat`. Lệnh tương đương: `pip download -r requirements.txt -d wheels --python-version 3.11 --implementation cp --platform win_amd64 --only-binary=:all:` trên máy có mạng, rồi `pip install --no-index --find-links wheels -r requirements.txt`. Lưu ý: `pip download` xét điều kiện `python_version` trong requirements theo Python của MÁY TẢI, nên `requirements.txt` ghi một dòng `reportlab>=4.1,<5` cho mọi phiên bản (reportlab 5.x không chạy trên 3.9). `ci-checker` chỉ cần `requests` nên vẫn tải bản thuần Python (`--platform any`).

**Các bước triển khai**

1. Tạo hai repo trên Gitea: `devops/pm-agent`, `devops/ci-checker`.
2. Máy local: `py -m pip install -r requirements.txt`, tạo `.env`, chạy `py check_connections.py` và `py check_llm.py`, rồi `start-web.bat`.
3. Danh bạ tự đồng bộ. Khai báo phần Jira không có, **qua prompt** ("nhóm tôi gồm…", "tôi quản lý dự án…") hoặc sửa tay `directory.json`, rồi commit file này vào repo pm-agent.
4. (Tuỳ chọn) Mattermost: tạo user riêng cho trợ lý (hoặc bot nếu được phép), thêm vào các kênh nhóm/sản phẩm, điền `MM_*`, chạy `py check_mattermost.py`.
5. Jenkins: tạo Credentials; chép stage "Jira check" vào Jenkinsfile của từng repo dự án; tạo job báo cáo sáng.
6. Chép `directory.json` sang repo ci-checker để đối chiếu người commit.

---

## 15. Xử lý sự cố

**Công cụ kiểm tra**

| Script | Kiểm tra |
|---|---|
| `py check_jira_fields.py ABC Task` | Trường ngày bắt đầu / kết thúc và trường Sprint agent đang dùng; board, sprint của project; trường có trên màn hình tạo issue chưa |
| `py check_connections.py` | Với Jira, Gitea, LiteLLM, Mattermost: phân giải tên máy, mở cổng TCP, HTTP trực tiếp, HTTP qua proxy hệ thống, đăng nhập Jira; in nguyên nhân và cách sửa |
| `py check_llm.py` | LiteLLM: danh sách model, chat thường, function calling |
| `py check_mattermost.py [--send-test]` | Đăng nhập Mattermost, các kênh tài khoản tham gia, thành viên chưa khớp tài khoản, gửi thử tin cho chính bạn |
| `py ci_check.py --dry-run` | ci-checker: chạy đầy đủ nhưng không ghi gì lên Jira/Gitea |
| Tab Giám sát → dòng trạng thái danh bạ | Lần đồng bộ gần nhất và lỗi nếu có |

**Lỗi thường gặp**

| Hiện tượng | Nguyên nhân | Cách sửa |
|---|---|---|
| `ConnectTimeoutError`, `Max retries exceeded` khi đồng bộ danh bạ hoặc gọi Jira; trình duyệt vẫn mở được Jira | Python đi qua proxy hệ thống (Internet Options) mà proxy không ra được server nội bộ. Hay gặp nhất trên Windows | `PROXY_BYPASS=true` trong `.env` |
| Mở cổng bị hết thời gian chờ | Firewall, chưa bật VPN, sai cổng | So sánh với URL mở được bằng trình duyệt **trên chính máy đó** |
| Mở cổng bị từ chối | Sai cổng hoặc sai http/https | Sửa URL |
| HTTP 404 khi gọi Jira | Jira chạy dưới đường dẫn con | `JIRA_URL=http://may-chu:8080/jira` |
| Jira 401 / 403 | Sai mật khẩu; tài khoản bị khoá cần CAPTCHA; thiếu quyền trên Jira | Đăng nhập lại trên web; kiểm tra Permission Scheme |
| Mattermost: đăng nhập thất bại | Sai mật khẩu; tài khoản bật MFA; tài khoản SSO | Dùng user riêng, không MFA, đăng nhập bằng mật khẩu (LDAP được) |
| Mattermost: không đăng được vào kênh | Tài khoản trợ lý chưa là thành viên kênh | Thêm tài khoản vào kênh, chạy lại `check_mattermost.py` |
| Agent "quên" công cụ, bịa username | Ngữ cảnh bị cắt do `num_ctx` của Ollama quá nhỏ | Nhờ admin đặt `num_ctx` ≥ 32768 |
| Model trả lời bằng chữ thay vì gọi công cụ | LiteLLM khai báo model bằng `ollama/` | Đổi sang `ollama_chat/`, bật `supports_function_calling` |
| Task mới có end date trùng start date (trên Gantt/plugin) | Agent mới ghi Due Date; plugin dùng trường Start/End date riêng | Chạy `py check_jira_fields.py ABC Task`; đặt `JIRA_START_DATE_FIELD` / `JIRA_END_DATE_FIELD` nếu dò sai; nhờ admin thêm trường vào Create/Edit Screen |
| "Đã dừng vì vượt quá số bước" | Yêu cầu cần hơn 12 vòng LLM | Chia nhỏ yêu cầu, hoặc nhắn "tiếp tục" |
| Tiếng Việt lỗi font trong console/Jenkins | Bảng mã Windows không phải UTF-8 | Đã xử lý trong code; trên Jenkins dùng `chcp 65001` và `PYTHONUTF8=1` |

### 15.x Mã project không tồn tại

`The value "XYZ" does not exist for the field 'project'`: Jira không có project `XYZ` hoặc `JIRA_USER` không có quyền *Browse Projects*. Nguồn mã sai thường gặp: khai báo tay trong `directory.json` (nhóm, value stream, `manager`, sản phẩm), quy tắc tự cập nhật lưu JQL cũ, project đã đổi mã. Trợ lý kiểm tra trước (`check_project_key`), báo nơi khai báo; `check_connections.py` liệt kê mọi mã sai. Phạm vi giám sát mặc định bỏ mã sai thay vì hỏng cả báo cáo.

## 16. Hạn chế đã biết

| Hạn chế | Ảnh hưởng | Hướng xử lý |
|---|---|---|
| Chưa kiểm thử với hệ thống thật | Mới thử với Jira, Gitea, LLM giả lập và repo git mẫu | Chạy `check_llm.py`, `--dry-run`, thử khoảng 10 prompt thật trước khi dùng chính thức |
| Web dùng `http.server`, một mật khẩu chung | Phù hợp một người hoặc nhóm nhỏ | Chuyển sang FastAPI + LDAP/AD nếu nhiều người dùng |
| Quét commit theo số lượng gần nhất | Issue cũ, ít hoạt động có thể bị báo "chưa có code" | Tăng `COMMIT_SCAN_LIMIT` hoặc gắn repo với project |
| Chất lượng AI review | Model 27B, chỉ để tham khảo | Không thay thế người review |
| `jira_client.py` có ở cả hai gói | Sửa một nơi phải sửa cả nơi kia | Tách thành thư viện dùng chung nếu thay đổi nhiều |
| Vai trò do agent áp dụng | Lách được nếu dùng chung một tài khoản Jira có quyền rộng; Jira không phân role thì cần khai báo tay | Mỗi người dùng tài khoản Jira riêng; khai báo `manager`/`lead`/`role` trong `directory.json` (mục 8.1) |
| Sản phẩm không có component trên Jira | Chỉ issue tạo qua agent mới có nhãn `sp-...`; issue cũ không nhận diện được thuộc sản phẩm nào | Dùng Component trên Jira |
| Mattermost bằng tài khoản/mật khẩu | Không dùng được tài khoản bật MFA hoặc SSO; mật khẩu nằm trong `.env` | User riêng cho trợ lý, không MFA; chuyển sang token khi Mattermost cho phép |
| Đọc lịch từ ảnh | Cần model hỗ trợ ảnh qua LiteLLM; số liệu đọc từ ảnh có thể sai | Xem cảnh báo kiểm tra trên tab Scrum; ưu tiên bảng HTML trên Confluence; nhập tay qua chat |
| Confluence bằng tài khoản/mật khẩu | Không dùng được khi bật CAPTCHA sau nhiều lần sai, hoặc SSO | Tài khoản riêng chỉ đọc; đăng nhập web một lần để gỡ CAPTCHA |
| Lịch nhắc theo giờ máy chạy | Máy tắt quá `SCHEDULE_GRACE_HOURS` thì bỏ lần đó; hai máy khác nhau không chia sẻ dấu đã gửi | Chạy trên Jenkins, chỉ một nơi |
| ci-checker chưa có `PROXY_BYPASS`, `CONNECT_TIMEOUT` | Jenkins sau proxy có thể gặp lỗi kết nối như pm-agent | Đồng bộ `jira_client.py`/`gitea_client.py` mới từ pm-agent sang ci-checker nếu gặp |

## 17. Hướng mở rộng

- Báo cáo sáng đăng thẳng vào kênh Mattermost; hành động lịch mới: giục tiến độ tự động, burndown theo VS.
- ci-checker nhắn người commit khi commit vi phạm quy ước.
- Tham số `AGENT_MAX_STEPS`; bật/tắt thinking riêng cho từng loại việc.
- Chế độ `--report --no-llm`: bảng số liệu, không tốn lượt gọi LLM.
- Webhook Gitea gọi trực tiếp để cập nhật Jira theo thời gian thực, không chờ Jenkins.
- Tab "Danh bạ" trên web để sửa biệt danh và nhóm mà không cần mở file JSON.

---

## Phụ lục: cấu trúc thư mục

```
pm-agent/
├── agent.py               vòng lặp agent, system prompt
├── important.py           nhiệm vụ quan trọng + quy tắc tự cập nhật
├── exports.py             tạo file PDF (reportlab)
├── tools.py               56 công cụ, giám sát, prepare
├── confluence_client.py   Confluence REST
├── sprint_calendar.py     lịch sprint (sprint_calendar.json)
├── value_streams.py       VS, ghép sprint Jira
├── scheduler.py           lịch nhiệm vụ (schedules.json, schedule_state.json)
├── notes.py               ghi chú / nhắc nhở (notes.json)
├── roles.py               vai trò, phạm vi, POLICY
├── mattermost_client.py   Mattermost API v4
├── notify.py              soạn / xem trước / gửi thông báo
├── check_mattermost.py
├── directory.py           danh bạ (project/sản phẩm/nhóm/người/repo), khớp tên, tự đồng bộ
├── sync_directory.py      lấy dữ liệu từ Jira + Gitea + Mattermost
├── jira_client.py
├── gitea_client.py
├── config.py
├── web.py                 máy chủ web
├── static/index.html      giao diện
├── main.py                CLI / --report
├── check_llm.py
├── check_connections.py   chẩn đoán kết nối
├── check_jira_fields.py   trường ngày bắt đầu / kết thúc
├── start-web.bat, bao-cao.bat
├── Jenkinsfile.report.example
├── directory.example.json
├── docs/THIET_KE_HE_THONG.md
├── .env.example, requirements.txt, .gitignore, README.md

ci-checker/
├── ci_check.py            chương trình chính
├── jira_client.py
├── gitea_client.py        chỉ gắn trạng thái commit
├── llm.py                 AI review
├── config.py
├── Jenkinsfile.example
├── directory.example.json
├── .env.example, requirements.txt, .gitignore, README.md
```
