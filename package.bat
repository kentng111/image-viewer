@echo off
rem Build + make release files in dist\release:
rem   ImageViewer-VERSION-win64.zip (+ .sha256)  = app folder + install.bat / uninstall.bat
cd /d "%~dp0"
set "NOPAUSE="
for %%A in (%*) do if /i "%%~A"=="nopause" set "NOPAUSE=1"
call "%~dp0build.bat" nopause || goto :fail
powershell -NoProfile -ExecutionPolicy Bypass -File installer\make_release.ps1 || goto :fail
if not defined NOPAUSE pause
exit /b 0

:fail
echo Package failed.
if not defined NOPAUSE pause
exit /b 1
