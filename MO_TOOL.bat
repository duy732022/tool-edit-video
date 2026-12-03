@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Tool Edit Video

rem ===== 1. Kiem tra Python, chua co thi tu cai =====
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
  echo May nay chua co Python. Dang tu cai Python 3.12, vui long cho...
  echo Neu Windows hoi quyen, hay bam YES.
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo ==========================================================
  echo  Da cai xong Python. Hay DONG cua so nay,
  echo  roi bam dup MO_TOOL.bat them mot lan nua.
  echo ==========================================================
  pause
  exit /b
)

rem ===== 2. Kiem tra FFmpeg, chua co thi tu cai =====
where ffmpeg >nul 2>&1
if errorlevel 1 if not exist "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*" (
  echo May nay chua co FFmpeg. Dang tu cai, vui long cho...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
)

rem ===== 3. Moi truong rieng cua tool (bi hong thi tao lai) =====
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import fastapi, uvicorn, multipart" >nul 2>&1 || rmdir /s /q ".venv"
)
if not exist ".venv\Scripts\python.exe" (
  echo Lan dau mo tool tren may nay: dang chuan bi, vui long cho 1-2 phut...
  %PY% -m venv .venv
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
)

rem ===== 4. Tu cap nhat ban moi tu chu tool (neu da cai) =====
".venv\Scripts\python.exe" capnhat.py

".venv\Scripts\python.exe" run.py
if errorlevel 1 pause
