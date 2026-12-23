"""Giao diện dòng lệnh.

  python main.py                 # trò chuyện tương tác
  python main.py --report        # in báo cáo giám sát rồi thoát (dùng cho cron)
  python main.py --yes "..."     # chạy 1 lệnh, tự đồng ý mọi thao tác ghi
"""
from __future__ import annotations

import argparse
import json
import sys

from agent import Agent


def ask_confirm(name: str, args: dict) -> bool:
    print(f"\n  ⚠ Trợ lý muốn thực hiện: {name}")
    for k, v in args.items():
        print(f"      {k}: {v}")
    return input("  Đồng ý? [y/N] ").strip().lower() in ("y", "yes", "c", "co", "có")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt", nargs="?", help="Chạy một yêu cầu rồi thoát")
    ap.add_argument("--yes", action="store_true", help="Tự đồng ý thao tác ghi (cẩn thận)")
    ap.add_argument("--report", action="store_true", help="Báo cáo giám sát nhanh")
    ap.add_argument("--run-schedules", action="store_true", help="Chạy các nhắc nhở đã tới giờ (Task Scheduler / Jenkins)")
    ap.add_argument("--sync-calendar", action="store_true", help="Đồng bộ lịch sprint từ Confluence")
    a = ap.parse_args()
    import config
    if config.python_warning():
        print(config.python_warning(), file=sys.stderr)

    from directory import directory
    msg = directory.sync_if_stale()   # danh bạ cũ hơn DIRECTORY_SYNC_HOURS -> cập nhật trước khi chạy
    if msg and not a.report:
        print(f"[danh bạ] {msg}")

    if a.sync_calendar:
        import sprint_calendar
        print(json.dumps(sprint_calendar.sync(), ensure_ascii=False, indent=2))
        return
    if a.run_schedules:
        import scheduler
        res = scheduler.tick()
        import important
        from tools import jira
        res += [r for r in important.tick(jira) if r.get("error") or r.get("added") or r.get("removed")]
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str) if res else "Không có nhắc nhở nào tới giờ.")
        return
    if a.report:
        # Chạy không người trực (cron/Jenkins): chỉ đọc, tự từ chối mọi thao tác ghi
        agent = Agent(confirm=lambda n, x: False)
        print(agent.ask("Chạy báo cáo giám sát trong phạm vi tôi phụ trách và tóm tắt các cảnh báo cần xử lý hôm nay, "
                        "theo đúng trọng tâm của vai trò của tôi; liệt kê cả nhắc nhở cá nhân đến hạn. Chỉ báo cáo, không tạo/sửa/bình luận issue."))
        return

    confirm = (lambda n, x: True) if a.yes else ask_confirm
    agent = Agent(confirm=confirm)

    if a.prompt:
        print(agent.ask(a.prompt))
        return

    print("Trợ lý Jira + Gitea. Gõ /reset để xoá ngữ cảnh, /exit để thoát.\n")
    while True:
        try:
            q = input("Bạn> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            continue
        if q in ("/exit", "/quit"):
            break
        if q.lower().startswith("/confluence"):
            from web import local_command
            print(f"\nTrợ lý> {local_command(q)[1]}\n")
            continue
        if q == "/reset":
            agent.reset()
            print("Đã xoá ngữ cảnh.\n")
            continue
        try:
            print(f"\nTrợ lý> {agent.ask(q)}\n")
        except Exception as e:
            print(f"\n[Lỗi] {e}\n", file=sys.stderr)


if __name__ == "__main__":
    main()
