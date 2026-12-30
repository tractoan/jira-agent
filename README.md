# jira-agent

Hệ thống trợ lý AI quản lý công việc trên **Jira Server 7.10.2** và giám sát code trên **Gitea**, dùng LLM nội bộ (Ollama `qwen3.6-27b` qua LiteLLM), chạy trên Windows, **Python 3.9 đến 3.13**.

| Thư mục | Chạy ở đâu | Vai trò |
|---|---|---|
| [`pm-agent/`](pm-agent/README.md) | Máy của Team Lead / trưởng nhóm / Scrum Master | Chat qua web để giao việc, giám sát tiến độ, nhắn Mattermost, lịch sprint từ Confluence, lịch nhắc tự động |
| [`ci-checker/`](ci-checker/README.md) | Jenkins | Kiểm tra từng commit trên Gitea: mã issue Jira, cập nhật trạng thái, AI review |

Tài liệu thiết kế: [`pm-agent/docs/THIET_KE_HE_THONG.md`](pm-agent/docs/THIET_KE_HE_THONG.md).

Bắt đầu nhanh (pm-agent):
```bat
cd pm-agent
copy .env.example .env      & rem điền Jira, Gitea, LiteLLM...
pip install -r requirements.txt   & rem requests + reportlab (tao file PDF)
start-web.bat               & rem mở http://localhost:8000
```

> Không commit `.env`, `user_map.json`, `directory.json`, `notes.json` và các file `*.cache.json` / trạng thái lịch: chứa mật khẩu hoặc dữ liệu nội bộ.
