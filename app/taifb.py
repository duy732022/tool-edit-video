"""Mục 9: tải một loạt video (Facebook reels, video…) từ danh sách link, chia nhóm 3–4 video
rồi (tuỳ chọn) ghép luôn thành video bán hàng theo cách của mục 8.

Facebook không cho đọc danh sách cả trang khi chưa đăng nhập, nên người dùng lấy link bằng
nút "Lấy link" (bookmarklet) ngay trên trang họ đang xem trong Chrome, rồi dán vào tool.
"""
from __future__ import annotations

import re
import threading
import time
import traceback
from pathlib import Path

from . import banhang, baoloi, editor

JOB = editor.Job()
LINK_RE = re.compile(r"https?://[^\s\"'<>]+")


class Stopped(Exception):
    pass


VIDEO_RE = re.compile(r"/reel/\d|/videos/(?:[^/?]+/)?\d|/watch|/share/[vr]/|fb\.watch/|story_fbid|/posts/")
CHANNEL_MSG = ("Đây là link KÊNH, tool không tự đọc được danh sách video của kênh (Facebook bắt đăng nhập). "
               "Hãy mở kênh đó trên Chrome rồi bấm nút \"⬇ Tải kênh này\" trên thanh dấu trang: "
               "nó tự lấy số video bạn chọn và mở tool tải luôn.")


def is_channel(u: str) -> bool:
    """Link trang/kênh Facebook (không phải link một video)."""
    return "facebook.com" in u and not VIDEO_RE.search(u)


def parse_links(text: str) -> tuple[list[str], list[str]]:
    """Trả về (link video, link kênh bị bỏ qua)."""
    vids, chans = [], []
    for u in LINK_RE.findall(text or ""):
        u = u.rstrip(".,;)")
        if is_channel(u):
            chans.append(u)
            continue
        if not any(h in u for h in ("/watch", "v=", "story_fbid")):
            u = u.split("?")[0]
        if u not in vids:
            vids.append(u)
    return vids, chans


def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', " ", name or "").strip()
    return re.sub(r"\s+", "_", name)[:40] or time.strftime("kenh_%d-%m")


ID_RE = re.compile(r"/reel/(\d+)|[?&]v=(\d+)|/videos/(?:[^/?]+/)?(\d{6,})")


def video_id(url: str) -> str:
    m = ID_RE.search(url)
    return next((g for g in m.groups() if g), "") if m else ""


def known_ids(base: Path) -> set[str]:
    """Mã các video đã tải về trước đây, ở mọi kênh trong thư mục video sản phẩm
    (đọc danh sách đã tải và tên tệp 001_<mã>.mp4), để không tải trùng."""
    ids: set[str] = set()
    if not base.is_dir():
        return ids
    for f in base.rglob("_da_tai.txt"):
        try:
            ids.update(line.split()[-1] for line in f.read_text(encoding="utf-8").splitlines() if line.strip())
        except OSError:
            pass
    for f in base.rglob("*.mp4"):
        m = re.match(r"\d{3}_(\d{6,})$", f.stem)
        if m:
            ids.add(m.group(1))
    return ids


def _download(url: str, folder: Path, archive: Path, idx: int) -> Path | None:
    import yt_dlp

    got: list[str] = []

    def hook(d):
        if JOB.stop:
            raise Stopped()
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                JOB.current_pct = min(100.0, d.get("downloaded_bytes", 0) / tot * 100)
        elif d.get("status") == "finished":
            got.append(d.get("filename", ""))

    opts = {
        "format": "bv*+ba/b", "merge_output_format": "mp4", "quiet": True, "no_warnings": True,
        "outtmpl": str(folder / f"{idx:03d}_%(id)s.%(ext)s"), "download_archive": str(archive),
        "ffmpeg_location": str(Path(editor.find_bin("ffmpeg")).parent), "progress_hooks": [hook],
        "retries": 3, "noplaylist": True, "noprogress": True, "color": "no_color",
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    if not info:
        return None  # đã tải từ trước (có trong danh sách đã tải)
    p = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    return p if p.is_file() else None


def _worker(links: list[str], s: dict, root: Path, size: int, ghep: bool, bh_work: Path):
    try:
        root.mkdir(parents=True, exist_ok=True)
        archive = root / "_da_tai.txt"
        start_idx = len(list(root.rglob("*.mp4")))
        had = known_ids(root.parent)
        for i, url in enumerate(links, 1):
            if JOB.stop:
                break
            vid = video_id(url)
            if vid and vid in had:
                JOB.log(f"[{i}/{len(links)}] bỏ qua, video này đã tải trước đây")
                JOB.skipped += 1
                JOB.done += 1
                continue
            JOB.current, JOB.current_pct = f"Tải video {i}/{len(links)}", 0.0
            try:
                p = _download(url, root, archive, start_idx + i)
                if vid:
                    had.add(vid)
                JOB.log(f"[{i}/{len(links)}] " + (f"✅ {p.name}" if p else f"bỏ qua, đã tải trước đây: {url}"))
                if not p:
                    JOB.skipped += 1
            except Stopped:
                JOB.log("Đã dừng theo yêu cầu.")
                break
            except Exception as e:
                JOB.failed += 1
                msg = str(e).replace("ERROR: ", "")[:200]
                JOB.log(f"[{i}/{len(links)}] LỖI {url}: {msg}")
                if not any(k in msg for k in ("Unsupported URL", "login", "private", "not available", "removed")):
                    JOB.errors.append((url, traceback.format_exc()))
            JOB.done += 1

        # chia nhóm: các video chưa có nhóm, theo thứ tự tải, mỗi nhóm `size` video
        loose = sorted(p for p in root.glob("*.mp4"))
        n_old = len([d for d in root.iterdir() if d.is_dir() and d.name.startswith("nhom_")])
        groups = banhang.split_even(loose, size)
        made = []
        for g_i, g in enumerate(groups, n_old + 1):
            if len(g) < 2 and not JOB.stop:
                JOB.log(f"Còn {len(g)} video lẻ, để lại chờ lần tải sau.")
                continue
            d = root / f"nhom_{g_i:02d}"
            d.mkdir(exist_ok=True)
            for f in g:
                f.replace(d / f.name)
            made.append(d)
        if made:
            JOB.log(f"Đã chia thành {len(made)} nhóm, mỗi nhóm {size} video: {', '.join(d.name for d in made)}")
        if ghep and made and not JOB.stop:
            s2 = dict(s, bh_thu_muc_vao=str(root))
            # chỉ ghép các nhóm mới: tạm đánh dấu nhóm cũ bằng dấu _ để mục 8 bỏ qua
            JOB.log("Chuyển sang ghép video bán hàng (xem tiến độ ở trang Video bán hàng)...")
            JOB.current = "Chờ ghép video bán hàng"
            for _ in range(600):
                if not banhang.JOB.running:
                    break
                time.sleep(1)
            s2["_chi_nhom"] = [d.name for d in made]
            banhang.start(s2, bh_work)
    finally:
        JOB.running, JOB.current, JOB.current_pct = False, "", 0.0
        new = JOB.done - JOB.failed - JOB.skipped
        JOB.log(f"Kết thúc tải: {new} video mới, {JOB.skipped} video đã có từ trước (không tải lại), {JOB.failed} lỗi.")
        if JOB.skipped and not new:
            JOB.log("Tất cả video lần này đều đã tải rồi. Bấm lại nút \"⬇ Tải kênh này\" trên Facebook: "
                    "nút giờ tự bỏ qua video đã lấy và chỉ lấy video mới.")
        if JOB.errors:
            url, detail = JOB.errors[0]
            baoloi.report("Lỗi khi tải video", f"Link: {url}\n\n{detail[-2500:]}", s.get("ten_may", ""),
                          key="taifb_" + detail[-60:])


def start(s: dict, bh_work: Path):
    with JOB.lock:
        if JOB.running:
            raise RuntimeError("Đang tải rồi. Chờ xong hoặc bấm Dừng.")
        links, chans = parse_links(s.get("tai_link", ""))
        if not links and chans:
            raise RuntimeError(CHANNEL_MSG)
        if not links:
            raise RuntimeError("Chưa có link nào. Dán link video hoặc reels vào ô, mỗi dòng một link.")
        root = Path(s["bh_thu_muc_vao"]) / safe_name(s.get("tai_ten_kenh", ""))
        size = max(2, min(8, int(s.get("tai_moi_nhom", 4) or 4)))
        JOB.reset()
        JOB.running, JOB.total, JOB.output_dir = True, len(links), str(root)
        if chans:
            JOB.log(f"Bỏ qua {len(chans)} link kênh (không phải link video): {chans[0]}")
    threading.Thread(target=_worker, args=(links, dict(s), root, size, bool(s.get("tai_ghep_luon", True)), bh_work),
                     daemon=True).start()


def stop():
    JOB.stop = True
