"""Đổi khung hình cho đoạn cắt. Kiểu 'bám mặt': cắt kín khung và tự dời khung theo khuôn mặt
nhân vật trong từng cảnh, để phim quay ngang cắt sang dọc 9:16 không bị mất mặt người đang nói."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from . import editor

TAGS = {"goc": "", "9:16": "doc", "16:9": "ngang", "1:1": "vuong", "4:5": "45"}
FIT_TAGS = {"bam_mat": "mat", "cat_day": "kin", "lam_mo": "mo", "vien_den": "vien"}
_cascade = None


def tag(s: dict) -> str:
    fmt = s.get("cat_khung_hinh", "goc")
    if fmt == "goc" or fmt not in editor.FORMATS:
        return ""
    return f"_{TAGS[fmt]}_{FIT_TAGS.get(s.get('cat_lap_khung', 'bam_mat'), 'kin')}"


def _face_cascade():
    global _cascade
    if _cascade is None:
        import cv2
        _cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _cascade


def _grab(src: Path, t: float, w: int, h: int):
    """Lấy 1 khung hình tại giây t, thu nhỏ còn rộng 640 điểm ảnh, trả về ảnh xám."""
    import numpy as np
    sw = 640
    sh = max(2, int(round(h * sw / w / 2)) * 2)
    res = subprocess.run([editor.find_bin("ffmpeg"), "-v", "error", "-ss", f"{t:.2f}", "-i", str(src),
                          "-frames:v", "1", "-vf", f"scale={sw}:{sh}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "pipe:1"], capture_output=True,
                         creationflags=editor.NO_WINDOW)
    if res.returncode != 0 or len(res.stdout) < sw * sh:
        return None
    return np.frombuffer(res.stdout[:sw * sh], dtype=np.uint8).reshape(sh, sw)


def face_track(src: Path, start: float, end: float, cuts: list[float], w: int, h: int,
               cache: Path) -> list[tuple[float, float]]:
    """Trả về [(giây tính từ đầu đoạn, vị trí giữa khung theo chiều ngang 0–1)] cho từng cảnh."""
    if cache.is_file():
        return [tuple(x) for x in json.loads(cache.read_text(encoding="utf-8"))]
    casc = _face_cascade()
    marks = [start] + [c for c in cuts if start + 0.2 < c < end - 0.2] + [end]
    shots, prev = [], 0.5
    for a, b in zip(marks, marks[1:]):
        xs = []
        for frac in (0.3, 0.7) if b - a > 0.8 else (0.5,):
            img = _grab(src, a + (b - a) * frac, w, h)
            if img is None:
                continue
            ih = img.shape[0]
            faces = casc.detectMultiScale(img, scaleFactor=1.1, minNeighbors=5,
                                          minSize=(ih // 10, ih // 10))
            if len(faces):
                x, _, fw, fh = max(faces, key=lambda f: f[2] * f[3])
                xs.append((x + fw / 2) / img.shape[1])
        cx = sum(xs) / len(xs) if xs else prev
        shots.append((round(a - start, 2), round(cx, 3)))
        prev = cx
    cache.write_text(json.dumps(shots), encoding="utf-8")
    return shots


def _piecewise(shots: list[tuple[float, float]]) -> str:
    """if(lt(t,t1),x0,if(lt(t,t2),x1,...)) — mỗi cảnh một vị trí."""
    expr = f"{shots[-1][1]}"
    for i in range(len(shots) - 2, -1, -1):
        expr = f"if(lt(t,{shots[i + 1][0]}),{shots[i][1]},{expr})"
    return expr


def build_filter(s: dict, info: dict, src: Path, start: float, end: float,
                 cuts: list[float], cache: Path) -> str | None:
    """Chuỗi -filter_complex cho video (ra nhãn [v]); None = giữ nguyên khung gốc."""
    fmt = s.get("cat_khung_hinh", "goc")
    if fmt == "goc" or not editor.FORMATS.get(fmt):
        return None
    W, H = editor.FORMATS[fmt]
    fit = s.get("cat_lap_khung", "bam_mat")
    w, h = info["width"], info["height"]
    if fit == "bam_mat":
        if w / h > W / H + 0.01:  # gốc rộng hơn khung → cắt bớt hai bên, bám theo mặt
            shots = face_track(src, start, end, cuts, w, h, cache)
            cx = _piecewise(shots) if shots else "0.5"
            return (f"[0:v]crop=w='trunc(ih*{W}/{H}/2)*2':h=ih:"
                    f"x='max(0,min(iw-ow,({cx})*iw-ow/2))':y=0,"
                    f"scale={W}:{H},setsar=1,format=yuv420p[v]")
        fit = "cat_day"  # gốc cao hơn hoặc bằng khung: cắt giữa là đủ
    return editor.video_chain(fmt, fit, W, H) + ";[base]format=yuv420p[v]"
