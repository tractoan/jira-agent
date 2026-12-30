"""Chẩn đoán kết nối tới Jira, Gitea, LiteLLM, Mattermost: DNS -> cổng TCP -> HTTP (trực tiếp và qua proxy).

    py check_connections.py
"""
from __future__ import annotations

import socket
import sys
import urllib.request
from urllib.parse import urlparse

import requests
from requests.utils import get_environ_proxies

import config

OK, BAD, WARN = "✓", "✗", "!"


def services():
    out = [("Jira", config.JIRA_URL, "/rest/api/2/serverInfo", (config.JIRA_USER, config.JIRA_PASSWORD), "/rest/api/2/myself"),
           ("Gitea", config.GITEA_URL, "/api/v1/version", None, None)]
    if config.LLM_BASE_URL:
        out.append(("LiteLLM", config.LLM_BASE_URL, "/models", None, None))
    if config.MM_URL:
        out.append(("Mattermost", config.MM_URL, "/api/v4/system/ping", None, None))
    return out


def http(url, trust_env, auth=None, headers=None):
    s = requests.Session()
    s.trust_env = trust_env
    try:
        r = s.get(url, auth=auth, headers=headers or {}, timeout=(config.CONNECT_TIMEOUT, 20), verify=config.VERIFY_SSL)
        return r.status_code, None
    except requests.exceptions.SSLError as e:
        return None, f"lỗi SSL ({str(e)[:80]}); nếu dùng chứng chỉ nội bộ, thử VERIFY_SSL=false"
    except requests.exceptions.ConnectTimeout:
        return None, "hết thời gian chờ kết nối"
    except requests.exceptions.ProxyError as e:
        return None, f"lỗi proxy ({str(e)[:80]})"
    except requests.exceptions.ConnectionError as e:
        return None, type(e).__name__


def check(name, base, probe, auth, auth_probe):
    print(f"\n=== {name}: {base}")
    u = urlparse(base)
    if u.scheme not in ("http", "https") or not u.hostname:
        print(f"  {BAD} URL không hợp lệ (cần dạng http://may-chu:cong)")
        return False
    host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
    hints = []

    # 1. DNS
    try:
        ip = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)[0][4][0]
        print(f"  {OK} DNS: {host} -> {ip}")
    except socket.gaierror:
        print(f"  {BAD} DNS: không phân giải được tên '{host}'")
        hints.append("Sai tên máy, hoặc máy này không dùng DNS nội bộ / chưa bật VPN. Thử dùng địa chỉ IP trong .env.")
        ip = None

    # 2. Proxy hệ thống
    proxy = get_environ_proxies(base).get(u.scheme) if config.USE_SYSTEM_PROXY else None
    if proxy:
        print(f"  {WARN} Python sẽ đi qua proxy hệ thống: {proxy}")
    elif not config.USE_SYSTEM_PROXY:
        print(f"  {OK} Bỏ qua proxy hệ thống (PROXY_BYPASS=true)")

    # 3. TCP trực tiếp
    tcp_ok = False
    if ip:
        try:
            socket.create_connection((host, port), timeout=config.CONNECT_TIMEOUT).close()
            tcp_ok = True
            print(f"  {OK} Mở được cổng {port}")
        except socket.timeout:
            print(f"  {BAD} Cổng {port}: hết thời gian chờ (gói tin bị chặn, không có phản hồi)")
            hints.append(f"Firewall/VPN chặn, hoặc sai cổng. Mở {base} bằng trình duyệt trên CHÍNH máy này: "
                         "được thì so sánh lại URL/cổng trong .env; không được thì cần mở mạng / bật VPN.")
        except ConnectionRefusedError:
            print(f"  {BAD} Cổng {port}: bị từ chối (máy chủ không phục vụ ở cổng này)")
            hints.append("Sai cổng hoặc sai http/https. Xem lại địa chỉ đang dùng trên trình duyệt.")
        except OSError as e:
            print(f"  {BAD} Cổng {port}: {e}")

    # 4. HTTP: trực tiếp và qua proxy
    direct, derr = http(base + probe, trust_env=False)
    via, verr = (http(base + probe, trust_env=True) if proxy else (direct, derr))
    print(f"  {OK if direct else BAD} HTTP trực tiếp: {direct or derr}")
    if proxy:
        print(f"  {OK if via else BAD} HTTP qua proxy: {via or verr}")
        if direct and not via:
            hints.append("Trực tiếp được nhưng qua proxy thì lỗi -> đặt PROXY_BYPASS=true trong .env "
                         f"(hoặc NO_PROXY={host}).")
        elif via and not direct:
            hints.append("Chỉ vào được qua proxy -> giữ PROXY_BYPASS=false.")
    status = via if (proxy and config.USE_SYSTEM_PROXY) else direct
    if status == 404:
        hints.append(f"HTTP 404: có thể Jira/Gitea chạy dưới đường dẫn con (vd {base}/jira). Lấy đúng URL gốc từ trình duyệt.")

    # 5. Đăng nhập
    if status and status < 400 and auth_probe:
        code, err = http(base + auth_probe, trust_env=config.USE_SYSTEM_PROXY, auth=auth)
        if code == 200:
            print(f"  {OK} Đăng nhập OK ({auth[0]})")
        else:
            print(f"  {BAD} Đăng nhập: {code or err}")
            hints.append("Sai JIRA_USER / JIRA_PASSWORD, hoặc tài khoản bị khoá do nhập sai nhiều lần (cần CAPTCHA trên web).")

    for h in hints:
        print(f"  → {h}")
    return bool(status and status < 400)


def check_project_keys() -> bool:
    """Mã project khai báo trong danh bạ / value stream / quy tắc tự cập nhật mà Jira không có (hoặc không có quyền xem)."""
    import re as _re
    print("\n=== Mã project trong danh bạ")
    try:
        from directory import directory
        directory.reload()
        import tools
        vis = {p["key"].upper() for p in tools.jira.visible_projects()}
    except Exception as e:
        print(f"  {WARN} Không kiểm tra được: {e}")
        return True
    if not vis:
        print(f"  {WARN} Jira không trả project nào cho tài khoản {config.JIRA_USER} (thiếu quyền Browse Projects?)")
        return False
    d = directory.data
    keys = {k for t in d.get("teams", []) for k in t.get("projects", [])}
    keys |= {k for v in d.get("value_streams", []) for k in v.get("projects", [])}
    keys |= {p["key"] for p in d.get("projects", []) if p.get("key")}
    keys |= {str(p["project"]) for p in d.get("products", []) if p.get("project")}
    try:
        import important
        for r in important.rules():
            for m in _re.finditer(r'project\s*(?:=|in)\s*\(?([^)]*?)(?:\)|\s+AND|\s*$)', r.get("jql", ""), _re.I):
                keys |= {x.strip(' "\'') for x in m.group(1).split(",") if x.strip(' "\'')}
    except Exception:
        pass
    bad = sorted(k for k in keys if k.upper() not in vis and not tools.jira_has_project(k))
    if not bad:
        print(f"  {OK} {len(keys)} mã project đang dùng đều có trên Jira ({len(vis)} project xem được)")
        return True
    for k in bad:
        print(f"  {BAD} '{k}' không có trên Jira (hoặc không có quyền xem) — khai báo trong: {', '.join(tools._where_declared(k)) or '?'}")
    print(f"  → Sửa trong directory.json / qua chat (vd 'bỏ project {bad[0]} khỏi VS ...'), hoặc xoá và tạo lại quy tắc tự cập nhật.")
    return False


def main():
    sysproxy = {k: v for k, v in urllib.request.getproxies().items() if k in ("http", "https", "no")}
    print(f"Python {sys.version.split()[0]}" + (f"  {config.python_warning()}" if config.python_warning() else "  (trong khoảng đã kiểm thử 3.9 – 3.13)"))
    print("Proxy hệ thống:", sysproxy or "không có",
          "| PROXY_BYPASS =", not config.USE_SYSTEM_PROXY, "| CONNECT_TIMEOUT =", config.CONNECT_TIMEOUT, "giây")
    results = {s[0]: check(*s) for s in services()}
    if results.get("Jira"):
        results["Mã project"] = check_project_keys()
    import exports      # tạo file PDF: thư viện reportlab + font tiếng Việt (không cần mạng)
    pdf = exports.check()
    print("\n=== Tạo file PDF")
    print(f"  {OK} reportlab {pdf['reportlab']}, font {pdf['font']}" if pdf["ok"] else f"  {BAD} {pdf['error']}")
    results["PDF"] = pdf["ok"]
    print("\nTổng kết:", ", ".join(f"{k} {OK if v else BAD}" for k, v in results.items()))
    sys.exit(0 if all(results.values()) else 1)


if __name__ == "__main__":
    main()
