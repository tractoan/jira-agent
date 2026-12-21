"""Xem các trường NGÀY và trường SPRINT (Jira Software) trên Jira, trường nào agent đang dùng.

    py check_jira_fields.py                    # liệt kê trường ngày + kết quả tự dò
    py check_jira_fields.py ABC Task           # kiểm tra thêm: trường nào có trên màn hình TẠO issue của project/loại
"""
from __future__ import annotations

import sys

import config
from jira_client import JiraClient, JiraError


def main():
    jira = JiraClient()
    try:
        fields = [f for f in jira.fields() if f["type"] in ("date", "datetime")]
    except JiraError as e:
        sys.exit(f"✗ {e}")
    df = jira.date_fields()
    use = {(df["start"] or {}).get("id"): "← NGÀY BẮT ĐẦU", (df["end"] or {}).get("id"): "← NGÀY KẾT THÚC"}

    print("Các trường ngày trên Jira:")
    print(f"  {'ID':22} {'Tên':32} {'Kiểu':9} Nguồn")
    for f in sorted(fields, key=lambda x: (x["custom"], x["name"])):
        src = (f["plugin"] or "").split(":")[0] if f["custom"] else "có sẵn của Jira"
        print(f"  {f['id']:22} {f['name'][:32]:32} {f['type']:9} {src[:40]:40} {use.get(f['id'], '')}")

    print("\nAgent đang dùng:")
    print(f"  Ngày bắt đầu : {df['start']['id'] + ' (' + df['start']['name'] + ')' if df['start'] else 'KHÔNG CÓ (chỉ ghi Due Date)'}"
          f"{'  [cấu hình .env]' if config.JIRA_START_DATE_FIELD else '  [tự dò theo tên]' if df['start'] else ''}")
    print(f"  Ngày kết thúc: Due Date"
          + (f" + {df['end']['id']} ({df['end']['name']})" if df["end"] and df["end"]["id"] != "duedate" else ""))
    if not df["start"]:
        print("\n  → Nếu Gantt/kế hoạch của bạn dùng một trường ngày bắt đầu riêng, chọn đúng ID ở bảng trên rồi thêm vào .env:")
        print("      JIRA_START_DATE_FIELD=customfield_xxxxx")
        print("      JIRA_END_DATE_FIELD=customfield_yyyyy   (nếu ngày kết thúc cũng là trường riêng, không phải Due Date)")

    sf = jira.sprint_field()
    print("\nSprint (Jira Software):")
    print(f"  Trường Sprint: {sf or 'KHÔNG THẤY (Jira chưa cài Jira Software, hoặc đặt JIRA_SPRINT_FIELD trong .env)'}"
          f"{'  [cấu hình .env]' if config.JIRA_SPRINT_FIELD else '  [tự dò]' if sf else ''}")
    if sf and len(sys.argv) >= 2:
        try:
            boards = jira.boards(sys.argv[1])
            print(f"  Board của {sys.argv[1]}: " + (", ".join(f"{b['name']} (#{b['id']}, {b['type']})" for b in boards) or "không có"))
            for sp in jira.project_sprints(sys.argv[1]):
                print(f"    - {sp['name']} (#{sp['id']}, {sp['state']}"
                      + (f", {(sp.get('start') or '')[:10]} → {(sp.get('end') or '')[:10]}" if sp.get('start') else "") + ")")
        except JiraError as e:
            print(f"  ✗ Không đọc được board/sprint: {e}")

    if len(sys.argv) >= 2:
        project, itype = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "Task")
        try:
            meta = jira._req("GET", "/issue/createmeta", params={"projectKeys": project, "issuetypeNames": itype,
                                                                  "expand": "projects.issuetypes.fields"})
            on_screen = set(meta["projects"][0]["issuetypes"][0]["fields"])
        except (JiraError, IndexError, KeyError) as e:
            sys.exit(f"\n✗ Không đọc được màn hình tạo issue của {project}/{itype}: {e}")
        print(f"\nMàn hình TẠO issue của {project} / {itype}:")
        for label, f in (("Due Date", {"id": "duedate", "name": "Due Date"}), ("Ngày bắt đầu", df["start"]), ("Ngày kết thúc", df["end"])):
            if f and (label == "Due Date" or f["id"] != "duedate"):
                ok = f["id"] in on_screen
                print(f"  {'✓' if ok else '✗'} {label}: {f['name']} ({f['id']})"
                      + ("" if ok else "  → CHƯA có trên màn hình: nhờ admin thêm vào Screen, nếu không Jira sẽ bỏ qua trường này"))


if __name__ == "__main__":
    main()
