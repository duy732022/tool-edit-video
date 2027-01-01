"""Máy chủ web chạy trên máy: phục vụ giao diện và nhận lệnh từ trình duyệt."""
from __future__ import annotations

import json
import time
import os
import shutil
import subprocess
import sys
from pathlib import Path

import traceback

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from fastapi.staticfiles import StaticFiles

from . import banhang, baoloi, taifb, doithu, editor, highlight

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
DIRS = {"nhac": ROOT / "nhac_trend", "logo": ROOT / "logo", "font": ROOT / "phong_chu",
        "doithu": ROOT / "video_doi_thu"}
EXTS = {"nhac": editor.AUDIO_EXT, "logo": editor.IMAGE_EXT, "font": {".ttf", ".otf"},
        "doithu": editor.VIDEO_EXT}
PRESET_DIR = ROOT / "mau_dung"
BH_WORK = ROOT / "_tam_ban_hang"   # mục 8: lưới khung hình, kế hoạch ghép của từng sản phẩm
CUT_WORK = ROOT / "_tam_cat_canh"   # kết quả phân tích từng video dài (để chạy tiếp được)
ANALYSIS_DIR = DIRS["doithu"] / "_phan_tich"
SETTINGS_FILE = ROOT / "cai_dat.json"
WIN_FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
WIN_FONTS = {  # các phông có sẵn trên Windows, gõ được tiếng Việt
    "arialbd.ttf": "Arial đậm",
    "arial.ttf": "Arial",
    "segoeuib.ttf": "Segoe UI đậm",
    "calibrib.ttf": "Calibri đậm",
    "tahomabd.ttf": "Tahoma đậm",
    "verdanab.ttf": "Verdana đậm",
    "timesbd.ttf": "Times New Roman đậm",
}


def font_choices() -> list[dict]:
    items = [{"id": f"win:{f}", "name": n} for f, n in WIN_FONTS.items()
             if (WIN_FONT_DIR / f).is_file()]
    items += [{"id": f"my:{n}", "name": f"{Path(n).stem} (của bạn)"} for n in _names("font")]
    return items


def font_path(font_id: str) -> str:
    kind, _, name = (font_id or "").partition(":")
    name = Path(name).name
    if kind == "win" and name in WIN_FONTS:
        return str(WIN_FONT_DIR / name)
    if kind == "my" and name:
        return str(DIRS["font"] / name)
    return str(WIN_FONT_DIR / "arialbd.ttf")

for d in (*DIRS.values(), ROOT / "video_goc", ROOT / "video_xuat", PRESET_DIR, ANALYSIS_DIR,
          ROOT / "video_dai", ROOT / "video_cat", CUT_WORK, ROOT / "video_san_pham",
          ROOT / "video_ban_hang", BH_WORK):
    d.mkdir(exist_ok=True)

app = FastAPI(title="Tool edit video")
RUN_VERSION = baoloi.version()  # bản code đang chạy thật (version.txt có thể đã đổi sau khi cập nhật)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(Exception)
async def on_crash(request: Request, exc: Exception):
    """Lỗi bất ngờ: báo về Telegram chủ tool, và báo nhẹ nhàng cho người dùng."""
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    baoloi.report(f"Lỗi bất ngờ khi bấm: {request.method} {request.url.path}", tb[-2500:],
                  load_settings().get("ten_may", ""), key=f"{request.url.path}:{exc!r}"[:200])
    return JSONResponse(status_code=500, content={
        "detail": f"Tool gặp lỗi bất ngờ ({exc}). Đã tự báo về cho chủ tool."})


def load_settings() -> dict:
    s = dict(editor.DEFAULTS)
    s["thu_muc_vao"] = str(ROOT / "video_goc")
    s["thu_muc_ra"] = str(ROOT / "video_xuat")
    if SETTINGS_FILE.is_file():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            s.update({k: v for k, v in saved.items() if k in s})
        except (json.JSONDecodeError, OSError):
            pass
    # Mang tool sang máy khác: thư mục cũ không còn thì quay về thư mục mặc định
    if not s["thu_muc_vao"] or not Path(s["thu_muc_vao"]).is_dir():
        s["thu_muc_vao"] = str(ROOT / "video_goc")
    out = Path(s["thu_muc_ra"]) if s["thu_muc_ra"] else None
    if not out or not Path(out.anchor or ".").exists():  # ổ đĩa không có trên máy này
        s["thu_muc_ra"] = str(ROOT / "video_xuat")
    if not s["cat_thu_muc_vao"] or not Path(s["cat_thu_muc_vao"]).is_dir():
        s["cat_thu_muc_vao"] = str(ROOT / "video_dai")
    out = Path(s["cat_thu_muc_ra"]) if s["cat_thu_muc_ra"] else None
    if not out or not Path(out.anchor or ".").exists():
        s["cat_thu_muc_ra"] = str(ROOT / "video_cat")
    if not s["bh_thu_muc_vao"] or not Path(s["bh_thu_muc_vao"]).is_dir():
        s["bh_thu_muc_vao"] = str(ROOT / "video_san_pham")
    out = Path(s["bh_thu_muc_ra"]) if s["bh_thu_muc_ra"] else None
    if not out or not Path(out.anchor or ".").exists():
        s["bh_thu_muc_ra"] = str(ROOT / "video_ban_hang")
    return s


def save_settings(new: dict) -> dict:
    s = load_settings()
    for k, v in new.items():
        if k in s:
            s[k] = v
    SETTINGS_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return s


def _kind_dir(kind: str) -> Path:
    if kind not in DIRS:
        raise HTTPException(404, "Không có mục này")
    return DIRS[kind]


def _safe_file(kind: str, name: str) -> Path:
    folder = _kind_dir(kind)
    p = (folder / Path(name).name).resolve()
    if p.parent != folder.resolve() or not p.is_file():
        raise HTTPException(404, "Không thấy tệp")
    return p


def _names(kind: str) -> list[str]:
    return [p.name for p in editor.list_files(DIRS[kind], EXTS[kind])]


NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}


@app.middleware("http")
async def _no_cache_static(request, call_next):
    """Trình duyệt luôn lấy giao diện mới nhất, không dùng bản cũ đã lưu sau khi tool cập nhật."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers.update(NO_CACHE)
    return resp


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)


@app.get("/api/state")
def state():
    try:
        enc = editor.pick_encoder()
    except RuntimeError as e:
        enc = f"lỗi: {e}"
    return {"settings": load_settings(), "nhac": _names("nhac"), "logo": _names("logo"),
            "fonts": font_choices(), "doithu": _names("doithu"),
            "presets": doithu.list_presets(PRESET_DIR), "encoder": enc,
            "version": baoloi.version(), "hostname": baoloi.machine()}


@app.get("/api/tong-quan")
def tong_quan():
    """Số liệu cho trang Tổng quan."""
    s = load_settings()
    ex = editor.VIDEO_EXT

    def vids(folder):
        try:
            return editor.list_files(folder, ex, skip_output=False) if folder and Path(folder).is_dir() else []
        except OSError:
            return []

    goc, xuat = vids(s["thu_muc_vao"]), vids(s["thu_muc_ra"])
    cat = [f for f in Path(s["cat_thu_muc_ra"]).rglob("*.mp4")] if Path(s["cat_thu_muc_ra"]).is_dir() else []
    bh = vids(s["bh_thu_muc_ra"])
    dai = vids(s["cat_thu_muc_vao"])
    sp = banhang.products(s["bh_thu_muc_vao"])
    today = time.strftime("%Y-%m-%d")

    def hom_nay(fs):
        return sum(1 for f in fs if time.strftime("%Y-%m-%d", time.localtime(f.stat().st_mtime)) == today)

    stats = [
        {"ten": "Video gốc chờ dựng", "so": len(goc), "phu": "trong thư mục video gốc", "trang": "video"},
        {"ten": "Video đã xuất", "so": len(xuat), "phu": f"hôm nay: {hom_nay(xuat)}", "trang": "video"},
        {"ten": "Cảnh hay đã cắt", "so": len(cat), "phu": f"từ {len(dai)} video dài · hôm nay: {hom_nay(cat)}", "trang": "cat"},
        {"ten": "Video bán hàng", "so": len(bh), "phu": f"{len(sp)} sản phẩm đang chờ", "trang": "banhang"},
    ]
    jobs = []
    for ten, job, trang in (("Dựng video hàng loạt", editor.JOB, "video"), ("Cắt cảnh hay", highlight.JOB, "cat"),
                            ("Ghép video bán hàng", banhang.JOB, "banhang"),
                            ("Tải video Facebook", taifb.JOB, "banhang")):
        snap = job.snapshot()
        jobs.append({"ten": ten, "trang": trang, **{k: snap.get(k) for k in ("running", "done", "total", "failed", "current")}})
    recent = []
    for loai, fs, folder in (("Đã xuất", xuat, None), ("Cảnh cắt", cat, None), ("Bán hàng", bh, None)):
        for f in fs:
            try:
                recent.append((f.stat().st_mtime, loai, f))
            except OSError:
                pass
    recent.sort(reverse=True)
    if highlight._claude_bin():
        ai = "🤖 AI: dùng Claude cài trên máy này" + (" (có khoá API dự phòng)" if highlight.ai_key() else "")
    elif highlight.ai_key():
        ai = "🤖 AI: dùng khoá API"
    else:
        ai = "⚠ Máy này chưa có AI: cắt cảnh và ghép bán hàng sẽ chạy kiểu đoán. Nhập khoá API ở mục Cắt cảnh hay."
    return {"stats": stats, "jobs": jobs, "ai": ai,
            "recent": [{"ten": f.name, "loai": loai, "thu_muc": str(f.parent),
                        "luc": time.strftime("%H:%M %d/%m", time.localtime(m))} for m, loai, f in recent[:10]]}


# ---------------------------------------------------------------- mục 7: cắt cảnh hay

@app.post("/api/cut/run")
def cut_run(payload: dict = Body(...)):
    s = save_settings(payload.get("settings", {}))
    try:
        highlight.start(s, CUT_WORK)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/cut/stop")
def cut_stop():
    highlight.stop()
    return {"ok": True}


@app.get("/api/cut/progress")
def cut_progress():
    return highlight.JOB.snapshot()


@app.get("/api/cut/results")
def cut_results():
    return highlight.results(CUT_WORK)


@app.get("/api/cut/check")
def cut_check():
    return {"claude": bool(highlight._claude_bin()), "nguon": highlight.ai_source(),
            "co_khoa": bool(highlight.ai_key())}


@app.get("/cut-thumb/{stem}/{file}")
def cut_thumb(stem: str, file: str):
    p = (CUT_WORK / Path(stem).name / Path(file).name).resolve()
    if not p.is_file() or CUT_WORK.resolve() not in p.parents:
        raise HTTPException(404, "Không thấy ảnh")
    return FileResponse(p)


@app.get("/cut-clip/{stem}/{file}")
def cut_clip(stem: str, file: str):
    """Phát thử đoạn đã cắt ngay trên trình duyệt."""
    res = CUT_WORK / Path(stem).name / "ket_qua.json"
    if not res.is_file():
        raise HTTPException(404, "Không thấy kết quả")
    folder = Path(json.loads(res.read_text(encoding="utf-8"))["thu_muc_ra"])
    p = folder / Path(file).name
    if not p.is_file():
        raise HTTPException(404, "Không thấy đoạn video")
    return FileResponse(p, media_type="video/mp4")


# ---------------------------------------------------------------- mục 8: ghép video bán hàng

@app.post("/api/bh/run")
def bh_run(payload: dict = Body(...)):
    s = save_settings(payload.get("settings", {}))
    try:
        banhang.start(s, BH_WORK)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/bh/stop")
def bh_stop():
    banhang.stop()
    return {"ok": True}


@app.get("/api/bh/progress")
def bh_progress():
    return banhang.JOB.snapshot()


@app.get("/api/bh/results")
def bh_results():
    return banhang.results(BH_WORK)


@app.post("/api/bh/scan")
def bh_scan(payload: dict = Body(...)):
    items = banhang.products(payload.get("folder"))
    return {"exists": bool(payload.get("folder")) and Path(payload.get("folder")).is_dir(),
            "products": [{"name": n, "count": len(v)} for n, v in items]}


@app.post("/api/bh/kenh")
def bh_kenh(payload: dict = Body(...)):
    return banhang.channels(payload.get("folder"))


@app.post("/api/bh/tron")
def bh_tron(payload: dict = Body(...)):
    s = save_settings(payload.get("settings", {}))
    try:
        banhang.start_tron(s, BH_WORK, str(payload.get("kenh", "")), int(payload.get("size") or 4))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/bh-thumb/{stem}")
def bh_thumb(stem: str):
    p = (BH_WORK / Path(stem).name / "anh.jpg").resolve()
    if not p.is_file() or BH_WORK.resolve() not in p.parents:
        raise HTTPException(404, "Không thấy ảnh")
    return FileResponse(p)


@app.get("/bh-video/{stem}")
def bh_video(stem: str):
    res = BH_WORK / Path(stem).name / "ket_qua.json"
    if not res.is_file():
        raise HTTPException(404, "Không thấy kết quả")
    p = Path(json.loads(res.read_text(encoding="utf-8"))["file"])
    if not p.is_file():
        raise HTTPException(404, "Không thấy video")
    return FileResponse(p, media_type="video/mp4")


# ---------------------------------------------------------------- mục 9: tải video Facebook

@app.post("/api/tai/run")
def tai_run(payload: dict = Body(...)):
    s = save_settings(payload.get("settings", {}))
    try:
        taifb.start(s, BH_WORK)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/tai/stop")
def tai_stop():
    taifb.stop()
    return {"ok": True}


@app.get("/api/tai/progress")
def tai_progress():
    return taifb.JOB.snapshot()


# ---------------------------------------------------------------- báo lỗi & kết nối

def _conn_info() -> dict:
    c = baoloi.load_conf()
    return {"has_token": bool(c.get("telegram_token")), "has_chat": bool(c.get("telegram_chat_id")),
            "github_repo": c.get("github_repo", ""), "version": baoloi.version(),
            "has_ai_key": bool(c.get("anthropic_api_key")), "ban_dang_chay": RUN_VERSION}


@app.get("/api/connect")
def connect_info():
    return _conn_info()


@app.post("/api/connect")
def connect_save(payload: dict = Body(...)):
    new = {}
    token = str(payload.get("telegram_token") or "").strip()
    if token:
        new.update(telegram_token=token, telegram_chat_id="")
    if "anthropic_api_key" in payload:
        new["anthropic_api_key"] = str(payload["anthropic_api_key"] or "").strip()
    if "github_repo" in payload:
        repo = str(payload["github_repo"] or "").strip().strip("/")
        repo = repo.replace("https://github.com/", "").removesuffix(".git")
        new["github_repo"] = repo
    if new:
        baoloi.save_conf(new)
    return _conn_info()


@app.post("/api/connect/test")
def connect_test():
    try:
        if not baoloi.load_conf().get("telegram_chat_id"):
            baoloi.find_chat_id()
    except Exception as e:
        raise HTTPException(400, f"Chưa kết nối được Telegram: {e}")
    s = load_settings()
    ok = baoloi.send(f"✅ Tool Edit Video đã kết nối!\nMáy: {baoloi.machine(s.get('ten_may'))}\n"
                     f"Phiên bản: {baoloi.version()}\nTừ giờ máy này có lỗi sẽ tự báo về đây.")
    if not ok:
        raise HTTPException(400, "Gửi tin thử không được. Kiểm tra lại mã bot hoặc mạng.")
    return _conn_info()


@app.post("/api/report")
def manual_report(payload: dict = Body(...)):
    c = baoloi.load_conf()
    if not c.get("telegram_token") or not c.get("telegram_chat_id"):
        raise HTTPException(400, "Máy này chưa được nối với Telegram của chủ tool.")
    s = load_settings()
    note = str(payload.get("note") or "").strip() or "(không ghi chú)"
    logs = "\n".join(editor.JOB.logs[-20:]) or "(chưa chạy lần nào)"
    ok = baoloi.send(f"📩 NGƯỜI DÙNG BÁO LỖI\nMáy: {baoloi.machine(s.get('ten_may'))}\n"
                     f"Phiên bản: {baoloi.version()}\n────────────\nGhi chú: {note}\n\n"
                     f"Nhật ký gần nhất:\n{logs}\n\nCài đặt: {editor.settings_summary(s)}\n"
                     f"Xuất bằng: {editor._encoder}\n────────────\n"
                     f"👉 Chép toàn bộ tin này gửi cho Claude để sửa.")
    if not ok:
        raise HTTPException(400, "Gửi không được. Kiểm tra mạng rồi thử lại.")
    return {"ok": True}


# ---------------------------------------------------------------- mục 6: đối thủ & mẫu

@app.post("/api/analyze")
def analyze(payload: dict = Body(...)):
    video = _safe_file("doithu", payload.get("name", ""))
    try:
        return doithu.analyze(video, ANALYSIS_DIR)
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/analysis/{name}")
def get_analysis(name: str):
    return doithu.load_analysis(ANALYSIS_DIR, Path(Path(name).name).stem) or {}


@app.get("/analysis/{stem}/{file}")
def analysis_file(stem: str, file: str):
    p = (ANALYSIS_DIR / Path(stem).name / Path(file).name).resolve()
    if not p.is_file() or ANALYSIS_DIR.resolve() not in p.parents:
        raise HTTPException(404, "Không thấy tệp")
    return FileResponse(p)


@app.post("/api/presets/save")
def preset_save(payload: dict = Body(...)):
    try:
        doithu.save_preset(PRESET_DIR, str(payload.get("name", "")), load_settings())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"presets": doithu.list_presets(PRESET_DIR)}


@app.post("/api/presets/load")
def preset_load(payload: dict = Body(...)):
    try:
        data = doithu.read_preset(PRESET_DIR, str(payload.get("name", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return save_settings(data)


@app.post("/api/presets/delete")
def preset_delete(payload: dict = Body(...)):
    f = doithu._preset_file(PRESET_DIR, str(payload.get("name", "")))
    if f.is_file():
        trash = PRESET_DIR / "_da_xoa"
        trash.mkdir(exist_ok=True)
        os.replace(f, trash / f.name)
    return {"presets": doithu.list_presets(PRESET_DIR)}


@app.post("/api/settings")
def set_settings(payload: dict = Body(...)):
    return save_settings(payload)


@app.post("/api/upload/{kind}")
async def upload(kind: str, files: list[UploadFile] = File(...)):
    folder = _kind_dir(kind)
    saved, rejected = [], []
    for f in files:
        name = Path(f.filename or "").name
        if not name or Path(name).suffix.lower() not in EXTS[kind]:
            rejected.append(name)
            continue
        with open(folder / name, "wb") as out:
            shutil.copyfileobj(f.file, out)
        saved.append(name)
    return {"saved": saved, "rejected": rejected, "files": _names(kind), "fonts": font_choices()}


@app.delete("/api/file/{kind}/{name}")
def remove(kind: str, name: str):
    """Không xoá hẳn: chuyển vào thư mục _da_xoa để lấy lại được."""
    p = _safe_file(kind, name)
    trash = p.parent / "_da_xoa"
    trash.mkdir(exist_ok=True)
    os.replace(p, trash / p.name)
    return {"files": _names(kind)}


@app.get("/font-file")
def get_font(id: str):
    p = Path(font_path(id))
    if not p.is_file():
        raise HTTPException(404, "Không thấy phông")
    return FileResponse(p)


@app.get("/files/{kind}/{name}")
def get_file(kind: str, name: str):
    return FileResponse(_safe_file(kind, name))


PICK_CODE = (
    "import sys, tkinter as t, tkinter.filedialog as f\n"
    "sys.stdout.reconfigure(encoding='utf-8')\n"
    "r = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
    "p = f.askdirectory(initialdir=sys.argv[1] or None, title='Chọn thư mục', parent=r)\n"
    "print(p or '')\n"
)


@app.post("/api/pick-folder")
def pick_folder(payload: dict = Body(default={})):
    start = payload.get("start") or ""
    if start and not Path(start).is_dir():
        start = ""
    res = subprocess.run([sys.executable, "-c", PICK_CODE, start], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=900)
    path = res.stdout.strip()
    return {"path": str(Path(path)) if path else ""}


@app.post("/api/scan")
def scan(payload: dict = Body(...)):
    videos = editor.list_files(payload.get("folder"), editor.VIDEO_EXT, skip_output=True)
    return {"count": len(videos), "names": [v.name for v in videos[:300]],
            "exists": bool(payload.get("folder")) and Path(payload["folder"]).is_dir()}


@app.post("/api/run")
def run(payload: dict = Body(...)):
    s = save_settings(payload.get("settings", {}))
    s["_font_path"] = font_path(s.get("phong_chu", ""))
    try:
        editor.start_job(s, DIRS["nhac"], DIRS["logo"], bool(payload.get("thu")))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/stop")
def stop():
    editor.stop_job()
    return {"ok": True}


@app.get("/api/progress")
def progress():
    return editor.JOB.snapshot()


@app.post("/api/open")
def open_folder(payload: dict = Body(...)):
    key = payload.get("which")
    path = DIRS.get(key) or Path(payload.get("path") or "")
    if not str(path) or not Path(path).is_dir():
        raise HTTPException(400, "Thư mục không tồn tại")
    os.startfile(str(path))  # noqa: S606 — mở bằng File Explorer
    return {"ok": True}
