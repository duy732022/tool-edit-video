"""Mở tool: chạy máy chủ trên máy rồi tự mở trình duyệt."""
import json
import re
import socket
import subprocess
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

PORT = 8899
URL = f"http://127.0.0.1:{PORT}"
ROOT = Path(__file__).resolve().parent


def port_busy() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def running_version() -> str | None:
    """Bản của tool đang chạy sẵn; None nếu cổng này không phải tool của mình."""
    try:
        with urllib.request.urlopen(f"{URL}/api/connect", timeout=3) as r:
            info = json.loads(r.read())
        # bản cũ (trước 1.3.3) không có "ban_dang_chay" → coi là cũ, cần tắt để mở bản mới
        return str(info.get("ban_dang_chay") or "cu")
    except Exception:
        return None


def stop_old_tool():
    """Tắt tool cũ đang chạy (vd. vừa tự cập nhật xong mà cửa sổ cũ vẫn mở)."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                         errors="replace").stdout
    pids = {m.group(1) for m in re.finditer(rf"127\.0\.0\.1:{PORT}\s+\S+\s+LISTENING\s+(\d+)", out)}
    for pid in pids:
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True)
    for _ in range(20):
        if not port_busy():
            return
        time.sleep(0.5)


if __name__ == "__main__":
    local = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
    if port_busy():
        old = running_version()
        if old is not None and old != local:
            print(f"Dang tat tool ban cu ({old}) de mo ban moi ({local})...")
            stop_old_tool()
    if port_busy():  # tool đúng bản đang mở sẵn rồi thì chỉ mở trình duyệt
        webbrowser.open(URL)
    else:
        print(f"Tool dang chay tai {URL}  (dong cua so nay de tat tool)")
        threading.Timer(1.5, lambda: webbrowser.open(URL)).start()
        uvicorn.run("app.server:app", host="127.0.0.1", port=PORT, log_level="warning")
