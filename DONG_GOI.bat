@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Dong goi Tool Edit Video
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0dong_goi.ps1"
start "" "%~dp0xuat_ban"
pause
