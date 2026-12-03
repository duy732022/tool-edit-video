"""Mở tool: chạy máy chủ trên máy rồi tự mở trình duyệt."""
import socket
import threading
import webbrowser

import uvicorn

PORT = 8899
URL = f"http://127.0.0.1:{PORT}"


def port_busy() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


if __name__ == "__main__":
    if port_busy():  # tool đang mở sẵn rồi thì chỉ mở trình duyệt
        webbrowser.open(URL)
    else:
        print(f"Tool dang chay tai {URL}  (dong cua so nay de tat tool)")
        threading.Timer(1.5, lambda: webbrowser.open(URL)).start()
        uvicorn.run("app.server:app", host="127.0.0.1", port=PORT, log_level="warning")
