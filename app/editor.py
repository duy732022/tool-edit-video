"""Phần dựng video bằng FFmpeg: ghép nhạc, chèn logo, đổi khung hình, chạy hàng loạt."""
from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

from . import baoloi

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
OUT_SUFFIX = "_edit"
TEST_SUFFIX = "_thu"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FORMATS = {
    "goc": None,
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}

LOGO_POS = {
    "tren_trai": ("{m}", "{m}"),
    "tren_giua": ("(W-w)/2", "{m}"),
    "tren_phai": ("W-w-{m}", "{m}"),
    "giua": ("(W-w)/2", "(H-h)/2"),
    "duoi_trai": ("{m}", "H-h-{m}"),
    "duoi_giua": ("(W-w)/2", "H-h-{m}"),
    "duoi_phai": ("W-w-{m}", "H-h-{m}"),
}

DEFAULTS = {
    "thu_muc_vao": "",
    "thu_muc_ra": "",
    "dung_nhac": True,
    "cach_chon_nhac": "ngau_nhien",  # ngau_nhien | lan_luot | mot_bai
    "nhac_chon": [],                 # rỗng = dùng tất cả
    "nhac_bat_dau": 0,
    "am_luong_nhac": 100,
    "am_luong_goc": 20,
    "nho_dan_cuoi": 2,
    "dung_logo": False,
    "logo": "",
    "vi_tri_logo": "tren_phai",
    "co_logo": 15,
    "do_mo_logo": 90,
    "le_logo": 3,
    "dung_chu": False,
    "noi_dung_chu": "",
    "phong_chu": "win:arialbd.ttf",
    "vi_tri_chu": "tren",           # tren | giua | duoi
    "co_chu": 6,
    "mau_chu": "#ffffff",
    "vien_chu": True,
    "nen_chu": False,
    "khung_hinh": "goc",
    "cach_lap_khung": "lam_mo",      # lam_mo | cat_day | vien_den
    "chat_luong": "cao",             # cao | vua
    "bo_qua_da_lam": True,
    "ten_may": "",                   # tên máy hiện trong tin báo lỗi
    # Mục 7: cắt cảnh hay
    "cat_thu_muc_vao": "",
    "cat_thu_muc_ra": "",
    "cat_min": 30,
    "cat_max": 60,
    "cat_so_doan": 10,
    "cat_che_do": "ai",              # ai | nhanh
    "cat_ngon_ngu": "auto",
    "cat_xoa_am_thanh": True,
    "cat_khung_hinh": "9:16",        # giống video mẫu: dọc, kín màn hình
    "cat_lap_khung": "bam_mat",      # bam_mat | cat_day | lam_mo | vien_den
    # mục 8: ghép video bán hàng
    "bh_thu_muc_vao": "",
    "bh_thu_muc_ra": "",
    "bh_do_dai": 60,
    "bh_do_dai_min": 30,
    "bh_mo_dau": "tu_dong",          # tu_dong (AI chọn) | dau_tien (video đầu theo tên tệp)
    "bh_khung_hinh": "9:16",
    "bh_lap_khung": "cat_day",
    "bh_lam_moi": True,              # màn mở nhanh + làm khác đoạn mở đầu để tránh trùng bản gốc
    "bh_chu_mo_dau": "",             # chữ mở màn tự gõ; để trống thì AI viết
    # mục 9: tải video Facebook
    "tai_link": "",
    "tai_ten_kenh": "",
    "tai_moi_nhom": 4,
    "tai_ghep_luon": True,
}


class Stopped(Exception):
    pass


class FFmpegError(RuntimeError):
    """Lỗi ngắn để hiện cho người dùng, kèm `detail` dài để gửi báo lỗi."""

    def __init__(self, short: str, detail: str):
        super().__init__(short)
        self.detail = detail


# ---------------------------------------------------------------- công cụ chung

def find_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for p in base.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"):
        return str(p)
    raise RuntimeError(f"Không tìm thấy {name}. Hãy cài FFmpeg rồi mở lại tool.")


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=NO_WINDOW)


def list_files(folder, exts, skip_output: bool = False) -> list[Path]:
    folder = Path(folder) if folder else None
    if not folder or not folder.is_dir():
        return []
    items = [p for p in folder.iterdir()
             if p.is_file() and p.suffix.lower() in exts and not p.name.startswith(".")]
    if skip_output:
        items = [p for p in items
                 if not p.stem.endswith((OUT_SUFFIX, TEST_SUFFIX)) and ".dang_lam" not in p.name]
    return sorted(items, key=lambda p: p.name.lower())


def probe(path: Path) -> dict:
    res = _run([find_bin("ffprobe"), "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path)])
    if res.returncode != 0:
        raise RuntimeError(f"Không đọc được tệp {path.name} (có thể tệp bị hỏng)")
    info = json.loads(res.stdout or "{}")
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v:
        raise RuntimeError(f"{path.name} không có hình")
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if "rotate" in (v.get("tags") or {}):
        rot = int(float(v["tags"]["rotate"]))
    if abs(rot) % 180 == 90:
        w, h = h, w
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    return {
        "duration": dur,
        "width": w,
        "height": h,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


_encoder: str | None = None


def pick_encoder() -> str:
    """Dùng card NVIDIA nếu được (nhanh hơn nhiều), không thì dùng CPU."""
    global _encoder
    if _encoder is None:
        res = _run([find_bin("ffmpeg"), "-hide_banner", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=320x240:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"])
        _encoder = "h264_nvenc" if res.returncode == 0 else "libx264"
    return _encoder


# ---------------------------------------------------------------- dựng lệnh ffmpeg

def _even(n: float) -> int:
    return max(2, int(n) // 2 * 2)


def output_size(fmt: str, w: int, h: int) -> tuple[int, int]:
    size = FORMATS.get(fmt)
    return size if size else (_even(w), _even(h))


def video_chain(fmt: str, fit: str, W: int, H: int) -> str:
    if FORMATS.get(fmt) is None:
        return f"[0:v]scale={W}:{H},setsar=1[base]"
    if fit == "cat_day":
        return (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},setsar=1[base]")
    if fit == "vien_den":
        return (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
                f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[base]")
    # lam_mo: nền là chính video phóng to + làm mờ, video thật nằm giữa
    bw, bh = _even(W / 4), _even(H / 4)
    return (f"[0:v]split=2[bg0][fg0];"
            f"[bg0]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"boxblur=10:2,scale={W}:{H}[bg];"
            f"[fg0]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]")


def audio_chain(info: dict, music_idx: int | None, s: dict) -> str | None:
    dur = info["duration"]
    org_vol = float(s["am_luong_goc"]) / 100
    use_org = info["has_audio"] and org_vol > 0
    if music_idx is None:
        return f"[0:a]volume={org_vol:.2f}[a]" if use_org else None
    mus_vol = float(s["am_luong_nhac"]) / 100
    fade = min(float(s["nho_dan_cuoi"]), dur / 2)
    chain = (f"[{music_idx}:a]atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,volume={mus_vol:.2f},"
             f"afade=t=in:st=0:d=0.3")
    if fade > 0:
        chain += f",afade=t=out:st={max(0.0, dur - fade):.3f}:d={fade:.3f}"
    if use_org:
        return (chain + "[mus];"
                f"[0:a]volume={org_vol:.2f}[org];"
                f"[org][mus]amix=inputs=2:duration=longest:normalize=0[a]")
    return chain + "[a]"


def _ff_path(p: Path) -> str:
    """Viết đường dẫn theo kiểu FFmpeg hiểu được bên trong bộ lọc."""
    return "'" + str(p).replace("\\", "/").replace(":", "\\:").replace("'", "") + "'"


def text_chain(label_in: str, label_out: str, s: dict, W: int, text_file: Path) -> str:
    fs = max(8, int(W * float(s["co_chu"]) / 100))
    color = (s.get("mau_chu") or "#ffffff").lstrip("#")[:6] or "ffffff"
    y = {"tren": "h*0.08", "giua": "(h-text_h)/2", "duoi": "h-text_h-h*0.12"}.get(
        s.get("vi_tri_chu"), "h*0.08")
    opts = [f"fontfile={_ff_path(Path(s['_font_path']))}", f"textfile={_ff_path(text_file)}",
            f"fontsize={fs}", f"fontcolor=0x{color}", "x=(w-text_w)/2", f"y={y}",
            "text_align=C", f"line_spacing={fs // 4}", "expansion=none"]
    if s.get("vien_chu"):
        opts += [f"borderw={max(1, fs // 12)}", "bordercolor=black"]
    if s.get("nen_chu"):
        opts += ["box=1", "boxcolor=black@0.55", f"boxborderw={max(4, fs // 3)}"]
    return f"[{label_in}]drawtext=" + ":".join(opts) + f"[{label_out}]"


def encoder_args(encoder: str, quality: str) -> list[str]:
    high = quality == "cao"
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
                "-cq", "19" if high else "23", "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium",
            "-crf", "18" if high else "22", "-pix_fmt", "yuv420p"]


def build_command(src: Path, out: Path, info: dict, music: Path | None,
                  logo: Path | None, s: dict, encoder: str,
                  text_file: Path | None = None) -> list[str]:
    dur = info["duration"]
    if dur <= 0:
        raise RuntimeError("Không đọc được độ dài video")
    W, H = output_size(s["khung_hinh"], info["width"], info["height"])
    args = [find_bin("ffmpeg"), "-hide_banner", "-y", "-i", str(src)]
    filters = [video_chain(s["khung_hinh"], s["cach_lap_khung"], W, H)]
    idx, music_idx, logo_idx = 1, None, None
    if music:
        args += ["-stream_loop", "-1", "-ss", f"{float(s['nhac_bat_dau']):.2f}", "-i", str(music)]
        music_idx, idx = idx, idx + 1
    if logo:
        args += ["-i", str(logo)]
        logo_idx = idx

    if logo_idx is not None:
        lw = _even(W * float(s["co_logo"]) / 100)
        m = int(W * float(s["le_logo"]) / 100)
        x, y = LOGO_POS.get(s["vi_tri_logo"], LOGO_POS["tren_phai"])
        opacity = max(0.0, min(1.0, float(s["do_mo_logo"]) / 100))
        filters.append(f"[{logo_idx}:v]scale={lw}:-2,format=rgba,"
                       f"colorchannelmixer=aa={opacity:.2f}[lg]")
        filters.append(f"[base][lg]overlay={x.format(m=m)}:{y.format(m=m)}:format=auto[vl]")
    else:
        filters.append("[base]null[vl]")
    if text_file is not None:
        filters.append(text_chain("vl", "vt", s, W, text_file))
        filters.append("[vt]format=yuv420p[v]")
    else:
        filters.append("[vl]format=yuv420p[v]")

    audio = audio_chain(info, music_idx, s)
    if audio:
        filters.append(audio)
    args += ["-filter_complex", ";".join(filters), "-map", "[v]"]
    if audio:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    args += encoder_args(encoder, s["chat_luong"])
    args += ["-t", f"{dur:.3f}", "-movflags", "+faststart",
             "-progress", "pipe:1", "-nostats", "-f", "mp4", str(out)]
    return args


# ---------------------------------------------------------------- chạy hàng loạt

class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.running = False
        self.stop = False
        self.total = self.done = self.failed = self.skipped = 0
        self.current = ""
        self.current_pct = 0.0
        self.logs: list[str] = []
        self.proc: subprocess.Popen | None = None
        self.output_dir = ""
        self.errors: list[tuple[str, str]] = []  # (tên video, chi tiết lỗi) để báo về

    def log(self, msg: str):
        self.logs.append(time.strftime("%H:%M:%S  ") + msg)
        self.logs = self.logs[-400:]

    def snapshot(self) -> dict:
        return {
            "running": self.running, "total": self.total, "done": self.done,
            "failed": self.failed, "skipped": self.skipped, "current": self.current,
            "current_pct": round(self.current_pct, 1), "logs": self.logs[-200:],
            "output_dir": self.output_dir,
        }


JOB = Job()


def run_ffmpeg(args: list[str], dur: float, job: Job):
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=err, text=True,
                                encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        job.proc = proc
        for line in proc.stdout:
            if line.startswith("out_time_us="):
                try:
                    job.current_pct = min(100.0, int(line.split("=")[1]) / 1e6 / dur * 100)
                except ValueError:
                    pass
            if job.stop:
                proc.kill()
                break
        proc.wait()
        job.proc = None
        if job.stop:
            raise Stopped()
        if proc.returncode != 0:
            err.seek(0)
            lines = [ln for ln in err.read().strip().splitlines() if ln.strip()]
            short = " | ".join(lines[-2:]) if lines else "FFmpeg báo lỗi"
            cmd = " ".join(f'"{a}"' if " " in a else a for a in args)
            detail = "\n".join(lines[-12:]) + "\n\nLệnh: " + cmd[:1500]
            raise FFmpegError(short, detail)


CLOUD_ATTRS = 0x1000 | 0x40000 | 0x400000  # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS


def _attrs(p: Path) -> int:
    try:
        return getattr(os.stat(p), "st_file_attributes", 0)
    except OSError:
        return 0


def _wait_for(src: Path, seconds: float) -> bool:
    """Chờ tệp xuất hiện lại (ổ mạng / ứng dụng đồng bộ đôi khi giấu tệp vài giây)."""
    end = time.time() + seconds
    while time.time() < end:
        if src.is_file():
            return True
        time.sleep(1)
    return src.is_file()


def _hydrate(src: Path):
    """Tệp 'chỉ có trên mây' (OneDrive, Google Drive): đọc hết một lượt để máy tải về trước."""
    if _attrs(src) & CLOUD_ATTRS:
        with open(src, "rb") as f:
            while f.read(8 * 1024 * 1024):
                pass


def diagnose(src: Path) -> str:
    """Thông tin gửi kèm báo lỗi để biết vì sao không mở được tệp."""
    lines = []
    try:
        st = os.stat(src)
        a = getattr(st, "st_file_attributes", 0)
        flags = [n for bit, n in ((0x1000, "OFFLINE"), (0x40000, "RECALL_ON_OPEN"),
                                  (0x400000, "RECALL_ON_DATA_ACCESS (tệp trên mây)")) if a & bit]
        lines.append(f"Tệp lúc kiểm tra: CÒN, {st.st_size} byte, thuộc tính: {', '.join(flags) or 'bình thường'}")
    except FileNotFoundError:
        lines.append("Tệp lúc kiểm tra: KHÔNG CÒN (đã bị chuyển / đổi tên / xoá)")
    except OSError as e:
        lines.append(f"Tệp lúc kiểm tra: lỗi ({e})")
    folder = src.parent
    if folder.is_dir():
        vids = list_files(folder, VIDEO_EXT, skip_output=True)
        lines.append(f"Thư mục gốc hiện còn {len(vids)} video")
        alike = [p.name for p in vids if p.stem[:22] == src.stem[:22] and p.name != src.name]
        if alike:
            lines.append("Có tệp tên gần giống: " + ", ".join(alike[:3]))
    else:
        lines.append("Thư mục gốc: KHÔNG CÒN")
    low = str(src).lower()
    for k in ("onedrive", "google drive", "my drive", "dropbox", "icloud"):
        if k in low:
            lines.append(f"Thư mục nằm trong ổ đồng bộ: {k}")
    try:
        lines.append(f"ffmpeg: {find_bin('ffmpeg')} | ffprobe: {find_bin('ffprobe')}")
    except RuntimeError as e:
        lines.append(str(e))
    return "\n".join(lines)


def _missing_error(src: Path) -> FFmpegError:
    return FFmpegError(f"Không thấy tệp {src.name} nữa: có thể đã bị chuyển, đổi tên hoặc xoá "
                       f"trong lúc tool đang chạy", "KIỂM TRA THÊM:\n" + diagnose(src))


def _run_with_retry(src: Path, args: list[str], dur: float, job: Job):
    """Nếu FFmpeg không mở được tệp gốc: chờ rồi thử lại 1 lần, vẫn hỏng thì báo rõ lý do."""
    for attempt in (1, 2):
        try:
            return run_ffmpeg(args, dur, job)
        except FFmpegError as e:
            if "Error opening input" not in e.detail:
                raise
            if attempt == 1 and _wait_for(src, 10):
                job.log("   Tạm thời không mở được tệp gốc, đang thử lại...")
                _hydrate(src)
                continue
            if not src.is_file():
                raise _missing_error(src) from e
            e.detail += "\n\nKIỂM TRA THÊM:\n" + diagnose(src)
            raise


def process_one(src: Path, out: Path, music: Path | None, logo: Path | None, s: dict, job: Job):
    if not _wait_for(src, 6):
        raise _missing_error(src)
    _hydrate(src)
    info = probe(src)
    tmp = out.with_name(out.stem + ".dang_lam.mp4")
    encoder = pick_encoder()
    text_file = None
    if s.get("dung_chu") and str(s.get("noi_dung_chu", "")).strip():
        text = str(s["noi_dung_chu"]).replace("\r\n", "\n").strip()
        text = text.replace("{ten_file}", src.stem)
        fd, name = tempfile.mkstemp(suffix=".txt", prefix="chu_")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        text_file = Path(name)
    try:
        try:
            _run_with_retry(src, build_command(src, tmp, info, music, logo, s, encoder, text_file),
                            info["duration"], job)
        except RuntimeError as e:
            if encoder == "libx264" or not src.is_file():
                raise
            job.log(f"   Card đồ hoạ báo lỗi ({e}), thử lại bằng CPU...")
            _run_with_retry(src, build_command(src, tmp, info, music, logo, s, "libx264", text_file),
                            info["duration"], job)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
        if text_file:
            text_file.unlink(missing_ok=True)


class MusicPicker:
    def __init__(self, songs: list[Path], mode: str):
        self.songs, self.mode, self.i, self.pool = songs, mode, 0, []

    def next(self) -> Path | None:
        if not self.songs:
            return None
        if self.mode == "mot_bai":
            return self.songs[0]
        if self.mode == "lan_luot":
            song = self.songs[self.i % len(self.songs)]
            self.i += 1
            return song
        if not self.pool:  # ngẫu nhiên nhưng hết vòng mới lặp lại bài
            self.pool = self.songs[:]
            random.shuffle(self.pool)
        return self.pool.pop()


def _worker(videos: list[Path], out_dir: Path, songs: list[Path], logo: Path | None,
            s: dict, test_only: bool):
    n = len(videos)
    picker = MusicPicker(songs, s["cach_chon_nhac"])
    try:
        how = "card NVIDIA (nhanh)" if pick_encoder() == "h264_nvenc" else "CPU"
        JOB.log(f"Bắt đầu {n} video — xuất bằng {how}")
        for i, src in enumerate(videos, 1):
            if JOB.stop:
                break
            out = out_dir / f"{src.stem}{TEST_SUFFIX if test_only else OUT_SUFFIX}.mp4"
            JOB.current, JOB.current_pct = src.name, 0.0
            if s["bo_qua_da_lam"] and not test_only and out.exists():
                JOB.skipped += 1
                JOB.done += 1
                JOB.log(f"[{i}/{n}] Bỏ qua vì đã làm rồi: {src.name}")
                continue
            music = picker.next()
            JOB.log(f"[{i}/{n}] {src.name}" + (f"  +  nhạc: {music.name}" if music else ""))
            t0 = time.time()
            try:
                process_one(src, out, music, logo, s, JOB)
                JOB.log(f"   Xong sau {time.time() - t0:.0f} giây → {out.name}")
            except Stopped:
                JOB.log("Đã dừng theo yêu cầu.")
                break
            except Exception as e:  # một video lỗi không làm dừng cả loạt
                JOB.failed += 1
                JOB.log(f"   LỖI: {e}")
                JOB.errors.append((src.name, getattr(e, "detail", "") or traceback.format_exc()))
            JOB.done += 1
    except Exception as e:
        JOB.log(f"LỖI: {e}")
        JOB.errors.append(("(cả loạt)", traceback.format_exc()))
    finally:
        ok = JOB.done - JOB.failed - JOB.skipped
        JOB.log(f"Kết thúc: {ok} xong, {JOB.skipped} bỏ qua, {JOB.failed} lỗi.")
        JOB.running, JOB.current, JOB.current_pct = False, "", 0.0
        if JOB.errors:
            _report_job(s, n)


def settings_summary(s: dict) -> str:
    keys = ("khung_hinh", "cach_lap_khung", "dung_nhac", "cach_chon_nhac", "am_luong_nhac",
            "am_luong_goc", "dung_logo", "vi_tri_logo", "co_logo", "dung_chu", "phong_chu",
            "co_chu", "chat_luong")
    return ", ".join(f"{k}={s.get(k)}" for k in keys)


def _report_job(s: dict, n: int):
    """Gom tất cả lỗi của 1 lần chạy thành 1 tin, tránh gửi dồn dập."""
    first_name, first_detail = JOB.errors[0]
    names = ", ".join(name for name, _ in JOB.errors[:10]) + ("…" if len(JOB.errors) > 10 else "")
    details = (f"Lỗi {len(JOB.errors)}/{n} video: {names}\n\n"
               f"Chi tiết lỗi đầu tiên ({first_name}):\n{first_detail[-1800:]}\n\n"
               f"Cài đặt: {settings_summary(s)}\n"
               f"Xuất bằng: {_encoder}")
    baoloi.report("Lỗi khi dựng video", details, s.get("ten_may", ""))


def start_job(s: dict, music_dir: Path, logo_dir: Path, test_only: bool = False):
    with JOB.lock:
        if JOB.running:
            raise RuntimeError("Tool đang chạy rồi. Chờ xong hoặc bấm Dừng.")
        if not s.get("thu_muc_vao"):
            raise RuntimeError("Bạn chưa chọn thư mục video gốc.")
        if not s.get("thu_muc_ra"):
            raise RuntimeError("Bạn chưa chọn thư mục lưu video xuất.")
        videos = list_files(s["thu_muc_vao"], VIDEO_EXT, skip_output=True)
        if not videos:
            raise RuntimeError("Không thấy video nào trong thư mục video gốc.")
        songs: list[Path] = []
        if s["dung_nhac"]:
            if s["nhac_chon"]:
                songs = [music_dir / n for n in s["nhac_chon"] if (music_dir / n).is_file()]
            else:
                songs = list_files(music_dir, AUDIO_EXT)
            if not songs:
                raise RuntimeError("Chưa có bài nhạc nào. Hãy thả nhạc vào mục Nhạc trend.")
        logo = None
        if s["dung_logo"]:
            logo = logo_dir / s["logo"] if s["logo"] else None
            if not logo or not logo.is_file():
                raise RuntimeError("Bạn đã bật logo nhưng chưa chọn logo nào.")
        if s.get("dung_chu"):
            if not str(s.get("noi_dung_chu", "")).strip():
                raise RuntimeError("Bạn đã bật chữ nhưng chưa gõ nội dung chữ.")
            if not s.get("_font_path") or not Path(s["_font_path"]).is_file():
                raise RuntimeError("Không tìm thấy phông chữ đã chọn. Hãy chọn phông khác.")
        out_dir = Path(s["thu_muc_ra"])
        out_dir.mkdir(parents=True, exist_ok=True)
        if test_only:
            videos = videos[:1]
        JOB.reset()
        JOB.running, JOB.total, JOB.output_dir = True, len(videos), str(out_dir)
    threading.Thread(target=_worker, args=(videos, out_dir, songs, logo, dict(s), test_only),
                     daemon=True).start()


def stop_job():
    JOB.stop = True
    if JOB.proc:
        JOB.proc.kill()
