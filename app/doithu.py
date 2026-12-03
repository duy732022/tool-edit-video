"""Mục 6: phân tích video đối thủ và lưu/mở các mẫu dựng."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import editor


def _nearest_format(w: int, h: int) -> str:
    r = w / h if h else 1
    best = min(((k, abs(v[0] / v[1] - r)) for k, v in editor.FORMATS.items() if v), key=lambda x: x[1])
    return best[0]


def _scene_cuts(video: Path) -> list[float]:
    res = editor._run([editor.find_bin("ffmpeg"), "-hide_banner", "-i", str(video), "-an",
                       "-vf", "scale=320:-2,select='gt(scene,0.3)',showinfo", "-f", "null", "-"])
    return [round(float(t), 2) for t in re.findall(r"pts_time:([\d.]+)", res.stderr)]


def _loudness(video: Path) -> float | None:
    res = editor._run([editor.find_bin("ffmpeg"), "-hide_banner", "-i", str(video), "-vn",
                       "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", res.stderr)
    return float(m.group(1)) if m else None


def analyze(video: Path, out_root: Path, n_frames: int = 8) -> dict:
    info = editor.probe(video)
    dur, w, h = info["duration"], info["width"], info["height"]
    folder = out_root / video.stem
    folder.mkdir(parents=True, exist_ok=True)
    frames = []
    for k in range(n_frames):
        t = dur * (k + 0.5) / n_frames
        name = f"khung_{k + 1:02d}.jpg"
        editor._run([editor.find_bin("ffmpeg"), "-hide_banner", "-v", "error", "-y",
                     "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                     "-vf", "scale=540:-2", "-q:v", "3", str(folder / name)])
        if (folder / name).is_file():
            frames.append({"file": name, "time": round(t, 1)})
    cuts = _scene_cuts(video)
    shot = dur / (len(cuts) + 1) if dur else 0
    loud = _loudness(video) if info["has_audio"] else None
    fmt = _nearest_format(w, h)

    notes = [f"Khung hình {w}x{h} → gần với {fmt}.",
             f"Dài {dur:.0f} giây, có khoảng {len(cuts)} lần chuyển cảnh "
             f"(trung bình {shot:.1f} giây đổi cảnh một lần)."]
    if shot and shot < 1.5:
        notes.append("Nhịp cắt RẤT NHANH, kiểu video trend giật theo nhạc.")
    elif shot and shot < 3:
        notes.append("Nhịp cắt nhanh, hợp video ngắn.")
    else:
        notes.append("Nhịp cắt chậm, mỗi cảnh giữ khá lâu.")
    if loud is None:
        notes.append("Video không có tiếng.")
    else:
        notes.append(f"Âm lượng trung bình {loud:.0f} dB"
                     + (" (khá to, nhạc dày)." if loud > -16 else "."))

    result = {"video": video.name, "width": w, "height": h, "duration": round(dur, 1),
              "khung_hinh": fmt, "so_canh": len(cuts) + 1, "giay_moi_canh": round(shot, 2),
              "moc_chuyen_canh": cuts[:200], "am_luong_db": loud, "frames": frames,
              "nhan_xet": notes}
    (folder / "ket_qua.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    return result


def load_analysis(out_root: Path, stem: str) -> dict | None:
    f = out_root / stem / "ket_qua.json"
    if f.is_file():
        return json.loads(f.read_text(encoding="utf-8"))
    return None


# ---------------------------------------------------------------- mẫu dựng

PRESET_SKIP = {"thu_muc_vao", "thu_muc_ra"}


def _preset_file(folder: Path, name: str) -> Path:
    clean = re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .")
    if not clean:
        raise ValueError("Tên mẫu không hợp lệ")
    return folder / f"{clean}.json"


def list_presets(folder: Path) -> list[str]:
    return sorted(p.stem for p in folder.glob("*.json"))


def save_preset(folder: Path, name: str, settings: dict) -> None:
    data = {k: v for k, v in settings.items() if k not in PRESET_SKIP and not k.startswith("_")}
    _preset_file(folder, name).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def read_preset(folder: Path, name: str) -> dict:
    f = _preset_file(folder, name)
    if not f.is_file():
        raise ValueError("Không thấy mẫu này")
    return json.loads(f.read_text(encoding="utf-8"))
