@echo off
rem Image Viewer installer (per-user, no admin needed). Run from the unzipped folder.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
