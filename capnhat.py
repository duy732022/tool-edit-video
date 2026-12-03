"""Tự cập nhật tool từ GitHub mỗi lần mở. Lỗi gì cũng không chặn việc mở tool."""
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Chỉ cập nhật phần mã. Nhạc, logo, mẫu dựng, cài đặt, video của người dùng không bao giờ bị đụng tới.
UPDATE_PATHS = ("app/", "run.py", "capnhat.py", "requirements.txt", "version.txt", "dong_goi.ps1")


def ver(s: str) -> tuple:
    return tuple(int(x) for x in s.strip().split(".") if x.isdigit())


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def get(url: str, timeout: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "tool-edit-video-updater",
                                               "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def main():
    try:
        conf = json.loads(read(ROOT / "ket_noi.json") or "{}")
    except json.JSONDecodeError:
        conf = {}
    repo = (conf.get("github_repo") or "").strip()
    if not repo:
        return
    branch = conf.get("github_branch") or "main"
    local = read(ROOT / "version.txt").strip() or "0"
    try:
        remote = get(f"https://raw.githubusercontent.com/{repo}/{branch}/version.txt", 8).decode().strip()
    except Exception:
        print("Khong kiem tra duoc ban moi (co the mat mang). Van mo tool ban hien tai.")
        return
    if ver(remote) <= ver(local):
        print(f"Tool dang la ban moi nhat ({local}).")
        return

    print(f"Co ban moi {remote} (dang dung {local}). Dang tai ve...")
    data = get(f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}", 90)
    old_req = read(ROOT / "requirements.txt")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        prefix = names[0].split("/")[0] + "/"
        for name in names:
            rel = name[len(prefix):]
            if not rel or rel.endswith("/"):
                continue
            if not any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in UPDATE_PATHS):
                continue
            dest = ROOT / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".moi")
            tmp.write_bytes(z.read(name))
            os.replace(tmp, dest)
    if read(ROOT / "requirements.txt") != old_req:
        print("Dang cai them thu vien moi...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                        str(ROOT / "requirements.txt")])
    print(f"Da cap nhat len ban {remote}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Cap nhat bi loi, van mo tool ban cu:", e)
