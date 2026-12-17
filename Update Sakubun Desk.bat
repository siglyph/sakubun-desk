@echo off
rem Double-click to download the newest version of Sakubun Desk.
rem Everything runs inside one parenthesized block, which cmd reads in full before running,
rem so the update can safely replace this file.
cd /d "%~dp0"
(
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap.ps1" update
  exit /b
)
