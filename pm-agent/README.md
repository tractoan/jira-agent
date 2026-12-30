# pm-agent — trợ lý quản lý công việc (Jira + Gitea)

Chạy trên **máy local của bạn** (hoặc một máy nội bộ luôn bật). Phần kiểm tra commit trên Jenkins nằm ở gói riêng **ci-checker**.

Trợ lý chạy qua prompt (tiếng Việt), dùng LLM nội bộ (qwen3.6-27b trên Ollama, gọi qua LiteLLM) với function calling để:
- **Giao việc trên Jira 7.10.2**: tạo issue, giao người, đổi hạn/ưu tiên, chuyển trạng thái, bình luận.
- **Giám sát trên Gitea**: đối chiếu issue với commit / branch / PR có chứa mã issue và tự gắn cờ cảnh báo.

```
Bạn ──prompt──▶ Agent (vòng lặp tool-calling) ──▶ LiteLLM ──▶ Ollama (qwen3.6-27b)
                     │
                     ├── Jira REST v2   (đọc + ghi, thao tác ghi phải xác nhận y/N)
                     └── Gitea API v1   (chỉ đọc)
```

## Cài đặt trên Windows

1. Cài Python **3.9 đến 3.13**, bản 64-bit (khuyên dùng 3.12 hoặc 3.13) từ python.org, nhớ tick **Add python.exe to PATH**. Cả 5 phiên bản đều đã được chạy thử đầy đủ. Python ngoài khoảng này vẫn khởi động nhưng in cảnh báo.
2. Mở Command Prompt tại thư mục `pm-agent`:
   ```bat
   py -m pip install -r requirements.txt
   copy .env.example .env
   copy user_map.example.json user_map.json
   notepad .env
   ```
   Lệnh copy `user_map.json` là tuỳ chọn, chỉ cần khi username Jira khác Gitea. Trong Notepad, điền URL, tài khoản, token, API key rồi lưu với mã hoá **UTF-8**.
3. Kiểm tra LiteLLM: `py check_llm.py`
4. Chạy: nhấp đúp **`start-web.bat`**, rồi mở http://localhost:8000. Giao diện dòng lệnh vẫn dùng được bằng `py main.py`.

Lần đầu chạy, Windows Firewall có thể hỏi quyền mạng. Nếu chỉ dùng trên máy mình, chọn **Cancel** hoặc đặt `WEB_HOST=127.0.0.1` trong `.env`.

**Tự chạy khi đăng nhập Windows:** nhấn Win+R, gõ `shell:startup`, rồi đặt một shortcut tới `start-web.bat` vào thư mục vừa mở.

## Danh bạ: gọi đúng người, đúng project mà không cần gõ chính xác

Agent đọc `directory.json` để hiểu tên trong prompt: không dấu, sai chính tả nhẹ, có xưng hô, có biệt danh hay tên nhóm đều được.

| Bạn gõ | Agent hiểu |
|---|---|
| "chị Lan", "lan", "Bui Thi Lan" | `lanbt` (Bùi Thị Lan) |
| "Nam" khi có 2 người tên Nam | **Hỏi lại**: Nguyễn Văn Nam (Backend) hay Trần Quốc Nam (Frontend)? |
| "Nam FE", "Nam backend", "Nam béo" | Đúng người, nhờ biệt danh hoặc tên nhóm |
| "dự án bán hàng", "web shop" | Project `ABC` |
| "nhóm web đang làm gì?", "giao cho BE" | Nhóm Frontend / Backend |
| "PR của repo api bán hàng", "commit mới ở infra" | `team/abc-backend`, `team/infra-scripts` |

Khi chưa chắc chắn, agent luôn **hỏi lại**, không tự đoán. Khung Đồng ý/Huỷ hiện họ tên đầy đủ của người nhận việc, để bạn kiểm tra lần cuối.

**Danh bạ tự đồng bộ, gần như không cần chạy tay**

| Khi nào | Việc tự động |
|---|---|
| `web.py` khởi động | Đồng bộ nếu danh bạ cũ hơn `DIRECTORY_SYNC_HOURS` (mặc định 12 giờ) |
| Trong lúc web chạy | Kiểm tra mỗi 10 phút; đồng bộ khi quá 12 giờ |
| Gặp tên lạ, ví dụ người mới vào | Đồng bộ ngay rồi tra lại (tối đa 10 phút/lần, không gọi Jira liên tục) |
| `main.py`, báo cáo sáng | Đồng bộ trước khi chạy nếu danh bạ đã cũ |
| Bấm nút **Đồng bộ danh bạ** (tab Giám sát) | Đồng bộ ngay; dòng trạng thái cho biết lần đồng bộ gần nhất |

Nếu Jira lỗi khi đồng bộ, agent dùng tiếp danh bạ lần trước và báo lỗi trên tab Giám sát.

Cấu hình trong `.env`:
- `DIRECTORY_SYNC_HOURS=12`: đặt `0` để tắt đồng bộ tự động.
- `DIRECTORY_SYNC_PROJECTS=`: để trống nghĩa là mọi project.
- `DIRECTORY_SYNC_GROUPS=jira-backend=Backend,jira-frontend=Frontend`: lấy nhóm từ group Jira.

**Repo Gitea trong danh bạ**

Mỗi lần đồng bộ, agent lấy mọi repo mà token Gitea truy cập được:
- Repo có tên hoặc mô tả chứa mã project (vd `abc-backend` → `ABC`) được tự gắn với project đó.
- Repo đã archive tự bỏ khỏi danh sách giám sát.

Trong `directory.json`, bạn có thể bổ sung cho từng repo:

```json
"repos": [
  {"full_name": "team/abc-backend", "aliases": ["api bán hàng"], "projects": ["ABC"], "team": "Backend"},
  {"full_name": "team/old-portal", "monitor": false}
]
```

- `aliases`: tên thường gọi để gõ trong prompt.
- `projects`: gắn repo với project khi tên repo không chứa mã project.
- `team`: nhóm phụ trách repo.
- `monitor: false`: bỏ repo khỏi việc giám sát.

Lợi ích khi gắn repo với project:
- **Giám sát nhanh hơn:** issue `ABC-12` chỉ được tìm trong các repo của ABC, không quét mọi repo.
- **Hỏi theo project/nhóm:** "repo nào của dự án nhân sự?" (công cụ `gitea_list_repos`).

Thứ tự chọn repo để giám sát:
1. `GITEA_REPOS` trong `.env`, nếu có ghi.
2. Các repo có `monitor` bật trong danh bạ.
3. Hỏi trực tiếp Gitea.

Nên để trống `GITEA_REPOS` để dùng danh bạ.

**Sản phẩm: Project → Sản phẩm → Repo**

Mỗi project có thể gồm nhiều sản phẩm:
- Agent lấy sản phẩm từ **Component** của project trên Jira, tự động khi đồng bộ.
- Repo tự gắn với sản phẩm khi **tên repo chứa tên sản phẩm**, ví dụ `Payment` gắn với `abc-payment-service`. Các từ quá chung như app, web, api, service không được dùng để tự gắn.

| Bạn gõ | Agent làm |
|---|---|
| "Tạo việc sửa lỗi VNPay cho sản phẩm thanh toán" | Project `ABC`, gắn component `Payment` |
| "Sản phẩm giỏ hàng có gì đáng lo?" | Giám sát `component = "Cart"`, chỉ quét repo `abc-cart` |
| "Commit mới ở repo thanh toán" | Sản phẩm có 1 repo → dùng luôn; có nhiều repo → hỏi lại chọn repo nào |
| "Dự án bán hàng gồm những sản phẩm nào?" | Liệt kê sản phẩm, repo, nhóm, người phụ trách |

Khi giám sát, issue có component chỉ được tìm commit trong repo của sản phẩm đó; issue không có component thì tìm trong mọi repo của project. Mỗi repo chỉ quét một lần.

Bổ sung trong `directory.json` (khoá là `project` + `component`):

```json
"products": [
  {"project": "ABC", "component": "Payment", "aliases": ["thanh toán"], "team": "Backend"},
  {"project": "MOB", "component": "Customer App", "repos": ["team/customer-app-android", "team/customer-app-ios"]},
  {"project": "HR", "name": "Chấm công", "aliases": ["timesheet"], "repo_patterns": ["timesheet"]}
]
```

- `aliases`: tên thường gọi.
- `repos`: gắn repo cụ thể.
- `repo_patterns`: gắn mọi repo có tên chứa chuỗi này.
- `team`: nhóm phụ trách sản phẩm.

Sản phẩm **không có component** trên Jira (như "Chấm công" ở trên) vẫn dùng được: issue tạo mới được gắn nhãn `sp-cham-cong` để theo dõi.

**Hai file, không ghi đè lẫn nhau**

| File | Ai ghi | Nội dung |
|---|---|---|
| `directory.cache.json` | Tự động (đừng sửa tay) | Project, component, họ tên, email, nhóm (từ Jira); danh sách repo (từ Gitea) |
| `directory.json` | Bạn | Chỉ phần **bổ sung**: biệt danh, tài khoản Gitea, nhóm, sản phẩm, gắn repo (mẫu: `directory.example.json`) |

Agent ghép hai file khi đọc; trường bạn ghi trong `directory.json` được ưu tiên. Sửa `directory.json` không cần khởi động lại, cuộc trò chuyện mới sẽ dùng bản mới. `user_map.json` cũ vẫn được đọc và tự chuyển thành trường `gitea`.

Muốn đồng bộ bằng tay: `py sync_directory.py`.

Nên commit `directory.json` vào repo pm-agent (file không chứa mật khẩu) để job báo cáo trên Jenkins dùng chung biệt danh. `directory.cache.json` không cần commit vì nó tự sinh ra.

## Khai báo nhóm, project, biệt danh qua prompt

Khi Jira không có thông tin bạn quản lý ai hay quản lý project nào, cứ nói với agent. Agent ghi vào `directory.json` trên máy bạn, sau khi bạn bấm Đồng ý. Vai trò và phạm vi đổi **ngay lập tức**.

| Bạn gõ | Agent làm |
|---|---|
| "Nhóm tôi gồm chị Lan, anh Tuấn, phụ trách dự án bán hàng" | Tạo nhóm, bạn là trưởng nhóm → vai trò **Trưởng nhóm** |
| "Đổi tên nhóm tôi thành Backend, gọi tắt là BE" | Đổi tên, thêm biệt danh |
| "Thêm Hoa vào nhóm BE", "Bỏ Tuấn khỏi nhóm" | Thêm hoặc bỏ thành viên |
| "Kênh của nhóm là backend" | Gắn kênh Mattermost cho nhóm |
| "Tôi quản lý dự án bán hàng và nhân sự" | Bạn là Team Lead của ABC, HR → vai trò **Team Lead** |
| "Tôi không quản lý HR nữa" | Bỏ HR khỏi phạm vi |
| "Gọi Nguyễn Văn Nam là Nam béo" | Thêm biệt danh |
| "Sản phẩm Payment do nhóm BE phụ trách, gọi là thanh toán, ký hiệu PAY" | Cập nhật sản phẩm |
| "Dự án bán hàng có thêm sản phẩm Ví điện tử, ký hiệu WAL, gọi là ví" | **Thêm sản phẩm** chưa có trên Jira |
| "Đổi tên sản phẩm WAL thành Ví MoMo", "Bỏ tên gọi 'ví' của WAL", "Xoá sản phẩm WAL" | Sửa / xoá sản phẩm local |
| "Tôi là trưởng nhóm" / "đặt vai trò của tôi là tự động" | Ghi đè vai trò, hoặc trả về tự xác định |

- **Ký hiệu sản phẩm** (vd `PAY`, `WAL`): gõ ký hiệu là agent hiểu ngay ("việc của WAL"). Repo có tên chứa ký hiệu được tự gắn (`abc-wal-api`). Sản phẩm thêm local dùng nhãn Jira `sp-<ký hiệu>`, và nhãn này giữ nguyên khi đổi tên. Sản phẩm lấy từ Component Jira chỉ sửa được tên gọi, ký hiệu, repo…, không xoá ở local được.
- **Một lần xác nhận**: nhiều thay đổi trong cùng một yêu cầu (vd thêm người vào nhóm và đặt biệt danh) được gộp vào **một** khung Đồng ý/Huỷ. Thao tác không thay đổi gì (người đã ở trong nhóm, vai trò giữ nguyên, biệt danh đã có) được bỏ qua, không hỏi xác nhận.
- Khai báo local **ghi đè** dữ liệu Jira: Team Lead khai báo ở đây được dùng thay cho Project Lead trên Jira.
- Tên người không rõ (vd "Hoa" có hai người) thì agent hỏi lại trước khi lưu.
- Sửa nhóm chưa tồn tại thì agent báo và liệt kê các nhóm hiện có, không tự tạo nhóm rỗng.
- Nếu `directory.json` đang lỗi cú pháp (do sửa tay), agent từ chối ghi để không làm mất dữ liệu.
- Nên commit `directory.json` lên repo pm-agent để job báo cáo trên Jenkins và đồng nghiệp dùng chung.

## Ghi chú và nhắc nhở

| Bạn gõ | Agent làm |
|---|---|
| "Nhắc tôi mai 9h30 gọi khách VNPay về lỗi callback, liên quan chị Lan" | Ghi chú hạn ngày mai 09:30, gắn Lan và sản phẩm thanh toán |
| "Note: thứ 2 review PR của Tuấn, ABC-7" | Ghi chú hạn thứ Hai tuần tới, gắn ABC-7 |
| "Ghi lại ý tưởng: thêm dashboard tốc độ" | Ghi chú không có hạn |
| "Tôi có nhắc nhở gì?", "Ghi chú về sản phẩm thanh toán" | Liệt kê, lọc theo người / issue / project / sản phẩm / từ khoá |
| "Xong #2", "Dời #1 sang thứ 6", "Xoá #3" | Cập nhật ghi chú |

**Agent nhắc bạn ở đâu**
- Dải **Nhắc nhở hôm nay** ở đầu khung chat: việc đến hạn và quá hạn, có nút Xong.
- Khi hỏi "hôm nay tôi cần làm gì?": nhắc nhở được nêu trước, rồi mới tới việc trên Jira.
- Báo cáo sáng (`--report`, `bao-cao.bat`).
- **Mattermost đúng giờ**: nếu bật Mattermost và ghi chú có giờ, agent nhắn riêng cho bạn khi tới giờ, miễn là web đang chạy.

Agent tự đổi "mai", "thứ 2 tuần sau", "cuối tháng" thành ngày cụ thể; ngày hôm nay được tính lại cho mỗi cuộc trò chuyện. Ghi chú lưu trong `notes.json` trên máy bạn. File này là ghi chú cá nhân nên nằm trong `.gitignore`, không đẩy lên Gitea. Thêm và sửa ghi chú không cần bấm xác nhận.

## Nhiệm vụ quan trọng

Tab **Nhiệm vụ quan trọng** là danh sách việc bạn muốn theo dõi sát, lưu trong `important.json` trên máy bạn. Đây là danh sách cá nhân: thêm hay bỏ không làm thay đổi Jira và không cần bấm xác nhận.

| Bạn gõ | Agent làm |
|---|---|
| "Đánh dấu ABC-12 là nhiệm vụ quan trọng, khách VIP" | Thêm ABC-12, kèm ghi chú |
| "Thêm vào nhiệm vụ quan trọng mọi việc Highest của project VS1" | Thêm một lần các việc khớp |
| "Thêm việc quan trọng: chuẩn bị demo cho khách thứ 6" | Thêm việc ngoài Jira (có nút Xong) |
| "Bỏ ABC-12 khỏi nhiệm vụ quan trọng", "Bỏ #3", "Bỏ các việc đã xong" | Bỏ khỏi danh sách |
| "Cập nhật các nhiệm vụ thuộc project VS1 10 phút 1 lần" | Tạo quy tắc `w1`: cứ 10 phút lấy việc chưa Done của VS1 |
| "Việc ưu tiên cao của VS Payment, 30 phút 1 lần" | Quy tắc theo value stream (các project của VS) + điều kiện JQL |
| "Đổi w1 sang 1 giờ", "Tắt w1", "Xoá w1" | Sửa / tắt / xoá quy tắc |
| "Nhiệm vụ quan trọng của tôi có gì đáng lo?" | Liệt kê, nêu việc có cảnh báo trước |
| "Việc quan trọng: gọi lại khách VNPay, nhắc 9h sáng mỗi ngày làm việc" | Thêm việc ngoài Jira kèm lịch nhắc |
| "Nhắc #3 hai tiếng một lần", "Nhắc ABC-7 lúc 16h thứ 6", "Thôi nhắc #3" | Đặt / đổi / bỏ lịch nhắc cho việc đã có |

**Nhắc nhở.** Việc cần nhắc mà không có trên Jira (hoặc issue trong danh sách) có thể gắn lịch nhắc: một lần, hằng ngày, ngày làm việc (T2–T6), hằng tuần, hoặc mỗi N phút/giờ. Tới giờ:
- nhắn riêng Mattermost cho bạn (nếu bật);
- hiện ở thanh **⏰ Đến giờ nhắc** đầu khung chat, có nút **Xong** (thôi nhắc) và **Để sau** (ẩn đến lần nhắc tới);
- thông báo của trình duyệt (trình duyệt hỏi quyền khi bạn tạo nhắc nhở trên form).

Nhắc lặp lại cho tới khi bấm Xong. Máy tắt đúng giờ thì khi bật lại chỉ nhắc bù một lần. Thêm / tắt / xoá nhắc nhở ở tab **Tự động hoá** hoặc qua chat.

**Mỗi lần quy tắc chạy:**
- việc mới khớp được thêm vào;
- việc đã có được cập nhật trạng thái, người làm, hạn;
- việc không còn khớp (vd đã Done) được bỏ, trừ khi bạn đã thêm tay.

Việc bạn bấm **Bỏ** sẽ không bị các quy tắc **đang có** thêm lại. Muốn đưa về: bấm **Thêm lại việc đã bỏ** ở dòng quy tắc trên tab Tự động hoá (hoặc chat *"thêm lại các việc đã bỏ của w1"*), hoặc thêm tay. **Xoá quy tắc thì hết chặn**: tạo lại quy tắc giống hệt sẽ thêm lại đủ các việc. Quy tắc mới luôn có mã mới (w2, w3…), không dùng lại mã đã xoá.

**Trên tab:**
- **Sắp xếp**: theo thứ tự thêm, theo **thời hạn** (gần nhất trước, việc không có hạn xuống cuối), hoặc theo **người làm** (A → Z, có dòng tiêu đề cho từng người; việc chưa giao và việc ngoài Jira ở cuối).
- **Hiển thị** (tích một hoặc nhiều): *Quá hạn*, *Sắp đến hạn* (trong 1 tuần, đổi bằng `IMPORTANT_SOON_DAYS`), *Chưa đến hạn* (xa hơn 1 tuần), *Không có hạn*; cùng ô "Ẩn việc đã xong". Bấm ô số liệu *Quá hạn* / *Sắp đến hạn* / *Chưa đến hạn* để chỉ xem nhóm đó, bấm lại để xem tất cả. Lựa chọn được nhớ cho lần sau.
- Cột **Hạn** ghi thêm "quá 3 ngày" / "hôm nay" / "còn 4 ngày".
- Cột **Nguồn**: **Jira** (kèm *thêm thủ công* nếu bạn tự thêm, *tự cập nhật w1* nếu do quy tắc đưa vào) hoặc **Thêm thủ công** (việc ngoài Jira).
- Cột **Comment mới nhất**: người viết, thời điểm và nội dung comment mới nhất trên Jira (rê chuột để xem đủ), cập nhật mỗi lần làm mới từ Jira.
- Cờ cảnh báo, gồm cả "Vừa đổi: In Progress → Review"; tab tự tải lại 30 giây một lần.
- **⬇ Tải PDF** theo đúng sắp xếp và bộ lọc đang chọn (sắp xếp theo người làm thì mỗi người một bảng).

Trong chat cũng lọc / sắp xếp được: *"Nhiệm vụ quan trọng nào quá hạn?"*, *"Việc quan trọng sắp đến hạn trong tuần, xếp theo người làm"*, *"Xuất pdf nhiệm vụ quan trọng quá hạn và sắp đến hạn"*.

Các quy tắc tự cập nhật nằm ở tab **Tự động hoá** (thêm bằng form hoặc chat; Chạy ngay / Tắt / Xoá).

**Form thêm quy tắc — nhập gần đúng là được:**
- *Project hoặc value stream*: mã, tên có dấu / không dấu, hoặc tên value stream, vd `vs1`, `du an thanh toan`, `payment`, `vs core` (có gợi ý khi gõ). Không chắc là project nào thì trợ lý hiện các lựa chọn để bấm chọn.
- *Điều kiện*: gõ tự nhiên, cách nhau bằng dấu phẩy, có dấu hay không đều được, hoặc viết JQL:

  | Gõ | Hiểu là |
  |---|---|
  | `ưu tiên cao` / `cao nhất` / `thấp` | Highest + High / Highest / Low + Lowest |
  | `quá hạn`, `sắp đến hạn` (7 ngày), `trong 3 ngày`, `hôm nay`, `không có hạn` | theo hạn (duedate) |
  | `chưa giao`, `của Lan`, `giao cho chị Lan`, `của tôi` | người làm (tên gần đúng / biệt danh theo danh bạ) |
  | `đang làm`, `chưa làm` | nhóm trạng thái |
  | `bug`, `story`, `task`, `việc con` | loại issue |
  | `sprint hiện tại`, `backlog` | sprint |
  | `nhãn thanh-toan`, `có chữ VNPay`, `cập nhật trong 2 ngày` | nhãn / từ khoá / ngày cập nhật |

- **Cụm khác được tự khớp với dữ liệu thật của project trên Jira**: loại issue, trạng thái, component, phiên bản, độ ưu tiên và giá trị của các trường tuỳ chỉnh dạng chọn. Ví dụ project `C3`, điều kiện `BGĐ Viện giao` (hoặc `các nhiệm vụ do BGĐ Viện giao`, `phieu giao viec tu bgd vien`) → `issuetype = "Phiếu giao việc từ BGĐ Viện"`; `chờ BGĐ duyệt` → trạng thái; `trung tâm CNTT` → trường *Đơn vị chủ trì*. Khớp nhiều giá trị ngang nhau (vd `phiếu giao việc` có cả "… từ BGĐ Viện" và "… từ Phòng KH") thì trợ lý hiện các lựa chọn để bấm; muốn chỉ định chính xác, ghi `loại: Phiếu giao việc từ BGĐ Viện`, `trạng thái: Chờ BGĐ duyệt`, `Đơn vị chủ trì: Trung tâm CNTT`.
- Bấm **Kiểm tra** để xem trợ lý hiểu thế nào, câu JQL, số việc khớp và vài mã issue trước khi **Thêm**. Cụm không hiểu được báo rõ, không lưu quy tắc sai.
- Trong chat cũng vậy: *"Tự động cập nhật các nhiệm vụ BGĐ Viện giao trong project C3 vào nhiệm vụ quan trọng, 30 phút 1 lần"*, *"Xuất pdf các nhiệm vụ BGĐ Viện giao của C3"*.
- Đầu tab có dòng **trạng thái vòng chạy nền** ("● Đang chạy nền · kiểm tra gần nhất lúc …", hoặc cảnh báo đỏ nếu không chạy / lỗi gần nhất); tab tự tải lại 30 giây một lần, cột "Gần nhất" ghi *OK* / *lỗi* / *chưa chạy*.
 Quy tắc chạy khi web đang mở. Khi web tắt, `chay-lich.bat` (Task Scheduler) cũng chạy các quy tắc tới hạn, theo nhịp của Task Scheduler. Việc thêm tay được làm mới mỗi `IMPORTANT_REFRESH_MINUTES` phút (mặc định 15).

## Phạm vi giám sát

Tab **Giám sát**, báo cáo sáng và câu hỏi "có việc gì đáng lo?" giám sát **tất cả** những gì bạn quản lý, là hợp của:
- **mọi việc trong các project bạn quản lý**, kể cả việc chưa giao cho ai (cờ "CHƯA GIAO người làm");
- **mọi việc của thành viên các nhóm bạn làm trưởng nhóm**, ở bất kỳ project nào.

Bạn vừa là Team Lead vừa là trưởng nhóm thì agent lấy cả hai. Khai báo phạm vi qua prompt: "nhóm tôi gồm…", "tôi quản lý dự án…".

Tab Giám sát hiển thị:
- dòng **Phạm vi giám sát**;
- **thẻ từng thành viên**: số việc, số cảnh báo, số quá hạn, commit gần nhất. Thành viên đang không có việc nào cũng hiện, kèm nhãn "đang trống việc". Bấm vào thẻ để lọc việc của người đó;
- bộ lọc theo project, theo người, và "chỉ việc có cảnh báo".

**Thao tác trực tiếp trên từng issue:** nút **Thao tác ▾** ở cuối mỗi dòng mở một khung gồm:
- **Chuyển trạng thái:** các nút lấy đúng theo workflow của issue trên Jira (vd In Progress → Review / Done / Backlog). Bước chuyển sang Done có viền xanh.
- **Sửa ngày bắt đầu / kết thúc**, ghi vào đúng trường như khi tạo issue.
- **Giao lại**: gõ tên, biệt danh hoặc username, quy đổi theo danh bạ như khi chat.
- **Bình luận.**
- **Nhắn Mattermost cho người làm** (ô đánh dấu, chỉ hiện khi bật Mattermost).

Mỗi thao tác hiện **khung xem trước** (issue, người làm, nội dung, cảnh báo ⚠ theo vai trò), bấm Đồng ý mới ghi lên Jira. Thao tác dùng chung luật với phần chat: dev không đổi được việc của người khác, trưởng nhóm sửa việc ngoài nhóm thì có cảnh báo… Ghi xong, dòng được cập nhật ngay; việc chuyển sang Done bị làm mờ.

Tab lấy tối đa `MONITOR_MAX_ISSUES` việc (mặc định 500, Jira trả nhiều trang). Khi hỏi qua chat, agent xem 30 việc cảnh báo nhiều nhất và báo nếu còn nhiều hơn.

## Vai trò: agent biết bạn là ai

Agent điều chỉnh phạm vi, cách báo cáo và quyền thao tác theo vai trò của người đang dùng. Thuật ngữ theo công ty:

- **Team Lead** = người **quản lý dự án** (project). Trong `.env`: `ME_ROLE=teamlead` (cũng nhận `pm`, `tl`).
- **Leader** = **trưởng nhóm**, quản lý **nhóm thành viên**. Trong `.env`: `ME_ROLE=leader` (cũng nhận `lead`).

Hai vai trò tách biệt; một người có thể vừa là Team Lead vừa là Leader (nhãn "Team Lead · Leader (Nhóm Payment)"). Trong chat: *"tôi là team lead dự án bán hàng"*, *"tôi là leader nhóm Backend"*, *"Team Lead của VS Payment là Nam"*.

| | Team Lead | Leader (trưởng nhóm) | Dev |
|---|---|---|---|
| "Có việc gì đáng lo?" (phạm vi mặc định) | Mọi việc trong project mình quản lý | Mọi việc của thành viên nhóm (mọi project) | Việc của mình |
| Báo cáo tập trung vào | Tiến độ dự án, trễ hạn, phân bổ nguồn lực | Ai đang kẹt, PR chờ review, ai ít việc | Việc hôm nay, hạn sắp tới, PR của mình |
| Giao việc cho người trong phạm vi | Được | Được | Chỉ cho chính mình |
| Giao việc ngoài phạm vi | Được, có ⚠ cảnh báo | Được, có ⚠ cảnh báo | Bị chặn |
| Sửa / chuyển trạng thái issue của người khác | Được | Trong nhóm: được; ngoài nhóm: ⚠ | Bị chặn |
| Bình luận vào issue của người khác | Được | Được | Được, có ⚠ cảnh báo |

Cảnh báo ⚠ hiện bằng chữ đỏ trên khung Đồng ý/Huỷ. Câu như "giao cho tôi", "việc của mình", "nhóm tôi" được hiểu theo đúng người đang dùng. Gợi ý nhanh trên web cũng đổi theo vai trò.

**Cách agent xác định vai trò** (ưu tiên từ trên xuống):
1. `ME_ROLE` trong `.env`, để ép vai trò cho máy này.
2. Trường `"role"` của bạn trong `directory.json`, vd `{"username": "tuanlm", "role": "lead"}`.
3. Là **Project Lead** trên Jira (tự lấy khi đồng bộ) hoặc là `"manager"` của project trong `directory.json` → Team Lead.
4. Là `"lead"` của một nhóm trong `directory.json` → Trưởng nhóm.
5. Còn lại → Dev.

Người dùng được xác định bằng `ME` trong `.env`. Nếu để trống, agent lấy `JIRA_USER`.

**Nên dùng tài khoản Jira của chính mình** cho `JIRA_USER`, thay vì tài khoản bot dùng chung. Khi đó:
- Jira tự chặn thao tác vượt quyền.
- Lịch sử issue ghi đúng người thực hiện.
- Các luật vai trò ở trên trở thành lớp bảo vệ thứ hai.

Muốn đổi luật (ví dụ cho dev giao việc cho người khác), sửa bảng `POLICY` trong `roles.py`.

## Mattermost: thông báo, nhắn tin, giục tiến độ (tuỳ chọn)

Mattermost **không bắt buộc**. Đặt `MM_ENABLED=false`, hoặc không điền các dòng `MM_*`, thì:
- agent không có công cụ nhắn tin và không nhắc gì tới Mattermost;
- giao việc, đổi trạng thái… chỉ ghi lên Jira, không gửi thông báo;
- đồng bộ danh bạ bỏ qua Mattermost.

Bật lại bằng `MM_ENABLED=true` kèm thông tin đăng nhập.


Mọi tin nhắn đều qua khung **Đồng ý/Huỷ**, hiện đúng người nhận, kênh và nội dung sẽ gửi.

| Bạn gõ | Agent làm |
|---|---|
| "Giao cho chị Lan đối soát VNPay, hạn thứ 6" | Tạo issue **và** nhắn riêng cho Lan (hiện trên khung xác nhận) |
| "... không cần báo" | Chỉ tạo issue, không nhắn |
| "Nhắn anh Tuấn chiều 3h họp review" | Nhắn riêng Tuấn |
| "Báo nhóm BE tối nay deploy" | Đăng kênh của nhóm kèm @mention, hoặc nhắn riêng từng người nếu nhóm chưa có kênh |
| "Báo sản phẩm thanh toán về ABC-5: tối nay deploy" | Đăng kênh của sản phẩm, kèm link ABC-5 |
| "Giục tiến độ sản phẩm giỏ hàng" | Lấy việc quá hạn / đứng yên / chưa có code của sản phẩm, nhắn riêng từng người danh sách việc của họ |
| "Giục nhóm BE trong group, thứ 6 demo khách" | Một tin vào kênh nhóm, mỗi người một mục kèm @mention, cộng lời nhắn của bạn |

**Tự thông báo khi task thay đổi** (`MM_NOTIFY_ON_CHANGE=true`): khi giao việc, chuyển người, đổi hạn/ưu tiên/tiêu đề, chuyển trạng thái hoặc bình luận, agent nhắn riêng cho người đang làm issue. Bạn tự thao tác trên việc của mình thì không nhắn. Tin chỉ gửi **sau khi** Jira ghi thành công.

**Giục tiến độ:** mặc định chỉ giục việc **có cảnh báo** (quá hạn, đứng yên, chưa có code); nói "mọi việc đang mở" để giục cả việc chưa có cảnh báo. Ai đang có commit đều đặn và chưa quá hạn sẽ không bị giục.

**Theo vai trò:**
- Team Lead và trưởng nhóm được giục; giục người ngoài phạm vi phụ trách thì có ⚠ cảnh báo.
- Dev không giục người khác được, nhưng vẫn nhắn tin bình thường.

Nhắn riêng quá `MM_MAX_RECIPIENTS` người (mặc định 30) trong một lần thì bị dừng; khi đó hãy đăng vào kênh.

**Cài đặt**
1. Chọn tài khoản để trợ lý đăng nhập:
   - **Tài khoản thường + mật khẩu** (khi Mattermost không cho dùng token): điền `MM_USER`, `MM_PASSWORD`. Nên tạo một user riêng như `tro-ly-jira` và **không bật MFA**. Dùng tài khoản của chính bạn cũng được; khi đó tin nhắn hiện là bạn gửi.
   - **Token** (bot account hoặc personal access token), nếu Mattermost cho phép: điền `MM_TOKEN`. Có token thì token được ưu tiên.
2. Điền thêm `MM_URL`, `MM_TEAM`.
3. Thêm tài khoản đó vào các kênh nhóm/sản phẩm cần đăng tin. Nhắn riêng thì không cần bước này.
4. Chạy `py check_mattermost.py`. Script kiểm tra đăng nhập, liệt kê kênh và cho biết ai chưa khớp tài khoản. Thêm `--send-test` để gửi thử một tin cho chính bạn.

Khi đăng nhập bằng mật khẩu, agent giữ token phiên trong bộ nhớ và **tự đăng nhập lại khi phiên hết hạn**. Mật khẩu chỉ nằm trong `.env`, không được commit.

**Danh bạ dùng chung:**
- Tài khoản Mattermost được **tự khớp** khi đồng bộ: theo email, nếu không được thì theo username.
- Kênh mà bot tham gia cũng được đồng bộ, nên gõ "kênh thanh toán" (không cần dấu) là tìm ra.

Bổ sung trong `directory.json`:

```json
"teams":    [{"name": "Backend", "channel": "backend"}],
"products": [{"project": "ABC", "component": "Payment", "channel": "thanh-toan", "team": "Backend"}],
"members":  [{"username": "namnv", "mattermost": "nam.nv"}]
```

- `channel` của nhóm hoặc sản phẩm: kênh dùng khi báo hoặc giục chung.
- `mattermost` của thành viên: chỉ cần khi email ở Mattermost khác email ở Jira.
- Người nhận khi báo cho một sản phẩm: thành viên của `team` phụ trách, hoặc `owner` (lấy từ Component Lead trên Jira).

## Scrum Master: lịch sprint, value stream, lịch nhắc tự động

Đặt `ME_ROLE=sm`. Tab **Scrum** trên web hiển thị lịch sprint, các VS và Team Lead, và form kết nối Confluence. Các lịch nhắc nằm ở tab **Tự động hoá** (thêm / xoá ngay trên tab hoặc qua chat).

Với Scrum Master, tab **Giám sát** mặc định bị ẩn. Muốn hiện: đặt `UI_SHOW_MONITOR=true` trong `.env`, hoặc gõ trong chat *"hiện tab giám sát"* (giao diện đổi ngay, không cần tải lại). *"Ẩn tab giám sát"* / *"để mặc định"* để đổi lại. Công cụ giám sát trong chat vẫn dùng được khi tab bị ẩn.

**1. Lịch sprint từ Confluence.** Trang Confluence có bảng PI / Iteration / ngày bắt đầu / ngày kết thúc
(PI2 + Iteration 3 = **Sprint 2.3**). Trợ lý tự đọc mỗi ngày lúc `CALENDAR_SYNC_TIME`, lưu vào `sprint_calendar.json`.
- Bảng HTML: đọc trực tiếp. Bảng là ảnh: gửi ảnh cho LLM đọc (cần model hỗ trợ ảnh qua LiteLLM), có kiểm tra ngày ngược / chồng lấn.
- Đọc lỗi (sai mật khẩu, mạng...) thì **giữ lịch cũ**.
- Không dùng Confluence được thì nhập qua chat: *"lịch sprint: 2.3 30/11 11/12, 2.4 14/12 25/12"*.

Cấu hình kết nối, chọn một trong ba cách:
- `.env`: `CONFLUENCE_PAGE`, `CONFLUENCE_USER`, `CONFLUENCE_PASSWORD`.
- Form trong tab Scrum (ghi thẳng vào `.env`).
- Gõ trong khung chat. Lệnh `/confluence ...` được xử lý **ngay trên máy, không gửi qua LLM**, và mật khẩu hiện thành `••••••••` trong lịch sử:
  ```
  /confluence url http://confluence.local/pages/viewpage.action?pageId=123456
  /confluence user sm.bot
  /confluence password ********
  /confluence            (xem trạng thái)
  ```

**2. Value stream (VS) và Team Lead.** Tên sprint trên Jira có thêm tên VS, vd `VS Payment Sprint 2.3`. Một sprint Jira thuộc VS khi tên
chứa chuỗi nhận diện của VS **và** mã sprint đúng nguyên số (`2.3` không khớp `2.31`, `12.3`).
- *"Team Lead của VS Payment là Nam và Lan, sprint Jira có chữ 'VS Payment'"*
- *"Bỏ Lan khỏi Team Lead VS Payment"*, *"VS Core thuộc project CORE, kênh dev/vs-core"*

Lưu trong `directory.json` mục `value_streams` (xem `directory.example.json`).

**3. Lịch nhắc.** Mốc tính theo lịch sprint; "N ngày trước" là **ngày làm việc** (`SCHEDULE_WORKDAYS`).
- *"Trước khi kết thúc sprint 2 ngày, 9h sáng, tổng hợp việc còn lại của từng VS gửi Team Lead của VS"*
- *"7h sáng ngày cuối mỗi sprint nhắc Team Lead đóng sprint"*
- *"Ngày đầu sprint 8h30 nhắn kênh dev/general: Bắt đầu {sprint}, kết thúc {end}"*
- *"Các lịch nhắc đang có"*, *"Tắt r2"*, *"Đổi r1 sang 10h"*, *"Xem trước tin của r1"*, *"Gửi ngay r1"*

Tin tổng hợp gửi riêng từng Team Lead (hoặc đăng kênh VS nếu chọn `via=channel`), nhóm theo người làm, kèm link Jira.
Mattermost tắt thì tin được đưa vào **Nhắc nhở hôm nay** trên web.

**Ai chạy lịch:**
- Web đang mở: tự chạy mỗi phút.
- Máy hay tắt: Task Scheduler chạy `chay-lich.bat` 15 phút một lần.
- Muốn chạy kể cả khi máy tắt: Jenkins với `Jenkinsfile.schedules.example`.

Mỗi lần nhắc chỉ gửi một lần (`schedule_state.json`). Máy tắt đúng giờ thì khi bật lại trong `SCHEDULE_GRACE_HOURS` giờ vẫn gửi bù.
CLI: `python main.py --run-schedules`, `python main.py --sync-calendar`.

Quyền: `manage_schedule` / `manage_vs` là cho phép với sm và pm, cảnh báo với lead, cấm với dev.

## Cài thư viện khi máy không có Internet

Gói ngoài: `requests` (kéo theo `urllib3`, `idna`, `certifi`, `charset_normalizer`) và `reportlab` để tạo file PDF (kéo theo `pillow`). `pillow` có bản riêng cho từng phiên bản Python, nên cần biết **phiên bản Python của máy cần cài** (`py --version` trên máy đó).

1. Trên **máy có Internet**, chạy `tai-thu-vien-py39.bat <phiên bản>` với phiên bản từ **3.9 đến 3.13**, vd `tai-thu-vien-py39.bat 3.12` (bỏ trống = 3.9; nhập sai thì script báo ngay). Script tải thư viện cho Windows 64-bit, đúng phiên bản Python đó, vào thư mục `wheels\`. Python trên máy tải là bản nào cũng được.
2. Chép **cả thư mục** (kèm `wheels\`) sang máy cần cài.
3. Trên máy đó, chạy `cai-offline.bat`. Script cài từ `wheels\`, in phiên bản Python, `requests`, `reportlab`, và kiểm tra font tiếng Việt để tạo PDF.

Ghi chú:
- Máy tải sau proxy công ty: chạy `set HTTPS_PROXY=http://proxy:cổng` trước khi chạy script.
- Báo lỗi khi cài: thư mục `wheels\` được tải cho phiên bản Python khác; tải lại với đúng phiên bản.
- Giữ `reportlab` bản 4.x (`requirements.txt` ghi `<5`): reportlab 5.x khai báo hỗ trợ Python 3.9 nhưng không chạy được trên 3.9.

## Program Increment (PI)

> **PI và Sprint là hai trường khác nhau, và không phải project nào cũng dùng.** Trợ lý không tự hỏi PI hay sprint
> khi tạo việc. Bạn nhắc tới mà project không dùng thì khung xác nhận ghi *"bỏ qua: project X không dùng …"* và issue
> vẫn được tạo bình thường.
>
> | Trường hợp | Program Increment | Sprint |
> |---|---|---|
> | Project dùng, bạn có nhắc | ghi giá trị đã quy đổi | đưa vào sprint đã chọn |
> | Project dùng và bắt buộc, bạn không nhắc | liệt kê để chọn | (Jira không bắt buộc sprint) không làm gì |
> | Project không dùng, bạn có nhắc | *bỏ qua*: trường không có trên màn hình và chưa issue nào dùng | *bỏ qua*: project không có board Scrum |
> | Project dùng nhưng chưa có giá trị phù hợp | liệt kê để chọn | có board nhưng chưa có sprint đang chạy / sắp tới: *bỏ qua*, nằm ở backlog |

Một số project bắt buộc trường **Program Increment** khi tạo issue. Trợ lý tự tìm trường theo tên "Program Increment" / "PI"
(tên khác thì đặt `JIRA_PI_FIELD` trong `.env`).

- Nhập kèm khi tạo việc, chính xác hoặc tương đối:
  *"Tạo task Hoàn tiền VNPay cho Lan, PI hiện tại"*, *"... PI tới"*, *"PI sau nữa"*, *"PI trước"*, *"PI 3"*, *"PI của sprint 2.3"*.
  "Hiện tại" lấy theo lịch sprint (tab Scrum): đang ở Sprint 2.4 thì PI hiện tại là PI2. Có nhiều lựa chọn cùng số PI ở các năm
  khác nhau thì ưu tiên năm nay, rồi năm sau.
- Không nói PI mà project bắt buộc: trợ lý **liệt kê các PI** (đánh dấu PI hiện tại / PI tới, gợi ý PI hiện tại) để bạn chọn,
  rồi mới hiện khung xác nhận.
- Jira vẫn từ chối vì thiếu PI (bắt buộc bằng luật workflow, không hiện trên màn hình tạo): trợ lý báo lỗi kèm danh sách PI
  (lấy từ các issue gần đây của project) để chọn và tạo lại.
- Jira từ chối giá trị PI đã gửi (project không nhận trường này): trợ lý tạo lại issue **không kèm PI** và báo rõ.
- Đổi PI của issue có sẵn: *"Chuyển PAY-12 sang PI tới"*. Xem danh sách: *"Project PAY có những PI nào?"*.

## Sprint (Jira Software)

Agent **tự dò trường Sprint** (custom field của Jira Software) và dùng API Agile (`/rest/agile/1.0`) để đọc board và sprint.

| Bạn gõ | Agent làm |
|---|---|
| "Sprint này thế nào?" | Báo cáo sprint đang chạy: % xong, đang làm / chưa làm, từng người còn việc gì, còn mấy ngày |
| "Việc trong sprint hiện tại có gì đáng lo?" | Giám sát chỉ các việc trong sprint đang chạy |
| "Đưa ABC-4, ABC-5 vào sprint sau", "Trả ABC-3 về backlog" | Chuyển sprint (có xác nhận) |
| "Giao cho Lan sửa lỗi callback, làm trong sprint này" | Tạo issue và đưa vào sprint đang chạy |

**Trên tab Giám sát:**
- Tên sprint hiện dưới trạng thái mỗi việc. Có bộ lọc theo sprint, gồm cả "không thuộc sprint (backlog)".
- Khung **Thao tác** có thêm mục **Sprint**: chọn sprint đang chạy, sprint sắp tới, hoặc Backlog.
- Cờ cảnh báo mới:
  - "Sprint … kết thúc sau N ngày": sprint còn ≤ `SPRINT_WARN_DAYS` ngày mà việc chưa xong.
  - "SPRINT … QUÁ HẠN": sprint đã quá ngày kết thúc mà vẫn đang chạy.
  - "SPRINT … ĐÃ ĐÓNG mà chưa xong": việc bị bỏ lại từ sprint trước.

**Kiểm tra:** `py check_jira_fields.py ABC` cho biết ID trường Sprint, các board và sprint đang chạy / sắp tới của project. Dò sai trường thì đặt `JIRA_SPRINT_FIELD=customfield_xxxxx` trong `.env`.

Chỉ board **Scrum** có sprint; board Kanban được bỏ qua. Project có nhiều board Scrum thì khi nói "sprint hiện tại", agent sẽ hỏi lại là sprint của board nào.

## Ngày bắt đầu / ngày kết thúc

Jira 7 chỉ có sẵn **Due Date**. Hai trường **Start date / End date** bạn thấy trên Gantt hay kế hoạch thường là custom field do plugin thêm. Nếu không ghi vào hai trường này, công cụ hiển thị sẽ lấy ngày tạo task làm ngày bắt đầu và cho ngày kết thúc **trùng ngày bắt đầu**.

Agent ghi cả hai ngày:

| Bạn gõ | Agent ghi |
|---|---|
| "Việc tích hợp VNPay từ thứ 2 đến thứ 6 tuần sau" | Ngày bắt đầu = thứ 2, ngày kết thúc = thứ 6 |
| "Viết tài liệu, hạn thứ 6" | Ngày bắt đầu = hôm nay (`JIRA_DEFAULT_START_TODAY`), ngày kết thúc = thứ 6 |
| "Dời ABC-12 sang bắt đầu 1/12, xong 10/12" | Sửa cả hai ngày |

- **Ngày kết thúc** luôn ghi vào Due Date, và ghi thêm vào trường End date nếu Jira có.
- **Ngày bắt đầu** ghi vào trường Start date.
- Agent **tự dò** hai trường theo tên ("Start date", "End date", "Ngày bắt đầu", "Ngày kết thúc", "Planned start"…). Khung xác nhận cho biết đang ghi vào trường nào.
- Trường dạng ngày giờ (`datetime`) được ghi kèm giờ và múi giờ.

**Kiểm tra Jira của bạn:**
```bat
py check_jira_fields.py ABC Task
```
Script liệt kê mọi trường ngày, đánh dấu trường agent đang dùng, và cho biết trường đó **có trên màn hình tạo issue** của project/loại issue hay chưa.

- Dò sai trường thì chỉ định trong `.env`: `JIRA_START_DATE_FIELD=customfield_10300`, `JIRA_END_DATE_FIELD=customfield_10301`.
- Trường chưa có trên màn hình tạo hoặc sửa issue thì Jira không cho ghi. Agent vẫn tạo issue (chỉ có Due Date) và báo cần nhờ admin thêm trường vào **Screen** của project.
- Ngày bắt đầu sau ngày kết thúc thì agent hỏi lại.

## Lỗi "The value "XYZ" does not exist for the field 'project'"

Jira báo không có project mã `XYZ`, **hoặc** tài khoản Jira của trợ lý (`JIRA_USER`) không có quyền xem project đó. Trợ lý giờ kiểm tra mọi mã project với danh sách project thật trên Jira trước khi chạy và báo bằng tiếng Việt, kèm project gần giống và **chỗ đang khai báo mã sai**:

- Chạy `py check_connections.py`: mục **Mã project trong danh bạ** liệt kê mã sai và nơi khai báo (nhóm, value stream, danh sách project quản lý, sản phẩm, quy tắc tự cập nhật).
- Sửa qua chat: *"bỏ project XYZ khỏi nhóm Payment"*, *"bỏ project XYZ khỏi VS An sinh"*, *"tôi không quản lý XYZ nữa"* (gỡ được cả mã không còn trên Jira), hoặc sửa `directory.json`.
- Quy tắc tự cập nhật lưu JQL cũ có mã sai: dòng quy tắc trên tab Tự động hoá báo lỗi rõ; xoá quy tắc rồi tạo lại với project đúng (form có gợi ý).
- **Tab Giám sát** (và báo cáo / PDF theo phạm vi mặc định): project không xem được được **lọc ra trước khi hỏi Jira**, nên bảng vẫn hiện đủ việc của các project xem được. Thông báo chỉ là một dòng nhỏ *"⚠ Bỏ qua 1 project không xem được ▸"* cạnh phạm vi giám sát; bấm vào mới hiện mã project, nơi khai báo và cách sửa. Lỗi trên tab Tự động hoá cũng thu gọn như vậy.
- Project đã **đổi mã** trên Jira: mã cũ được tự đổi sang mã mới.
- Nếu mã đúng mà vẫn báo: nhờ quản trị Jira cấp quyền *Browse Projects* cho tài khoản `JIRA_USER` trên project đó.

## Xử lý lỗi kết nối

Gặp lỗi kiểu `ConnectTimeoutError`, `Max retries exceeded`, `Không kết nối được tới Jira`… thì chạy:

```bat
py check_connections.py
```

Script thử lần lượt cho Jira, Gitea, LiteLLM, Mattermost: phân giải tên máy (DNS), mở cổng, gọi HTTP trực tiếp, gọi HTTP qua proxy hệ thống, rồi đăng nhập. Sau đó nó chỉ ra nguyên nhân:

| Kết quả | Nguyên nhân thường gặp | Cách sửa |
|---|---|---|
| Trực tiếp ✓, qua proxy ✗ | Python đi qua proxy công ty (cài trong Internet Options), proxy không ra được server nội bộ. **Hay gặp nhất trên Windows.** | Đặt `PROXY_BYPASS=true` trong `.env` |
| Cổng: hết thời gian chờ | Firewall chặn, chưa bật VPN, hoặc sai cổng | Mở đúng URL trong `.env` bằng trình duyệt **trên chính máy này** để so sánh |
| Cổng: bị từ chối | Sai cổng, hoặc sai http/https | Sửa URL theo địa chỉ dùng trên trình duyệt |
| DNS ✗ | Sai tên máy, hoặc máy không dùng DNS nội bộ | Dùng địa chỉ IP, hoặc bật VPN |
| HTTP 404 | Jira chạy dưới đường dẫn con | `JIRA_URL=http://may-chu:8080/jira` |
| Đăng nhập ✗ | Sai mật khẩu, hoặc tài khoản bị khoá do nhập sai nhiều lần | Đăng nhập lại trên web Jira (có thể phải nhập CAPTCHA) |

`CONNECT_TIMEOUT` (mặc định 10 giây) là thời gian chờ mở kết nối trước khi báo lỗi, để không phải chờ lâu khi mạng có vấn đề. Khi đồng bộ danh bạ lỗi, agent vẫn dùng dữ liệu lần trước và tiếp tục chạy.

## Giao diện web

Màn hình chia đôi: **Trò chuyện** luôn ở nửa trái, các tab khác hiện ở nửa phải. Kéo thanh dọc ở giữa để đổi kích thước hai nửa (nhấp đúp để chia đôi lại; phím ← → khi thanh đang được chọn). Kích thước và tab đang mở được nhớ cho lần sau. Trên điện thoại vẫn chuyển tab như cũ.

- **Trò chuyện**: gõ yêu cầu bằng tiếng Việt và xem từng bước agent đang làm. Khi agent muốn tạo, giao, sửa hoặc chuyển trạng thái issue, một khung **Đồng ý / Huỷ** hiện ra; chỉ khi bạn bấm Đồng ý thì thay đổi mới được ghi vào Jira.
- **Giám sát**: bảng đối chiếu Jira và Gitea có số liệu tổng hợp và cờ cảnh báo. Bảng này chạy trực tiếp, không qua LLM, nên nhanh. Nút "Hỏi trợ lý" trên mỗi dòng sẽ chuyển issue đó sang khung chat để trợ lý phân tích và đề xuất việc cần làm.
- **Nhiệm vụ quan trọng**: danh sách việc bạn theo dõi sát (xem mục *Nhiệm vụ quan trọng*).
- **Tự động hoá**: các nhiệm vụ trợ lý tự chạy, mỗi loại có nút **+ Thêm nhiệm vụ** và nút **Xoá** trên từng dòng:
  - *Lịch nhắc theo sprint*: chọn việc cần làm, mốc (kết thúc / bắt đầu sprint / hằng ngày), số ngày trước hoặc sau, giờ, VS. Bấm **Xem trước** để thấy lần chạy tới và cảnh báo, rồi **Đồng ý lưu**. Xoá cũng có bước xác nhận. Ngoài ra có Xem trước tin / Gửi ngay / Tắt.
  - *Nhắc nhở nhiệm vụ quan trọng*: chọn nhiệm vụ có sẵn hoặc nhập việc mới không có trên Jira, chọn lặp lại, ngày, giờ. Có Xong / Tắt / Xoá.
  - *Tự cập nhật nhiệm vụ quan trọng*: nhập project hoặc value stream, chu kỳ, điều kiện JQL thêm. Có Chạy ngay / Tắt / Xoá.
- **Scrum**: lịch sprint, value stream và Team Lead, kết nối Confluence.
- **Tải PDF** (tab Nhiệm vụ quan trọng, Giám sát và Scrum): bấm **⬇ Tải PDF**, máy chủ tạo file PDF (thư viện reportlab) và trình duyệt tải về ngay, không qua hộp thoại in. File gồm đúng nội dung đang hiển thị: tab Nhiệm vụ quan trọng theo tick "Ẩn việc đã xong", tab Giám sát theo bộ lọc đang chọn.
- **Xuất PDF từ khung chat**: yêu cầu kèm điều kiện, trợ lý tạo file và trả nút **📄 Tải PDF**:

  | Bạn gõ | File PDF |
  |---|---|
  | "Xuất pdf các nhiệm vụ còn tồn tại thuộc project VS1" | Việc chưa xong của VS1: ô số liệu + bảng (trạng thái, người làm, ưu tiên, hạn, sprint, cảnh báo) |
  | "… chia theo từng người" / "… theo trạng thái" | Tách thành từng nhóm, mỗi nhóm có tiêu đề và số việc |
  | "Xuất pdf việc quá hạn của nhóm BE", "In việc của chị Lan trong sprint hiện tại" | Lọc theo nhóm / người / sprint / điều kiện |
  | "In báo cáo giám sát VS Payment" | Kèm cờ Gitea: chưa có commit, đứng yên, PR chờ review… |
  | "In báo cáo sprint 2.4", "In danh sách nhiệm vụ quan trọng" | Báo cáo sprint theo người / danh sách nhiệm vụ quan trọng |

  **Bố cục file**: A4 ngang; dải tiêu đề màu kèm phạm vi, người tạo, thời điểm; các ô số liệu (ô cần chú ý như *Quá hạn*, *Có cảnh báo* tô đỏ); bảng có hàng tiêu đề lặp lại mỗi trang, dòng xen màu, cờ cảnh báo tô đỏ / cam, trạng thái tô màu (xong: xanh lá, đang làm: xanh dương), hạn đã qua tô đỏ; chân trang ghi nguồn dữ liệu (JQL) và *Trang x / y*. Tên file không dấu, vd `Danh sach viec - project VS1 2026-12-23.pdf`.

  File lưu trong thư mục `exports/` 30 ngày (không đẩy lên Gitea); tải lại link cần đăng nhập web. Font tiếng Việt lấy sẵn trên máy (Segoe UI / Arial / Tahoma trên Windows); muốn đổi font, đặt `PDF_FONT` / `PDF_FONT_BOLD` trong `.env`.
- Đăng nhập bằng `WEB_PASSWORD` trong `.env`. Mỗi trình duyệt có ngữ cảnh hội thoại riêng; bấm "Cuộc mới" để xoá ngữ cảnh.
- Dùng được trên điện thoại.

Web chạy bằng HTTP thường. Nếu cần truy cập từ ngoài mạng LAN, đặt phía sau Nginx có HTTPS.

**Lưu ý cấu hình**
- Jira 7.10.2 chưa có Personal Access Token → dùng username/password (Basic auth). Nên tạo một tài khoản riêng cho bot với quyền vừa đủ.
- Gitea: tạo token ở *Settings → Applications*, quyền **đọc** repository là đủ (pm-agent không ghi gì lên Gitea).
- LLM: xem mục **LiteLLM** ngay dưới.

## LiteLLM

Trợ lý gọi LLM qua LiteLLM proxy theo chuẩn OpenAI (`POST /v1/chat/completions`, header `Authorization: Bearer <virtual key>`).

1. Điền `LLM_BASE_URL` (địa chỉ LiteLLM, vd `http://litellm.local:4000/v1`) và `LLM_API_KEY` (virtual key của bạn) vào `.env`.
2. Chạy `python check_llm.py`. Script này:
   - liệt kê các model mà key của bạn được dùng, để bạn chép đúng tên vào `LLM_MODEL` (đó là `model_name` admin đặt trong LiteLLM, có thể khác tên gốc trên Ollama);
   - thử chat thường;
   - thử **function calling**. Agent chỉ hoạt động khi bước này đạt.

**Nếu bước function calling không đạt**, gửi admin LiteLLM đoạn này. Khai báo model bằng tiền tố `ollama_chat/` (dùng API `/api/chat` của Ollama, hỗ trợ tools) thay cho `ollama/` (dùng `/api/generate`, không hỗ trợ tools đúng cách):

```yaml
model_list:
  - model_name: qwen3.6-27b
    litellm_params:
      model: ollama_chat/qwen3.6:27b
      api_base: http://<ollama-host>:11434
    model_info:
      supports_function_calling: true
```

Các lỗi hay gặp:
- `401`: key sai hoặc hết hạn.
- `400 Invalid model name`: `LLM_MODEL` không khớp tên trong LiteLLM.
- Timeout: model 27B chạy chậm; tăng `LLM_TIMEOUT`. Nếu admin đặt `request_timeout` thấp trong LiteLLM thì nhờ admin tăng lên.
- `429`: key bị giới hạn số request hoặc ngân sách (budget). Báo cáo giám sát có thể gọi model nhiều lần liên tiếp.

## Quy ước bắt buộc với team

Để trợ lý liên kết được code với việc, dev ghi **mã issue** vào ít nhất một trong các chỗ sau:
- Tên branch: `feature/ABC-123-login`
- Commit message: `ABC-123: thêm API đăng nhập`
- Tiêu đề PR: `ABC-123 Thêm API đăng nhập`

Nên bật thêm *Git pre-receive hook* hoặc nhắc trong code review để đảm bảo quy ước này.

## Ví dụ prompt

| Mục đích | Prompt |
|---|---|
| Giao việc | `Giao cho Nam viết API đăng nhập bằng JWT, ưu tiên cao, hạn thứ 6 tuần này` |
| Giao nhiều việc | `Tạo 3 task cho sprint: thiết kế DB (Lan), API user (Nam), màn hình login (Hoa), hạn 30/11` |
| Giám sát chung | `Hôm nay có việc nào đáng lo không?` |
| Theo người | `chị Lan đang làm những gì, có commit gì gần đây?` |
| Theo nhóm | `Nhóm backend có việc nào đáng lo không?` |
| Chọn người | `Giao việc sửa lỗi thanh toán cho người ít việc nhất nhóm BE` |
| Của mình | `Hôm nay tôi cần làm gì?`, `Giao cho tôi việc viết tài liệu API` |
| Theo issue | `ABC-123 tiến độ đến đâu rồi?` |
| Xử lý | `Bình luận nhắc tiến độ vào các việc không có commit quá 3 ngày` |
| Dọn trạng thái | `Các issue có PR đã merge thì chuyển sang Done` |

## Cảnh báo hiệu suất cá nhân (mặc định tắt)

Mặc định trợ lý **không** đưa ra cảnh báo, so sánh hay xếp hạng hiệu suất **theo từng người** (`PERFORMANCE_WARNINGS=false`, hoặc không có dòng này trong `.env`). Muốn bật, đặt `PERFORMANCE_WARNINGS=true` rồi khởi động lại trợ lý.

| | `true` (bật) | `false` (mặc định) |
|---|---|---|
| Thẻ thành viên ở tab Giám sát | "3 việc · 3 cảnh báo · 1 quá hạn", commit gần nhất, "đang trống việc"; người nhiều cảnh báo xếp đầu | Chỉ "3 việc", xếp theo tên |
| Trợ lý trong chat, báo cáo sáng | Trưởng nhóm: tập trung "ai đang kẹt", báo cáo theo thành viên | Không xếp hạng / so sánh / đánh giá ai (vd "ai quá hạn nhiều nhất", "ai chậm nhất", "ai ít commit"); báo cáo theo việc và project. Hỏi kiểu đó thì trợ lý trả lời là tính năng đang tắt |
| Gợi ý nhanh | "Nhóm mình hôm nay có ai đang kẹt không?" | "Việc nào của nhóm đang đứng yên, chưa có commit?" |
| Số liệu gửi cho trợ lý | Kèm số cảnh báo, số quá hạn, commit gần nhất của từng người | Bỏ các số đó |

**Luôn có** dù tắt, vì là thông tin về việc chứ không phải đánh giá người: cờ trên từng việc (QUÁ HẠN, chưa có commit, đứng yên, PR chờ review…), danh sách việc của một người khi bạn hỏi, gợi ý người đang ít việc để giao thêm, và giục tiến độ khi bạn yêu cầu.

## Các cờ cảnh báo của báo cáo giám sát

| Cờ | Ý nghĩa |
|---|---|
| ĐANG LÀM nhưng chưa có commit/branch | Issue ở trạng thái đang làm nhưng Gitea chưa thấy dấu vết |
| Không có commit mới N ngày | Đứng yên lâu hơn `STALE_DAYS` |
| QUÁ HẠN | Qua `duedate` mà chưa Done |
| PR đã merge nhưng issue chưa Done | Quên cập nhật Jira |
| N PR đang chờ review | Cần người review |
| Commit do người khác thực hiện | Người code khác người được giao (kiểm tra `user_map.json`) |

## Báo cáo sáng tự động

Báo cáo chạy ở chế độ **chỉ đọc**: lấy dữ liệu từ Jira và Gitea, nhờ LLM tóm tắt, và tự từ chối mọi thao tác ghi.

**Cách 1 — trên Jenkins (khuyên dùng, chạy được cả khi máy bạn tắt):** xem `Jenkinsfile.report.example`. Tạo một Pipeline job mới trỏ tới repo pm-agent trên Gitea, rồi tạo các Credentials `jira-bot`, `gitea-token`, `litellm-key`. Token Gitea ở đây chỉ cần quyền đọc.

**Cách 2 — Task Scheduler trên một máy Windows luôn bật.** Kết quả lưu vào `reports\YYYY-MM-DD.md`:

```bat
schtasks /create /tn "Bao cao Jira" /tr "C:\pm-agent\bao-cao.bat" /sc weekly /d MON,TUE,WED,THU,FRI /st 08:30
```

## Cấu trúc mã

| File | Vai trò |
|---|---|
| `config.py` | Đọc `.env` và `user_map.json` |
| `jira_client.py` | Gọi Jira REST v2 (search, create, assign, transition, comment) |
| `gitea_client.py` | Gọi Gitea API v1, tìm commit/branch/PR theo mã issue |
| `tools.py` | Khai báo công cụ cho LLM + logic báo cáo giám sát |
| `agent.py` | System prompt và vòng lặp tool-calling, hỏi xác nhận trước thao tác ghi |
| `check_jira_fields.py` | Xem trường ngày bắt đầu / kết thúc trên Jira và màn hình tạo issue |
| `check_connections.py` | Chẩn đoán kết nối tới Jira, Gitea, LiteLLM, Mattermost |
| `check_llm.py` | Kiểm tra kết nối LiteLLM, tên model và function calling |
| `web.py`, `static/index.html` | Giao diện web: chat, xác nhận thao tác, bảng giám sát |
| `Jenkinsfile.report.example` | Job báo cáo sáng chạy trên Jenkins |
| `start-web.bat`, `bao-cao.bat` | Chạy web / báo cáo trên Windows |
| `mattermost_client.py`, `notify.py`, `check_mattermost.py` | Kết nối Mattermost, soạn và gửi thông báo, kiểm tra cài đặt |
| `notes.py` | Ghi chú / nhắc nhở cá nhân (`notes.json`) |
| `important.py` | Nhiệm vụ quan trọng và quy tắc tự cập nhật (`important.json`) |
| `exports.py` | Tạo file PDF (reportlab) từ chat và nút Tải PDF (`exports/`, tải tại `/export/<id>.pdf`) |
| `roles.py` | Vai trò, phạm vi phụ trách, luật thao tác |
| `directory.py`, `sync_directory.py` | Danh bạ, tự đồng bộ, khớp tên thông minh |
| `confluence_client.py`, `sprint_calendar.py` | Đọc trang Confluence, phân tích bảng / ảnh lịch sprint (`sprint_calendar.json`) |
| `value_streams.py` | Value stream, Team Lead của VS, ghép sprint Jira theo VS + mã sprint |
| `scheduler.py`, `chay-lich.bat`, `Jenkinsfile.schedules.example` | Lịch nhắc của Scrum Master (`schedules.json`, `schedule_state.json`) |
| `main.py` | Giao diện dòng lệnh (`/reset`, `/exit`, `/confluence`, `--report`, `--yes`, `--run-schedules`, `--sync-calendar`) |

## Mở rộng gợi ý
- Gửi báo cáo sáng qua Telegram/Mattermost/email thay vì file.
- Thêm webhook Gitea → tự comment link commit/PR vào issue Jira khi có push.
- Thêm giao diện web (Open WebUI có thể gọi công cụ này qua *Tools/Functions*).
