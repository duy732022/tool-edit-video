"""Gửi báo lỗi về Telegram của chủ tool. Không bao giờ làm tool dừng vì lỗi khi gửi."""
from __future__ import annotations

import json
import platform
import socket
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF_FILE = ROOT / "ket_noi.json"
VERSION_FILE = ROOT / "version.txt"
MAX_LEN = 3900  # Telegram cho tối đa 4096 ký tự một tin

_last_sent: dict[str, float] = {}


def version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "0"
    except OSError:
        return "0"


def load_conf() -> dict:
    try:
        return json.loads(CONF_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_conf(new: dict) -> dict:
    conf = load_conf()
    conf.update(new)
    CONF_FILE.write_text(json.dumps(conf, ensure_ascii=False, indent=2), encoding="utf-8")
    return conf


def _tg(method: str, params: dict, timeout: int = 15) -> dict:
    token = load_conf().get("telegram_token", "").strip()
    if not token:
        raise RuntimeError("Chưa có mã bot Telegram")
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode("utf-8")
    with urllib.request.urlopen(url, data=data, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def find_chat_id() -> str:
    """Lấy mã cuộc trò chuyện từ tin nhắn gần nhất mà chủ tool gửi cho bot."""
    res = _tg("getUpdates", {})
    for upd in reversed(res.get("result", [])):
        msg = upd.get("message") or upd.get("channel_post") or {}
        chat = msg.get("chat", {})
        if chat.get("id"):
            save_conf({"telegram_chat_id": str(chat["id"])})
            return str(chat["id"])
    raise RuntimeError("Bot chưa nhận được tin nào. Hãy mở bot trên Telegram, bấm Start "
                       "hoặc gửi chữ 'hi', rồi bấm thử lại.")


def send(text: str) -> bool:
    conf = load_conf()
    if not conf.get("telegram_token") or not conf.get("telegram_chat_id"):
        return False
    try:
        res = _tg("sendMessage", {"chat_id": conf["telegram_chat_id"], "text": text[:MAX_LEN]})
        return bool(res.get("ok"))
    except Exception:
        return False


def machine(name: str = "") -> str:
    return (name or "").strip() or socket.gethostname()


def report(title: str, details: str, machine_name: str = "", key: str = "") -> None:
    """Gửi ngầm, không chờ. `key` giúp không gửi trùng 1 lỗi quá dày (5 phút/lần)."""
    if key:
        now = time.time()
        if now - _last_sent.get(key, 0) < 300:
            return
        _last_sent[key] = now
    text = (f"⚠️ LỖI TOOL EDIT VIDEO\n"
            f"Máy: {machine(machine_name)}\n"
            f"Phiên bản tool: {version()}\n"
            f"Windows: {platform.version()}  |  Python {platform.python_version()}\n"
            f"Lúc: {time.strftime('%d/%m/%Y %H:%M:%S')}\n"
            f"────────────\n{title}\n\n{details}\n────────────\n"
            f"👉 Chép toàn bộ tin này gửi cho Claude để sửa.")
    threading.Thread(target=send, args=(text,), daemon=True).start()
