"""Mục 8: ghép nhiều video của cùng một sản phẩm thành một video bán hàng.

Cách ghép học từ video mẫu của người dùng:
- Đầu video: một video gốc giữ gần như nguyên vẹn, có đủ tình huống (vấn đề → sản phẩm → công năng).
- Các video sau: chỉ lấy phần sản phẩm đang được dùng (công năng). Bỏ cảnh vấn đề, mở hộp,
  cầm sản phẩm đứng yên, cảnh kết. Riêng video cuối được giữ câu kêu gọi mua ở cuối.
- Mỗi đoạn giữ tiếng gốc của nó, cắt thẳng (không hiệu ứng chuyển).

Thư mục vào: có thư mục con thì mỗi thư mục con là một sản phẩm; không có thì cả thư mục là một sản phẩm.
AI (Claude trên máy hoặc khoá API) xem lưới khung hình có ghi giây của từng video để chọn đoạn.
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import subprocess
import threading
import time
import traceback
from pathlib import Path

import hashlib

from . import baoloi, doithu, editor, highlight, khung

JOB = editor.Job()
FONT = "C\\:/Windows/Fonts/arial.ttf"


class Stopped(Exception):
    pass


def _check_stop():
    if JOB.stop:
        raise Stopped()


def _write_json(p: Path, data):
    tmp = p.with_name(p.name + ".moi")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _run_ffmpeg(args: list[str], dur: float):
    """Chạy ffmpeg có thanh tiến độ, dừng được giữa chừng."""
    proc = subprocess.Popen(args + ["-progress", "pipe:1", "-nostats"], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            creationflags=editor.NO_WINDOW)
    err: list[str] = []
    t = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    t.start()
    for line in proc.stdout:
        if line.startswith("out_time_us=") and dur:
            try:
                JOB.current_pct = min(100.0, int(line.split("=")[1]) / 1e6 / dur * 100)
            except ValueError:
                pass
        if JOB.stop:
            proc.kill()
            break
    proc.wait()
    t.join(2)
    if JOB.stop:
        raise Stopped()
    if proc.returncode != 0:
        tail = [ln for ln in "".join(err).splitlines() if ln.strip()][-3:]
        raise RuntimeError("FFmpeg lỗi: " + " | ".join(tail))


# ---------------------------------------------------------------- tìm sản phẩm

def products(folder) -> list[tuple[str, list[Path]]]:
    root = Path(folder) if folder else None
    if not root or not root.is_dir():
        return []
    out = []
    for sub in sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))),
                      key=lambda p: p.name.lower()):
        vids = editor.list_files(sub, editor.VIDEO_EXT, skip_output=True)
        if len(vids) >= 1:
            out.append((sub.name, vids))
    if not out:
        vids = editor.list_files(root, editor.VIDEO_EXT, skip_output=True)
        if vids:
            out.append((root.name, vids))
    return out


# ---------------------------------------------------------------- xem hình từng video

def contact_sheet(src: Path, dur: float, dest: Path) -> float:
    """Lưới khung hình có ghi giây ở góc. Trả về số giây giữa hai ô."""
    step = max(0.5, round(dur / 40 * 2) / 2)  # tối đa ~40 ô
    if not dest.is_file():
        n = int(dur / step) + 1
        rows = (n + 7) // 8
        editor._run([editor.find_bin("ffmpeg"), "-v", "error", "-y", "-i", str(src), "-vf",
                     f"fps=1/{step},scale=200:-2,drawtext=fontfile='{FONT}':text='%{{pts\\:hms}}':"
                     f"x=4:y=4:fontsize=20:fontcolor=yellow:box=1:boxcolor=black@0.7,"
                     f"tile=8x{rows}:padding=2", "-frames:v", "1", "-q:v", "4", str(dest)])
    return step


AI_PROMPT = """Bạn là người dựng video bán hàng ngắn (TikTok, Reels). Có {n} video quay cùng một sản phẩm.
Mỗi video có một ảnh lưới khung hình, mỗi ô ghi giây ở góc trên trái (giờ:phút:giây), các ô cách nhau {steps}.
{info}

Hãy ghép thành MỘT video bán hàng dài từ {min_len} đến {max_len} giây, sao cho người xem thấy ngay sản phẩm hữu dụng:
1. MỞ ĐẦU: {mo_dau_rule} Video này giữ gần như nguyên vẹn từ giây 0 (có cảnh vấn đề → sản phẩm → công năng). Chỉ bỏ cảnh kết thừa ở cuối nếu có.
2. CÁC VIDEO SAU: mỗi video chỉ lấy PHẦN CÔNG NĂNG, tức cảnh sản phẩm ĐANG ĐƯỢC DÙNG và cho thấy tác dụng (bấm nút, rót, hâm nóng, làm lạnh, lắp, lau, số nhiệt độ hiện lên…).
   BỎ: cảnh vấn đề/tình huống mở đầu, mở hộp, cầm sản phẩm đứng yên, người ngồi nhìn, cảnh kết.
   DÙNG HẾT các video: mỗi video thường cho thấy một cách dùng khác (đồ uống khác, nơi dùng khác, người dùng khác), càng nhiều cách dùng người mua càng thấy hữu dụng.
   Chỉ bỏ một video khi nó lặp lại y hệt cảnh đã có, hoặc hoàn toàn không có cảnh sản phẩm đang được dùng.
3. ĐOẠN CUỐI CÙNG của cả video: nên là video có câu/cảnh kêu gọi mua hàng ở cuối, và giữ phần kêu gọi đó.
4. Mỗi đoạn dài ít nhất 2 giây, cắt ở chỗ chuyển cảnh. Tổng quá dài thì rút ngắn từng đoạn công năng chứ đừng bỏ video. Tổng chưa đủ {min_len} giây thì lấy dài hơn ở mỗi video (cả cảnh trước và sau phần công năng).

5. Thêm hai thứ để làm MỚI đoạn mở đầu (tránh giống hệt video gốc):
   - "hook": một câu mở đầu thật ngắn gây tò mò (tối đa 7 từ), VIẾT CÙNG NGÔN NGỮ với chữ đang hiện trên video (video chữ tiếng Anh thì viết tiếng Anh). Không bịa công dụng không có trong video.
   - "hook_canh": 3 khoảnh khắc ấn tượng nhất cho thấy công năng (ví dụ con số nhiệt độ hiện lên, lúc rót, lúc bấm nút), lấy từ các video KHÁC video mở đầu nếu được, mỗi cái ghi số video và giây.

CHỈ trả về một JSON, không viết gì thêm, dạng:
{{"mo_dau": 0, "doan": [{{"video": 0, "start": 0.0, "end": 15.3, "mo_ta": "tả ngắn tiếng Việt"}}, {{"video": 2, "start": 6.8, "end": 13.9, "mo_ta": "..."}}],
 "hook": "...", "hook_canh": [{{"video": 2, "giay": 9.5}}, {{"video": 1, "giay": 11.0}}, {{"video": 0, "giay": 10.0}}]}}
"video" là số thứ tự video (bắt đầu từ 0). Các đoạn xếp đúng thứ tự xuất hiện trong video ghép."""


def _parse_obj(text: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("doan"), list) else None


def _ask_cli(prompt: str, images: list[Path]) -> str:
    exe = highlight._claude_bin()
    files = "\n".join(f"- Ảnh lưới của video {i}: {p}" for i, p in enumerate(images))
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)
    res = subprocess.run([exe, "-p", prompt + "\n\nĐọc các ảnh sau bằng công cụ Read:\n" + files,
                          "--allowedTools", "Read", "--add-dir", str(images[0].parent)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=900, env=env, creationflags=editor.NO_WINDOW)
    if res.returncode != 0:
        raise RuntimeError("Claude trên máy báo lỗi: " + (res.stdout or res.stderr)[-300:])
    return res.stdout


def _ask_api(prompt: str, images: list[Path], model: str) -> str:
    import anthropic
    key = highlight.ai_key()
    base = highlight.ai_base_url(key)
    client = anthropic.Anthropic(api_key=key, base_url=base, timeout=900, max_retries=3)
    content = []
    for i, p in enumerate(images):
        content.append({"type": "text", "text": f"Ảnh lưới của video {i}:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.standard_b64encode(p.read_bytes()).decode()}})
    content.append({"type": "text", "text": prompt})
    system = "Bạn là bộ phận dựng video tự động. Luôn trả lời bằng đúng một JSON, không viết gì khác."
    try:
        msg = client.messages.create(model=model, max_tokens=8000, system=system,
                                     messages=[{"role": "user", "content": content}])
    except anthropic.AuthenticationError:
        raise RuntimeError("Khoá API sai hoặc đã bị xoá")
    except anthropic.APIConnectionError:
        raise highlight.AiBusy("Không kết nối được tới AI, kiểm tra mạng")
    except anthropic.APIStatusError as e:
        if e.status_code == 402:
            raise RuntimeError("Tài khoản API hết tiền, cần nạp thêm")
        if e.status_code >= 500 or e.status_code == 429:
            raise highlight.AiBusy(f"Máy chủ AI đang bận ({e.status_code})")
        raise RuntimeError(f"Máy chủ AI lỗi ({e.status_code}): {str(e)[:200]}")
    if msg.stop_reason == "refusal":
        raise RuntimeError("AI từ chối xử lý")
    return "".join(b.text for b in msg.content if b.type == "text")


def ask_ai(prompt: str, images: list[Path]) -> dict:
    errors = []
    if highlight._claude_bin():
        try:
            obj = _parse_obj(_ask_cli(prompt, images))
            if obj:
                return obj
            errors.append("Claude trên máy trả lời sai dạng (có thể chưa đăng nhập)")
        except Exception as e:
            errors.append(str(e))
    if highlight.ai_key():
        for k, model in enumerate(highlight.AI_TRIES, 1):
            try:
                reply = _ask_api(prompt, images, model)
            except highlight.AiBusy as e:
                errors.append(f"lần {k}: {e}")
                JOB.log(f"   {e} (lần {k}), đợi rồi thử lại...")
                time.sleep(15 * k)
                continue
            except Exception as e:
                errors.append(str(e))
                break
            obj = _parse_obj(reply)
            if obj:
                return obj
            errors.append(f"lần {k} AI trả lời sai dạng: {reply[:150]}")
    raise RuntimeError(" | ".join(errors) or "Máy này chưa có Claude và chưa nhập khoá API")


# ---------------------------------------------------------------- chọn đoạn

def _snap(t: float, cuts: list[float], dur: float, tol: float = 0.5) -> float:
    near = [c for c in cuts + [0.0, dur] if abs(c - t) <= tol]
    return min(near, key=lambda c: abs(c - t)) if near else t


def plan_fallback(infos: list[dict], opener: int, max_len: float) -> list[dict]:
    """Không có AI: mở đầu lấy nguyên video, video sau lấy từ lần chuyển cảnh thứ 2 tới gần cuối."""
    order = [opener] + [i for i in range(len(infos)) if i != opener]
    plan = []
    for k, i in enumerate(order):
        d, cuts = infos[i]["duration"], infos[i]["cuts"]
        if k == 0:
            s, e = 0.0, d
        else:
            s = cuts[1] if len(cuts) >= 2 and cuts[1] < d * 0.6 else d * 0.4
            e = d if k == len(order) - 1 else (cuts[-1] if cuts and cuts[-1] > s + 3 else d - 0.5)
        plan.append({"video": i, "start": s, "end": e, "mo_ta": "Mở đầu đủ tình huống" if k == 0 else "Phần sau (đoán, không có AI)"})
    return plan


def clean_plan(raw: list, infos: list[dict], max_len: float) -> list[dict]:
    plan = []
    for it in raw:
        try:
            i, s, e = int(it["video"]), float(it["start"]), float(it["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= i < len(infos):
            continue
        d, cuts = infos[i]["duration"], infos[i]["cuts"]
        s, e = max(0.0, _snap(s, cuts, d)), min(d, _snap(e, cuts, d))
        if e - s < 1.5:
            continue
        plan.append({"video": i, "start": round(s, 2), "end": round(e, 2), "mo_ta": str(it.get("mo_ta", ""))[:120]})
    # quá dài: cắt bớt đuôi các đoạn giữa trước, giữ nguyên đoạn mở đầu và đoạn cuối
    over = sum(p["end"] - p["start"] for p in plan) - max_len * 1.1
    for p in plan[1:-1][::-1]:
        if over <= 0:
            break
        cut = min(over, p["end"] - p["start"] - 2.5)
        if cut > 0:
            p["end"] = round(p["end"] - cut, 2)
            over -= cut
    return plan


def lengthen(plan: list[dict], infos: list[dict], min_len: float) -> list[dict]:
    """Tổng còn ngắn hơn mức tối thiểu: nới dần các đoạn ra tới hết video gốc (đuôi trước, rồi đầu)."""
    total = sum(p["end"] - p["start"] for p in plan)
    for side in ("end", "start"):
        for p in plan[1:] + plan[:1]:
            if total >= min_len:
                return plan
            d = infos[p["video"]]["duration"]
            need = min_len - total
            if side == "end":
                add = min(need, d - p["end"])
                p["end"] = round(p["end"] + add, 2)
            else:
                add = min(need, p["start"])
                p["start"] = round(p["start"] - add, 2)
            total += add
    return plan


# ---------------------------------------------------------------- dựng

SPEED = 1.05   # đoạn mở đầu chạy nhanh hơn một chút
FONT_BOLD = "C\\:/Windows/Fonts/arialbd.ttf"


def seg_len(p: dict) -> float:
    d = p["end"] - p["start"]
    return d / SPEED if p.get("kieu") == "mo_dau" else d


def _wrap(text: str, width: int = 16) -> str:
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines[:3])


def _ff_path(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "")


def build_segments(plan: list[dict], infos: list[dict], moments: list, lam_moi: bool) -> list[dict]:
    """Thêm màn mở nhanh 3 cảnh công năng trước video mở đầu, đánh dấu đoạn mở đầu để làm khác bản gốc."""
    segs = [dict(p) for p in plan]
    if not lam_moi or not segs:
        return segs
    segs[0]["kieu"] = "mo_dau"
    picks = []
    for m in moments or []:
        try:
            i, g = int(m["video"]), float(m["giay"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= i < len(infos) and 0.5 <= g <= infos[i]["duration"] - 0.5:
            picks.append((i, g))
    if len(picks) < 3:  # không có AI: lấy giữa các đoạn công năng, thiếu thì lấy trong đoạn mở đầu
        o = segs[0]
        picks += [(p["video"], (p["start"] + p["end"]) / 2) for p in segs[1:]]
        picks += [(o["video"], o["start"] + (o["end"] - o["start"]) * f) for f in (0.6, 0.8, 0.4)]
    seen, first, rest = set(), [], []  # ưu tiên mỗi cảnh một video khác nhau
    for i, g in picks:
        (rest if i in seen else first).append((i, g)); seen.add(i)
    picks = first + rest
    teaser = []
    for i, g in picks[:3]:
        d = infos[i]["duration"]
        s0 = max(0.0, min(g - 0.35, d - 0.9))
        teaser.append({"video": i, "start": round(s0, 2), "end": round(s0 + 0.9, 2), "kieu": "teaser",
                       "mo_ta": "Mở màn nhanh: cảnh công năng nổi bật"})
    return teaser + segs


def render(plan: list[dict], infos: list[dict], s: dict, dest: Path, hook_file: Path | None = None):
    fmt = s.get("bh_khung_hinh", "9:16")
    W, H = editor.FORMATS.get(fmt) or (infos[plan[0]["video"]]["width"], infos[plan[0]["video"]]["height"])
    fit = s.get("bh_lap_khung", "cat_day")
    args = [editor.find_bin("ffmpeg"), "-hide_banner", "-y"]
    chains, labels = [], ""
    for k, p in enumerate(plan):
        info = infos[p["video"]]
        args += ["-ss", f"{p['start']:.2f}", "-t", f"{p['end'] - p['start']:.2f}", "-i", str(info["path"])]
        v = editor.video_chain(fmt if editor.FORMATS.get(fmt) else "9:16", fit, W, H)
        v = v.replace("[0:v]", f"[{k}:v]").replace("[bg0]", f"[bg0_{k}]").replace("[fg0]", f"[fg0_{k}]") \
             .replace("[bg]", f"[bg_{k}]").replace("[fg]", f"[fg_{k}]").replace("[base]", f"[b{k}]")
        extra, aextra = "", ""
        if p.get("kieu") == "mo_dau":  # phóng nhẹ, chỉnh màu, nhanh hơn chút: khác hẳn bản gốc
            zw = int(W * 1.08) // 2 * 2
            extra = (f"scale={zw}:-2,crop={W}:{H},eq=contrast=1.06:saturation=1.18:brightness=0.02,"
                     f"setpts=PTS/{SPEED},")
            aextra = f",atempo={SPEED}"
        elif p.get("kieu") == "teaser":
            zw = int(W * 1.15) // 2 * 2
            extra = f"scale={zw}:-2,crop={W}:{H},eq=contrast=1.08:saturation=1.2,"
            if hook_file:
                extra += (f"drawtext=fontfile='{FONT_BOLD}':textfile='{_ff_path(hook_file)}':fontsize={int(W * 0.075)}:"
                          f"fontcolor=white:borderw={max(3, W // 240)}:bordercolor=black:line_spacing=10:"
                          f"box=1:boxcolor=0xE8473C@0.92:boxborderw={W // 40}:x=(w-text_w)/2:y=h*0.64-text_h/2,")
        chains.append(v + f";[b{k}]{extra}fps=30,setsar=1,format=yuv420p[v{k}]")
        if info["has_audio"]:
            chains.append(f"[{k}:a]aresample=44100,aformat=channel_layouts=stereo,"
                          f"atrim=0:{p['end'] - p['start']:.2f},asetpts=PTS-STARTPTS{aextra}[a{k}]")
        else:
            chains.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{seg_len(p):.2f}[a{k}]")
        labels += f"[v{k}][a{k}]"
    chains.append(f"{labels}concat=n={len(plan)}:v=1:a=1[v][a]")
    total = sum(seg_len(p) for p in plan)
    tmp = dest.with_name(dest.stem + ".dang_lam.mp4")
    try:
        _run_ffmpeg(args + ["-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[a]",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4", str(tmp)], total)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def process_product(name: str, videos: list[Path], s: dict, work_root: Path, out_root: Path) -> dict:
    work = work_root / highlight.short_name(name)
    work.mkdir(parents=True, exist_ok=True)
    max_len = float(s.get("bh_do_dai", 60))
    min_len = min(max_len, float(s.get("bh_do_dai_min", 30) or 0))
    infos = []
    for i, v in enumerate(videos):
        _check_stop()
        JOB.current, JOB.current_pct = f"Xem video {i + 1}/{len(videos)}", 100 * i / len(videos)
        info = editor.probe(v)
        cache = work / f"chuyen_canh_{i}.json"  # kèm tên tệp: đổi video thì tính lại
        if cache.is_file() and json.loads(cache.read_text(encoding="utf-8")).get("file") == v.name:
            cuts = json.loads(cache.read_text(encoding="utf-8"))["cuts"]
        else:
            cuts = doithu._scene_cuts(v)
            _write_json(cache, {"file": v.name, "cuts": cuts})
        sig = hashlib.md5(f"{v.name}|{v.stat().st_size}".encode("utf-8")).hexdigest()[:6]
        sheet = work / f"luoi_{i}_{sig}.jpg"
        step = contact_sheet(v, info["duration"], sheet)
        infos.append(dict(info, path=v, cuts=cuts, sheet=sheet, step=step))

    first_by_name = s.get("bh_mo_dau", "tu_dong") == "dau_tien"
    opener = 0
    key = f"ke_hoach2_{'dau' if first_by_name else 'ai'}_{min_len:.0f}-{max_len:.0f}.json"
    plan_file = work / key
    plan, hook, moments = None, "", []
    if plan_file.is_file():
        saved = json.loads(plan_file.read_text(encoding="utf-8"))
        if saved.get("files") == [v.name for v in videos]:
            plan, opener, how = saved["doan"], saved["mo_dau"], saved["cach"]
            hook, moments = saved.get("hook", ""), saved.get("hook_canh", [])
    if plan is None:
        _check_stop()
        JOB.current, JOB.current_pct = "AI đang xem các video và chọn phần công năng", 50.0
        info_txt = "\n".join(
            f"- Video {i}: {x['path'].name}, dài {x['duration']:.1f} giây, chuyển cảnh ở giây: "
            + (", ".join(f"{c:.1f}" for c in x["cuts"]) or "không có") for i, x in enumerate(infos))
        rule = ("dùng Video 0 làm mở đầu." if first_by_name else
                "chọn video có đủ tình huống nhất (có cảnh vấn đề rồi mới tới sản phẩm giải quyết) làm mở đầu.")
        prompt = AI_PROMPT.format(n=len(infos), info=info_txt, max_len=max_len, min_len=min_len, mo_dau_rule=rule,
                                  steps=", ".join(f"video {i}: {x['step']:g} giây" for i, x in enumerate(infos)))
        try:
            obj = ask_ai(prompt, [x["sheet"] for x in infos])
            opener = 0 if first_by_name else int(obj.get("mo_dau", 0) or 0)
            plan = clean_plan(obj["doan"], infos, max_len)
            plan = lengthen(plan, infos, min_len)
            if not plan:
                raise RuntimeError("AI không chọn được đoạn hợp lệ")
            how = "ai"
            hook = str(obj.get("hook") or "").strip()[:80]
            moments = obj.get("hook_canh") if isinstance(obj.get("hook_canh"), list) else []
            JOB.log(f"   AI đã chọn {len(plan)} đoạn")
        except Stopped:
            raise
        except Exception as e:
            JOB.log(f"   ⚠ Không dùng được AI ({e}) → ghép theo cách đoán")
            baoloi.report("Ghép video bán hàng: AI không chạy, đã ghép theo cách đoán",
                          f"Sản phẩm: {name}\nLý do: {e}", s.get("ten_may", ""), key=f"bh_ai_{e}"[:80])
            plan, how = lengthen(clean_plan(plan_fallback(infos, opener, max_len), infos, max_len), infos, min_len), "doan"
        if how == "ai":  # chỉ lưu kết quả AI, lần sau có AI thì chọn lại
            _write_json(plan_file, {"files": [v.name for v in videos], "mo_dau": opener, "cach": how, "doan": plan,
                                    "hook": hook, "hook_canh": moments})

    lam_moi = bool(s.get("bh_lam_moi", True))
    hook = (str(s.get("bh_chu_mo_dau") or "").strip() or hook) if lam_moi else ""
    plan = build_segments(plan, infos, moments, lam_moi)
    hook_file = None
    if hook:
        hook_file = work / "chu_mo_dau.txt"
        hook_file.write_text(_wrap(hook), encoding="utf-8")
        JOB.log(f"   Chữ mở màn: {hook}")
    for p in plan:
        x = infos[p["video"]]
        JOB.log(f"   ▸ {x['path'].name[:40]}: giây {p['start']:.1f} → {p['end']:.1f}  {p['mo_ta']}")
    out_root.mkdir(parents=True, exist_ok=True)
    dest = out_root / f"{highlight.short_name(name, 40)}_ban_hang{khung.tag({'cat_khung_hinh': s.get('bh_khung_hinh', '9:16'), 'cat_lap_khung': s.get('bh_lap_khung', 'cat_day')})}.mp4"
    _check_stop()
    JOB.current, JOB.current_pct = "Đang dựng video", 0.0
    render(plan, infos, s, dest, hook_file)
    thumb = work / "anh.jpg"
    editor._run([editor.find_bin("ffmpeg"), "-v", "error", "-y", "-ss", "0.5", "-i", str(dest),
                 "-frames:v", "1", "-vf", "scale=-2:480", "-q:v", "4", str(thumb)])
    total = sum(seg_len(p) for p in plan)
    res = {"san_pham": name, "file": str(dest), "thoi_luong": round(total, 1), "cach": how,
           "hook": hook, "doan": [dict(p, ten=infos[p["video"]]["path"].name) for p in plan]}
    _write_json(work / "ket_qua.json", res)
    JOB.log(f"   ✅ {dest.name} ({total:.0f} giây)")
    return res


# ---------------------------------------------------------------- chạy cả loạt

def _worker(items, s, work_root: Path, out_root: Path):
    try:
        for i, (name, vids) in enumerate(items, 1):
            if JOB.stop:
                break
            JOB.log(f"[{i}/{len(items)}] Sản phẩm: {name} ({len(vids)} video)")
            try:
                process_product(name, vids, s, work_root, out_root)
            except Stopped:
                JOB.log("Đã dừng theo yêu cầu.")
                break
            except Exception as e:
                JOB.failed += 1
                JOB.log(f"   LỖI: {e}")
                JOB.errors.append((name, traceback.format_exc()))
            JOB.done += 1
    finally:
        JOB.running, JOB.current, JOB.current_pct = False, "", 0.0
        JOB.log(f"Kết thúc: {JOB.done - JOB.failed} video bán hàng xong, {JOB.failed} lỗi.")
        if JOB.errors:
            name, detail = JOB.errors[0]
            baoloi.report("Lỗi khi ghép video bán hàng", f"Sản phẩm: {name}\n\n{detail[-2500:]}",
                          s.get("ten_may", ""))


def split_even(items: list, size: int) -> list[list]:
    """Chia đều thành các nhóm khoảng `size` phần tử (10 video, nhóm 4 → 5+5, không để nhóm lẻ 2)."""
    n = max(1, len(items) // max(2, size))
    return [items[k * len(items) // n:(k + 1) * len(items) // n] for k in range(n)] if items else []


def _all_videos(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in editor.VIDEO_EXT
                  and not p.name.startswith(".") and ".dang_lam" not in p.name
                  and not any(part.startswith("_") for part in p.relative_to(folder).parts[:-1]))


def channels(folder) -> list[dict]:
    """Các kênh / thư mục đã có video (tính cả video trong thư mục con nhom_xx) để trộn lại."""
    root = Path(folder) if folder else None
    if not root or not root.is_dir():
        return []
    out = []
    for sub in sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))),
                      key=lambda p: p.name.lower()):
        n = len(_all_videos(sub))
        if n >= 2:
            out.append({"name": sub.name, "count": n})
    return out


def start_tron(s: dict, work_root: Path, kenh: str, size: int):
    """Lấy hết video cũ của một kênh, xáo ngẫu nhiên, chia nhóm mới rồi ghép ra các bản mới.
    Video gốc để nguyên chỗ cũ, không phải tải lại."""
    folder = Path(s["bh_thu_muc_vao"]) / Path(kenh).name
    vids = _all_videos(folder) if folder.is_dir() else []
    if len(vids) < 2:
        raise RuntimeError("Kênh này chưa có đủ video (cần ít nhất 2).")
    random.shuffle(vids)
    tag = time.strftime("%d%m%H%M")
    items = [(f"{folder.name[:20]}_tron{tag}_{k:02d}", sorted(g)) for k, g in enumerate(split_even(vids, size), 1)]
    start(s, work_root, items)
    JOB.log(f"Trộn lại {len(vids)} video cũ của {folder.name} thành {len(items)} nhóm mới.")


def start(s: dict, work_root: Path, items: list | None = None):
    with JOB.lock:
        if JOB.running:
            raise RuntimeError("Đang ghép rồi. Chờ xong hoặc bấm Dừng.")
        if items is None:
            items = products(s.get("bh_thu_muc_vao"))
        if s.get("_chi_nhom") and items:  # mục 9 gọi sang: chỉ ghép các nhóm vừa tải
            items = [it for it in items if it[0] in s["_chi_nhom"]]
        if not items:
            raise RuntimeError("Không thấy video nào trong thư mục đã chọn.")
        out_root = Path(s["bh_thu_muc_ra"])
        JOB.reset()
        JOB.running, JOB.total, JOB.output_dir = True, len(items), str(out_root)
    threading.Thread(target=_worker, args=(items, dict(s), work_root, out_root), daemon=True).start()


def stop():
    JOB.stop = True


def results(work_root: Path) -> list[dict]:
    out = []
    for f in sorted(work_root.glob("*/ket_qua.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            d["stem"] = f.parent.name
            out.append(d)
        except (OSError, json.JSONDecodeError):
            pass
    return out
