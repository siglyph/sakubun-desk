@echo off
rem Double-click to start Sakubun Desk. The first run sets everything up.
cd /d "%~dp0"
(
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap.ps1" start
  exit /b
)
