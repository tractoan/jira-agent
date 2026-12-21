"""Kiểm tra kết nối Mattermost: đăng nhập (tài khoản hoặc token), các kênh tài khoản tham gia, ánh xạ thành viên, gửi thử tin cho chính bạn.

    py check_mattermost.py              # kiểm tra, không gửi gì
    py check_mattermost.py --send-test  # gửi thử 1 tin nhắn riêng cho bạn (ME / JIRA_USER)
"""
from __future__ import annotations

import sys

import config
from directory import directory
from mattermost_client import MattermostClient, MattermostError


def main():
    try:
        mm = MattermostClient()
        me = mm.me()
    except MattermostError as e:
        sys.exit(f"[1] ✗ {e}\n    Kiểm tra MM_URL và MM_USER / MM_PASSWORD (hoặc MM_TOKEN) trong .env. "
                 "Thử đăng nhập bằng chính tài khoản đó trên web Mattermost.")
    how = "token" if config.MM_TOKEN else "tài khoản/mật khẩu"
    print(f"[1] ✓ Kết nối OK bằng {how}, đăng nhập là @{me['username']}{' (bot)' if me.get('is_bot') else ''}")

    chans = mm.my_channels()
    print(f"[2] @{me['username']} là thành viên {len(chans)} kênh (chỉ đăng được vào các kênh này):")
    for c in chans[:30]:
        print(f"    ~{c['ref']:35} {c['display_name']}")
    if not chans:
        print(f"    ! Chưa tham gia kênh nào: thêm @{me['username']} vào kênh của nhóm/sản phẩm để đăng tin kèm @mention.")

    print(f"[3] {directory.sync()}")
    members = [m for m in directory.data["members"] if m.get("active", True)]
    missing = [m["username"] for m in members if not m.get("mattermost")]
    print(f"    {len(members) - len(missing)}/{len(members)} thành viên đã khớp tài khoản Mattermost")
    if missing:
        print(f"    Chưa khớp (khác email/username, thêm \"mattermost\": \"...\" trong directory.json): {', '.join(missing[:20])}")
    for kind in ("teams", "products"):
        for x in directory.data[kind]:
            if x.get("channel") and not directory.channel(x["channel"]):
                print(f"    ! {kind[:-1]} {x.get('name') or x.get('id')}: kênh '{x['channel']}' không tìm thấy hoặc bot chưa tham gia")

    if "--send-test" in sys.argv:
        import roles
        target = directory.mm_username(roles.me())
        mm.dm(target, ":wave: Tin thử từ trợ lý Jira + Gitea. Kết nối Mattermost hoạt động!")
        print(f"[4] ✓ Đã gửi tin thử cho @{target}")


if __name__ == "__main__":
    main()
