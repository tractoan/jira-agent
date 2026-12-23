# ci-checker — kiểm tra commit và review code trên Jenkins

Chạy tự động trên **server Jenkins** mỗi khi có push lên Gitea. Không cần máy local của bạn bật.

```
Dev push ─▶ Gitea ─webhook─▶ Jenkins ─▶ ci_check.py ─┬─▶ Jira: bình luận, chuyển In Progress
                                                      ├─▶ Gitea: dấu ✓/⚠/✗ "jira-check" trên commit/PR
                                                      └─▶ LiteLLM: AI review (tuỳ chọn)
```

## Làm gì

| Việc | Chi tiết | Bật/tắt |
|---|---|---|
| Kiểm tra mã issue | Commit phải ghi mã issue (`ABC-123`); thiếu thì lấy từ tên branch và cảnh báo | luôn chạy |
| Đối chiếu Jira | Issue không tồn tại / đã Done / người commit khác người được giao | luôn chạy |
| Bình luận vào issue | Danh sách commit (link Gitea) + link build | `CI_JIRA_COMMENT` |
| Tự chuyển trạng thái | Issue To Do có commit ⇒ In Progress | `CI_AUTO_TRANSITION` |
| Trạng thái trên Gitea | Dấu ✓/⚠/✗ trên commit và trang PR | `CI_GITEA_STATUS` |
| AI review | LLM so diff với mô tả issue: mức đáp ứng, rủi ro, phần thiếu | `CI_AI_REVIEW` (mặc định tắt) |

Ci-checker hoạt động theo luật cố định. LLM chỉ viết phần nhận xét review, không tự quyết định ghi gì vào Jira.

Kết quả build:
- **SUCCESS**: sạch.
- **UNSTABLE**: có cảnh báo.
- **FAILURE**: có vi phạm khi bật `CI_STRICT=true`.

Báo cáo được lưu thành artifact `ci-jira-report.md`.

## Triển khai

1. Tạo repo `devops/ci-checker` trên Gitea và push thư mục này lên.
2. Trên server Jenkins (Windows):
   - Cài Python **3.9 đến 3.13** (khuyên dùng 3.12/3.13) cho **mọi user** (*Install for all users*), rồi chạy `py -m pip install requests`. Nếu server không có Internet, xem mục Cài không có Internet bên dưới.
   - Jenkins thường chạy dưới tài khoản dịch vụ (Local System), nên PATH có thể khác PATH của bạn. Chắc ăn nhất là đặt `PYTHON` trong Jenkinsfile bằng đường dẫn đầy đủ, ví dụ `C:\\Program Files\\Python312\\python.exe`.
   - Phải có Git for Windows. Jenkins dùng git để checkout nên thường đã có sẵn.
3. Tạo Credentials trong Jenkins:
   - `jira-bot`: username/password tài khoản bot Jira, có quyền xem, bình luận và chuyển trạng thái issue.
   - `gitea-token`: token có **quyền ghi repository**, để gắn trạng thái commit.
   - `gitea-cred`: tài khoản để Jenkins clone repo ci-checker (có thể dùng lại credential checkout sẵn có).
   - `litellm-key`: chỉ cần khi bật AI review.
4. Trong Gitea, mỗi repo dự án cần webhook trỏ tới Jenkins. Nếu dùng plugin Gitea của Jenkins và đã có webhook thì giữ nguyên.
5. Chép stage "Jira check" trong `Jenkinsfile.example` vào Jenkinsfile của từng repo dự án.
6. (Tuỳ chọn, nên làm) Chép `directory.json` từ pm-agent sang repo ci-checker. Script sẽ nhận ra người commit qua email và tài khoản Gitea, nên không còn cảnh báo nhầm "người commit khác người được giao". Dùng `user_map.json` vẫn được.

Jenkinsfile mẫu viết cho node **Windows** (bước `bat`). Nếu có node Linux, đổi thành `sh` như ghi chú trong file.

Server Jenkins cần gọi được tới Jira, Gitea và (nếu bật AI review) LiteLLM.

## Cài thư viện khi máy không có Internet

Gói ngoài duy nhất là `requests` (kéo theo `urllib3`, `idna`, `certifi`, `charset_normalizer`).

1. Trên **máy có Internet**, chạy `tai-thu-vien-py39.bat`. Script tải bản **thuần Python (`py3-none-any`)** tương thích **Python 3.9** vào thư mục `wheels\`. Python trên máy tải là bản nào cũng được. Bản none-any cài được trên mọi máy (Windows 32/64-bit, Linux), nên một thư mục `wheels\` dùng chung cho cả máy local lẫn server Jenkins.
2. Chép **cả thư mục** (kèm `wheels\`) sang máy cần cài.
3. Trên máy đó, chạy `cai-offline.bat`. Script cài từ `wheels\` và in ra phiên bản Python, `requests` khi thành công.

Ghi chú:
- Máy tải sau proxy công ty: chạy `set HTTPS_PROXY=http://proxy:cổng` trước khi chạy script.
- Máy cài dùng Python khác 3.9: sửa `--python-version 3.9` cho khớp.

## Chạy thử không ghi gì

```bat
copy C:\ci-checker\.env.example C:\ci-checker\.env
notepad C:\ci-checker\.env
cd C:\duong-dan\repo-du-an
set PYTHONUTF8=1
py C:\ci-checker\ci_check.py --from <sha-cu> --to HEAD --repo team/backend --branch feature/ABC-1 --dry-run
```

Sau lệnh `notepad`, điền thông tin vào `.env` rồi lưu.

## Quy ước cho team

- Ghi mã issue vào commit: `ABC-123: thêm API đăng nhập`. Tên branch nên là `feature/ABC-123-...`.
- Bỏ qua kiểm tra một commit: thêm `[skip-jira]` vào đầu message. Commit Merge/Revert tự bỏ qua.
- Nên chạy 1–2 tuần với `CI_STRICT=false` rồi mới bật strict.
- Khi bật AI review, mỗi build gọi LLM một lần cho mỗi issue. Lưu ý giới hạn của key LiteLLM.

## File

| File | Vai trò |
|---|---|
| `ci_check.py` | Chương trình chính |
| `config.py` | Đọc cấu hình từ environment / `.env` |
| `jira_client.py` | Jira REST v2 |
| `gitea_client.py` | Gắn trạng thái commit trên Gitea |
| `directory.example.json` | Mẫu danh bạ (chép `directory.json` từ pm-agent) |
| `llm.py` | Gọi LiteLLM cho AI review |
| `Jenkinsfile.example` | Stage mẫu cho repo dự án |
