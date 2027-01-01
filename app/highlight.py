"""Mục 7: tự tìm và cắt các cảnh hay (mặc định 30 giây – 1 phút) từ video dài.

Mỗi bước ghi kết quả ra thư mục làm việc của video, chạy lại thì bước đã xong được bỏ qua:
  am_thanh.wav → nang_luong.json → chuyen_canh.json → loi_thoai.json → canh_hay.json → cắt đoạn
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
import wave
from pathlib import Path

from . import baoloi, editor, khung

JOB = editor.Job()
_whisper = None


class Stopped(Exception):
    pass


def _check_stop():
    if JOB.stop:
        raise Stopped()


def _read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _write_json(p: Path, data):
    tmp = p.with_name(p.name + ".moi")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _popen_wait(args: list[str], dur: float = 0, parse_progress: bool = False) -> str:
    """Chạy ffmpeg, dừng được giữa chừng, trả về phần chữ báo ra (stderr)."""
    proc = subprocess.Popen(args, stdout=subprocess.PIPE if parse_progress else subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            creationflags=editor.NO_WINDOW)
    err_lines: list[str] = []
    t = threading.Thread(target=lambda: err_lines.extend(proc.stderr), daemon=True)
    t.start()
    if parse_progress and proc.stdout:
        for line in proc.stdout:
            if line.startswith("out_time_us=") and dur:
                try:
                    JOB.current_pct = min(100.0, int(line.split("=")[1]) / 1e6 / dur * 100)
                except ValueError:
                    pass
            if JOB.stop:
                break
    while proc.poll() is None:
        if JOB.stop:
            proc.kill()
        time.sleep(0.3)
    t.join(2)
    if JOB.stop:
        raise Stopped()
    text = "".join(err_lines)
    if proc.returncode != 0:
        tail = [ln for ln in text.splitlines() if ln.strip()][-3:]
        raise RuntimeError("FFmpeg lỗi: " + " | ".join(tail))
    return text


# ---------------------------------------------------------------- bước 1–3: phân tích

def step_audio(src: Path, work: Path, dur: float) -> Path:
    wav = work / "am_thanh.wav"
    if not wav.is_file():
        JOB.current = "Tách âm thanh"
        tmp = work / "am_thanh.dang_lam.wav"
        _popen_wait([editor.find_bin("ffmpeg"), "-hide_banner", "-y", "-i", str(src), "-vn",
                     "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                     "-progress", "pipe:1", "-nostats", str(tmp)], dur, parse_progress=True)
        os.replace(tmp, wav)
    return wav


def step_energy(wav: Path, work: Path) -> list[float]:
    """Độ to từng giây (dB). Chỗ to bất thường thường là la hét, đánh nhau, nhạc cao trào."""
    out = work / "nang_luong.json"
    if out.is_file():
        return _read_json(out)
    import numpy as np
    JOB.current = "Đo độ to âm thanh"
    vals: list[float] = []
    with wave.open(str(wav), "rb") as w:
        rate = w.getframerate()
        while True:
            chunk = w.readframes(rate)
            if not chunk:
                break
            a = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
            vals.append(round(20 * np.log10(rms + 1.0), 2))
    _write_json(out, vals)
    return vals


def step_scenes(src: Path, work: Path, dur: float) -> list[float]:
    out = work / "chuyen_canh.json"
    if out.is_file():
        return _read_json(out)
    JOB.current, JOB.current_pct = "Tìm các lần chuyển cảnh", 0.0
    text = _popen_wait([editor.find_bin("ffmpeg"), "-hide_banner", "-i", str(src), "-an",
                        "-vf", "fps=6,scale=160:-2,select='gt(scene,0.32)',showinfo",
                        "-progress", "pipe:1", "-nostats", "-f", "null", "-"],
                       dur, parse_progress=True)
    cuts = [round(float(t), 2) for t in re.findall(r"pts_time:([\d.]+)", text)]
    _write_json(out, cuts)
    return cuts


# ---------------------------------------------------------------- bước 4: lời thoại

def _load_whisper():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        JOB.log("   Đang nạp bộ nhận giọng nói (lần đầu có thể tải về ~1,5 GB)...")
        threads = max(4, min(16, (os.cpu_count() or 8) - 2))
        _whisper = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8",
                                cpu_threads=threads)
    return _whisper


def step_transcript(wav: Path, work: Path, dur: float, lang: str) -> list[dict]:
    out = work / "loi_thoai.json"
    if out.is_file():
        return _read_json(out)
    import numpy as np
    model = _load_whisper()
    JOB.current, JOB.current_pct = "Nghe và chép lời thoại", 0.0
    # Tự đọc wav (16 kHz mono) rồi đưa thẳng vào, tránh thư viện PyAV hay lệch phiên bản
    with wave.open(str(wav), "rb") as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segments, info = model.transcribe(audio, language=None if lang in ("", "auto") else lang,
                                      beam_size=1, vad_filter=True,
                                      condition_on_previous_text=False)
    JOB.log(f"   Ngôn ngữ nhận ra: {info.language}")
    items = []
    for seg in segments:
        _check_stop()
        items.append({"start": round(seg.start, 2), "end": round(seg.end, 2),
                      "text": seg.text.strip()})
        JOB.current_pct = min(100.0, seg.end / dur * 100) if dur else 0
    _write_json(out, items)
    return items


# ---------------------------------------------------------------- bước 5: chọn cảnh

def _smooth(vals: list[float], win: int) -> list[float]:
    out, acc, q = [], 0.0, []
    half = win // 2
    padded = [vals[0]] * half + vals + [vals[-1]] * half
    for i, v in enumerate(padded):
        q.append(v)
        acc += v
        if len(q) > win:
            acc -= q.pop(0)
        if i >= win - 1:
            out.append(acc / len(q))
    return out[:len(vals)]


def _zscore(vals: list[float]) -> list[float]:
    import numpy as np
    a = np.array(vals, dtype=float)
    sd = float(a.std()) or 1.0
    return list((a - float(np.median(a))) / sd)


def second_scores(energy: list[float], cuts: list[float]) -> list[float]:
    n = len(energy)
    if n == 0:
        return []
    dens = [0.0] * n
    for c in cuts:
        if 0 <= int(c) < n:
            dens[int(c)] += 1
    e = _zscore(_smooth(energy, 5))
    d = _zscore(_smooth(dens, 10))
    return [0.65 * a + 0.35 * b for a, b in zip(e, d)]


def _boundaries(energy, cuts, segs):
    """Các mốc 'đẹp' để bắt đầu / kết thúc đoạn: đầu-cuối câu thoại, chuyển cảnh, chỗ lặng."""
    starts, ends = [s["start"] for s in segs], [s["end"] for s in segs]
    med = sorted(energy)[len(energy) // 2] if energy else 0
    quiet = [float(i) for i in range(1, len(energy) - 1)
             if energy[i] <= energy[i - 1] and energy[i] <= energy[i + 1] and energy[i] < med]
    return sorted(starts + cuts + quiet), sorted(ends + cuts + quiet), bool(segs)


def _snap(t: float, marks: list[float], window: float) -> float:
    best = min(marks, key=lambda m: abs(m - t), default=t)
    return best if abs(best - t) <= window else t


def _fit(start: float, end: float, total: float, lo: float, hi: float, marks) -> tuple[float, float]:
    starts, ends, has_speech = marks
    win = 4.0 if has_speech else 3.0
    start = _snap(start, starts, win)
    end = _snap(end, ends, win)
    if end - start < lo:
        end = _snap(start + lo, [e for e in ends if e >= start + lo], win + 4) or start + lo
        end = max(end, start + lo)
    if end - start > hi:
        cands = [e for e in ends if start + lo <= e <= start + hi]
        end = max(cands) if cands else start + hi
    start, end = max(0.0, start), min(total, end)
    if end - start < lo:  # sát cuối video
        start = max(0.0, end - lo)
    return round(start, 2), round(end, 2)


def pick_fast(energy, cuts, segs, total, lo, hi, n) -> list[dict]:
    sc = second_scores(energy, cuts)
    L = int(round((lo + hi) / 2))
    if len(sc) <= L:
        return [{"start": 0.0, "end": round(min(total, hi), 2), "tieu_de": "Cả video",
                 "ly_do": "Video ngắn hơn độ dài một đoạn", "diem": 5}]
    pref = [0.0]
    for v in sc:
        pref.append(pref[-1] + v)
    wins = sorted(((pref[i + L] - pref[i]) / L, i) for i in range(len(sc) - L))
    wins.reverse()
    chosen: list[tuple[float, int]] = []
    for score, i in wins:
        if all(abs(i - j) >= L + 5 for _, j in chosen):
            chosen.append((score, i))
        if len(chosen) >= n:
            break
    marks = _boundaries(energy, cuts, segs)
    top = chosen[0][0] if chosen else 1
    low = chosen[-1][0] if chosen else 0
    out = []
    for score, i in chosen:
        s, e = _fit(i, i + L, total, lo, hi, marks)
        peak = max(range(int(s), min(len(energy), int(e) + 1)), key=lambda k: energy[k], default=int(s))
        diem = 6 + round(4 * (score - low) / (top - low)) if top > low else 8
        out.append({"start": s, "end": e, "tieu_de": f"Cảnh cao trào ~{_mmss(peak)}",
                    "ly_do": "Âm thanh dồn dập và chuyển cảnh nhanh", "diem": int(diem)})
    return out


def _mmss(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


AI_PROMPT = """Bạn là biên tập viên chuyên cắt cảnh hay từ phim drama thành video ngắn đăng TikTok, Reels, Shorts.
Dữ liệu được gửi kèm gồm lời thoại của một video dài {total:.0f} giây (mỗi dòng có mốc [bắt đầu-kết thúc] tính bằng GIÂY) và danh sách các giây có âm thanh to bất thường.
Hãy chọn tối đa {n} đoạn HAY NHẤT, mỗi đoạn dài từ {lo:.0f} đến {hi:.0f} giây. Ưu tiên: cãi vã, tát hoặc đánh nhau, lật mặt, bí mật bị lộ, khóc lóc, tỏ tình, trả thù, câu thoại gây sốc, cliffhanger.
Cấu trúc mỗi đoạn phải giống các video drama ngắn đang viral:
- MỞ ĐẦU BẰNG MÓC CÂU: câu thoại đầu tiên (trong 2 giây đầu) đã là câu gây sốc, xúc phạm, tố cáo hoặc xung đột. Không mở bằng đoạn dẫn chuyện, chào hỏi hay cảnh yên bình.
- Xung đột leo thang liên tục, có người bị bắt nạt hoặc oan ức và người xem muốn bênh vực.
- KẾT LƠ LỬNG: dừng ngay ở khoảnh khắc căng nhất hoặc ngay trước khi sự thật được hé lộ (ví dụ "Để tôi giải thích…", một ánh mắt sững sờ). KHÔNG cắt vào phần giải quyết, để người xem tò mò muốn xem tiếp.
- Mỗi đoạn xem riêng vẫn hiểu, bắt đầu ở đầu một câu thoại, không cắt ngang giữa câu. Các đoạn không được trùng nhau.
CHỈ trả về một mảng JSON, không viết gì thêm, dạng:
[{{"start": 123.4, "end": 170.2, "tieu_de": "tiêu đề ngắn, hấp dẫn, tiếng Việt", "ly_do": "vì sao cảnh này hay", "diem": 9}}]"""


def _claude_bin() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    p = Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"
    return str(p) if p.is_file() else None


AI_MODEL = "claude-opus-5-6"
# AI thử lần lượt: máy chủ bận hoặc trả lời sai thì thử lại, lần cuối đổi sang Sonnet
AI_TRIES = (AI_MODEL, AI_MODEL, "claude-sonnet-5-6")


class AiBusy(RuntimeError):
    """Lỗi tạm thời (máy chủ AI bận, quá tải, mạng chập chờn): thử lại được."""


def ai_key() -> str:
    return str(baoloi.load_conf().get("anthropic_api_key") or "").strip()


def ai_source() -> str:
    """'claude' = Claude cài trên máy (miễn phí theo tài khoản), 'api' = khoá API, '' = không có."""
    if _claude_bin():
        return "claude"
    return "api" if ai_key() else ""


def _ask_claude_cli(exe: str, prompt: str, data: str) -> str:
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)
    res = subprocess.run([exe, "-p", prompt], input=data, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=900, env=env,
                         creationflags=editor.NO_WINDOW)
    if res.returncode != 0:
        raise RuntimeError("Claude trên máy báo lỗi: " + (res.stdout or res.stderr)[-300:])
    return res.stdout


# Khoá của bên bán lại FableAI (sk-ant-fai-...) phải gửi tới máy chủ của họ, không phải Anthropic.
RESELLERS = {"sk-ant-fai-": "https://api.fableaiapi.com"}


def ai_base_url(key: str) -> str | None:
    custom = str(baoloi.load_conf().get("anthropic_base_url") or "").strip().rstrip("/")
    if custom:
        return custom
    return next((url for pre, url in RESELLERS.items() if key.startswith(pre)), None)


SYSTEM_JSON = ("Bạn là bộ phận chọn cảnh tự động của một phần mềm dựng video. Nội dung gửi tới là lời thoại "
               "phim truyện hư cấu để chọn đoạn cắt. Luôn trả lời bằng đúng một mảng JSON, không viết gì khác.")


def _ask_api(prompt: str, data: str, model: str = AI_MODEL) -> str:
    import anthropic
    key = ai_key()
    base = ai_base_url(key)
    client = anthropic.Anthropic(api_key=key, base_url=base, timeout=900, max_retries=3)
    content = [{"role": "user", "content": prompt + "\n\n" + data}]
    try:
        if base:  # máy chủ trung gian: yêu cầu cơ bản, không beta, không stream
            # (khi stream, FableAI trộn phần suy nghĩ của AI vào câu trả lời)
            msg = client.messages.create(model=model, max_tokens=16000, system=SYSTEM_JSON,
                                         messages=content)
        else:
            with client.beta.messages.stream(
                    model=model, max_tokens=32000, system=SYSTEM_JSON,
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                    output_config={"effort": "medium"}, messages=content) as stream:
                msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise RuntimeError("Khoá API sai hoặc đã bị xoá")
    except anthropic.PermissionDeniedError:
        raise RuntimeError("Khoá API không có quyền dùng AI")
    except anthropic.RateLimitError:
        raise AiBusy("AI đang quá tải hoặc tài khoản chạm hạn mức")
    except anthropic.BadRequestError as e:
        if "credit" in str(e).lower():
            raise RuntimeError("Tài khoản API hết tiền, cần nạp thêm")
        raise RuntimeError(f"AI từ chối yêu cầu: {e.message}")
    except anthropic.APIConnectionError:
        raise AiBusy("Không kết nối được tới AI, kiểm tra mạng")
    except anthropic.APIStatusError as e:
        if e.status_code == 402:
            raise RuntimeError("Tài khoản API hết tiền, cần nạp thêm mã credit")
        if e.status_code >= 500 or e.status_code == 429:
            raise AiBusy(f"Máy chủ AI đang bận ({e.status_code})")
        raise RuntimeError(f"Máy chủ AI lỗi ({e.status_code}): {str(e)[:200]}")
    if msg.stop_reason == "refusal":
        raise RuntimeError("AI từ chối xử lý nội dung phim này")
    return "".join(b.text for b in msg.content if b.type == "text")


def _parse_json_list(text: str):
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return None
    try:
        raw = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return raw if isinstance(raw, list) and raw and isinstance(raw[0], dict) else None


def pick_ai(energy, cuts, segs, total, lo, hi, n) -> list[dict]:
    src = ai_source()
    if not src:
        raise RuntimeError("Máy này chưa có Claude và chưa nhập khoá API")
    if len(segs) < 5:
        raise RuntimeError("Video gần như không có lời thoại")
    loud = sorted(range(len(energy)), key=lambda i: energy[i], reverse=True)[:40]
    med = sorted(energy)[len(energy) // 2]
    lines = [f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segs]
    data = ("LỜI THOẠI:\n" + "\n".join(lines) + "\n\nÂM THANH TO BẤT THƯỜNG (giây: mức to hơn bình thường):\n"
            + ", ".join(f"{i}: +{energy[i] - med:.0f}dB" for i in sorted(loud)))
    JOB.current, JOB.current_pct = "AI đang đọc lời thoại và chọn cảnh", 50.0
    prompt = AI_PROMPT.format(total=total, n=n, lo=lo, hi=hi)
    text, errors = "", []
    if _claude_bin():  # Claude cài trên máy: miễn phí, thử trước
        try:
            text = _ask_claude_cli(_claude_bin(), prompt, data).strip()
            if _parse_json_list(text) is None:
                raise RuntimeError("Claude trên máy trả lời không đúng dạng "
                                   "(có thể chưa đăng nhập): " + text[-200:])
        except Exception as e:
            errors.append(str(e))
            text = ""
    if not text and ai_key():  # Claude trên máy không có hoặc lỗi: dùng khoá API
        if errors:
            JOB.log("   Claude trên máy không chạy được → dùng khoá API")
        # AI qua khoá API đôi khi trả lời lạc đề: thử lại, lần cuối đổi sang mẫu Sonnet
        for k, model in enumerate(AI_TRIES, 1):
            try:
                reply = _ask_api(prompt, data, model).strip()
            except AiBusy as e:
                errors.append(f"lần {k}: {e}")
                JOB.log(f"   {e} (lần {k}), đợi rồi thử lại...")
                time.sleep(15 * k)
                continue
            except Exception as e:
                errors.append(str(e))
                break  # khoá sai, hết tiền: thử lại cũng vậy
            if _parse_json_list(reply) is not None:
                text = reply
                break
            errors.append(f"lần {k} AI trả lời sai dạng: {reply[:200]}")
            JOB.log(f"   AI trả lời sai dạng (lần {k}), thử lại...")
    if not text:
        raise RuntimeError(" | ".join(errors) or "Không có AI")
    raw = _parse_json_list(text)
    if raw is None:
        raise RuntimeError("AI không trả lời đúng dạng: " + text[-300:])
    marks = _boundaries(energy, cuts, segs)
    out: list[dict] = []
    for it in raw:
        try:
            s, e = float(it["start"]), float(it["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= s < total) or e <= s:
            continue
        s, e = _fit(s, e, total, lo, hi, marks)
        if any(s < o["end"] and e > o["start"] for o in out):
            continue
        out.append({"start": s, "end": e, "tieu_de": str(it.get("tieu_de", ""))[:120],
                    "ly_do": str(it.get("ly_do", ""))[:300], "diem": int(it.get("diem", 7) or 7)})
    if not out:
        raise RuntimeError("AI không chọn được đoạn nào hợp lệ")
    return out[:n]


# ---------------------------------------------------------------- bước 6: cắt

def step_cut(src: Path, clips: list[dict], out_dir: Path, work: Path, s: dict,
             cuts: list[float], info: dict) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = sorted(clips, key=lambda c: c["start"])
    tg = khung.tag(s)  # tên tệp đổi theo khung hình, đổi khung thì cắt lại bản mới
    prefix = short_name(src.stem, 30)
    keep = set()
    for k, c in enumerate(clips, 1):
        st = int(c["start"])
        keep.add(f"{prefix}_canh{k:02d}_{st // 60:02d}m{st % 60:02d}s{tg}.mp4")
    for old in out_dir.glob(f"{prefix}_canh*{tg}.mp4"):  # đoạn của lần chọn trước (vd. cách Nhanh)
        if old.name not in keep and not old.name.endswith(".dang_lam.mp4"):
            old.unlink(missing_ok=True)
    results = []
    for k, c in enumerate(clips, 1):
        _check_stop()
        dur = c["end"] - c["start"]
        st = int(c["start"])
        name = f"{prefix}_canh{k:02d}_{st // 60:02d}m{st % 60:02d}s{tg}.mp4"
        dest = out_dir / name
        JOB.current, JOB.current_pct = f"Cắt đoạn {k}/{len(clips)}", 0.0
        if not dest.is_file():
            if s.get("cat_lap_khung") == "bam_mat" and tg:
                JOB.current = f"Tìm mặt nhân vật, đoạn {k}/{len(clips)}"
            vf = khung.build_filter(s, info, src, c["start"], c["end"], cuts,
                                    work / f"mat_{st}_{int(c['end'])}.json")
            video_args = (["-filter_complex", vf, "-map", "[v]"] if vf else ["-map", "0:v:0"])
            JOB.current = f"Cắt đoạn {k}/{len(clips)}"
            tmp = dest.with_name(dest.stem + ".dang_lam.mp4")
            try:
                _popen_wait([editor.find_bin("ffmpeg"), "-hide_banner", "-y",
                             "-ss", f"{c['start']:.2f}", "-i", str(src), "-t", f"{dur:.2f}",
                             *video_args, "-map", "0:a:0?", "-c:v", "libx264",
                             "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                             "-progress", "pipe:1", "-nostats", "-f", "mp4", str(tmp)],
                            dur, parse_progress=True)
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
        thumb = work / f"anh_{k:02d}{tg}.jpg"
        if not thumb.is_file():  # ảnh lấy từ chính đoạn đã cắt nên thấy đúng khung hình
            editor._run([editor.find_bin("ffmpeg"), "-hide_banner", "-v", "error", "-y",
                         "-ss", f"{dur / 2:.2f}", "-i", str(dest), "-frames:v", "1",
                         "-vf", "scale='if(gt(iw,ih),480,-2)':'if(gt(iw,ih),-2,480)'",
                         "-q:v", "4", str(thumb)])
        JOB.log(f"   ✂ Đoạn {k}: {_mmss(c['start'])} → {_mmss(c['end'])} ({dur:.0f}s) {c['tieu_de']}")
        results.append(dict(c, file=name, anh=thumb.name, thoi_luong=round(dur, 1)))
    return results


# ---------------------------------------------------------------- chạy cả loạt

def short_name(stem: str, limit: int = 40) -> str:
    """Tên gọn cho thư mục và đoạn cắt: tên phim tải về thường rất dài, lặp 2 lần là vượt
    giới hạn 260 ký tự đường dẫn của Windows. Bỏ đuôi tải về, cắt ngắn, thêm mã để không trùng."""
    if len(stem) <= limit:
        return stem
    s = re.sub(r"^(YTSave\.to_|SnapSave\.io_|ssstik\.io_|savefrom\.net_)", "", stem, flags=re.I)
    s = re.sub(r"^YouTube_Media_[A-Za-z0-9_-]{11}_", "", s)
    s = re.sub(r"_?(\d{3,4}p|hd|fhd)$", "", s, flags=re.I)
    s = re.sub(r"[\s_\-.]+", "_", s).strip("_") or "video"
    tag = hashlib.md5(stem.encode("utf-8")).hexdigest()[:4]
    return f"{s[:limit].rstrip('_')}_{tag}"


def process_video(src: Path, s: dict, work_root: Path, out_root: Path):
    info = editor.probe(src)
    total = info["duration"]
    short = short_name(src.stem)
    work = work_root / short
    old = work_root / src.stem  # bản cũ đặt thư mục theo tên đầy đủ: giữ lại kết quả đã phân tích
    if old != work and old.is_dir() and not work.exists():
        os.replace(old, work)
    work.mkdir(parents=True, exist_ok=True)
    lo, hi = float(s["cat_min"]), float(s["cat_max"])
    n = int(s["cat_so_doan"])
    mode = s["cat_che_do"]
    key = f"{mode}_{lo:.0f}_{hi:.0f}_{n}"
    picked_file = work / f"canh_hay_{key}.json"

    wav = step_audio(src, work, total)
    energy = step_energy(wav, work)
    _check_stop()
    cuts = step_scenes(src, work, total)
    _check_stop()
    segs: list[dict] = []
    if mode == "ai":
        segs = step_transcript(wav, work, total, s.get("cat_ngon_ngu", "auto"))
        _check_stop()

    if picked_file.is_file():
        clips = _read_json(picked_file)
    else:
        clips = None
        if mode == "ai":
            try:
                clips = pick_ai(energy, cuts, segs, total, lo, hi, n)
                JOB.log(f"   AI đã chọn {len(clips)} cảnh hay")
            except Exception as e:
                JOB.log(f"   ⚠ Không dùng được AI ({e}) → chuyển sang cách Nhanh, đoạn sẽ không có tiêu đề")
                baoloi.report("AI chọn cảnh không chạy, đã chuyển sang cách Nhanh",
                              f"Video: {src.name}\nLý do: {e}", key=f"ai_fail_{e}"[:80])
        if clips is None:
            clips = pick_fast(energy, cuts, segs, total, lo, hi, n)
            # kết quả cách Nhanh lưu riêng, lần sau có AI thì chọn lại bằng AI
            picked_file = work / f"canh_hay_nhanh_{lo:.0f}_{hi:.0f}_{n}.json"
        _write_json(picked_file, clips)

    results = step_cut(src, clips, out_root / short, work, s, cuts, info)
    _write_json(work / "ket_qua.json", {"video": src.name, "thu_muc_ra": str(out_root / short),
                                       "che_do": mode, "doan": results})
    if s.get("cat_xoa_am_thanh", True):
        wav.unlink(missing_ok=True)  # tệp âm thanh tạm rất nặng; các bước khác đã lưu kết quả
    return results


def _worker(videos: list[Path], s: dict, work_root: Path, out_root: Path):
    try:
        for i, src in enumerate(videos, 1):
            if JOB.stop:
                break
            JOB.log(f"[{i}/{len(videos)}] {src.name}")
            t0 = time.time()
            try:
                res = process_video(src, s, work_root, out_root)
                JOB.log(f"   Xong {len(res)} đoạn sau {(time.time() - t0) / 60:.1f} phút")
            except Stopped:
                JOB.log("Đã dừng theo yêu cầu. Bấm chạy lại sẽ làm tiếp từ chỗ dừng.")
                break
            except Exception as e:
                JOB.failed += 1
                JOB.log(f"   LỖI: {e}")
                JOB.errors.append((src.name, traceback.format_exc()))
            JOB.done += 1
    finally:
        JOB.running, JOB.current, JOB.current_pct = False, "", 0.0
        JOB.log(f"Kết thúc: {JOB.done - JOB.failed} video xong, {JOB.failed} lỗi.")
        if JOB.errors:
            name, detail = JOB.errors[0]
            baoloi.report("Lỗi khi cắt cảnh hay",
                          f"Video: {name}\nChế độ: {s.get('cat_che_do')}\n\n{detail[-2500:]}",
                          s.get("ten_may", ""))


def start(s: dict, work_root: Path):
    with JOB.lock:
        if JOB.running:
            raise RuntimeError("Đang cắt rồi. Chờ xong hoặc bấm Dừng.")
        lo, hi = float(s["cat_min"]), float(s["cat_max"])
        if lo < 5 or hi < lo:
            raise RuntimeError("Độ dài đoạn không hợp lệ (tối thiểu ≥ 5 giây, tối đa ≥ tối thiểu).")
        videos = editor.list_files(s.get("cat_thu_muc_vao"), editor.VIDEO_EXT, skip_output=True)
        if not videos:
            raise RuntimeError("Không thấy video dài nào trong thư mục đã chọn.")
        out_root = Path(s["cat_thu_muc_ra"])
        out_root.mkdir(parents=True, exist_ok=True)
        JOB.reset()
        JOB.running, JOB.total, JOB.output_dir = True, len(videos), str(out_root)
    threading.Thread(target=_worker, args=(videos, dict(s), work_root, out_root), daemon=True).start()


def stop():
    JOB.stop = True


def results(work_root: Path) -> list[dict]:
    out = []
    for f in sorted(work_root.glob("*/ket_qua.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = _read_json(f)
            data["stem"] = f.parent.name
            out.append(data)
        except (OSError, json.JSONDecodeError):
            pass
    return out
