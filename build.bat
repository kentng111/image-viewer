@echo off
rem Builds ImageViewer.exe with PyInstaller.
rem   build.bat          -> dist\ImageViewer\ImageViewer.exe  (folder, fast start)
rem   build.bat onefile  -> dist\ImageViewer.exe             (single file)
rem   add "nopause" to skip the final pause (e.g. build.bat onefile nopause)
setlocal
cd /d "%~dp0"

set "ONEFILE="
set "NOPAUSE="
for %%A in (%*) do (
  if /i "%%~A"=="onefile" set "ONEFILE=1"
  if /i "%%~A"=="nopause" set "NOPAUSE=1"
)

set "PY=py -3"
where py >nul 2>nul || set "PY=python"
%PY% --version >nul 2>nul || (
  echo Python 3 was not found. Install it from https://www.python.org/ and retry.
  goto :fail
)

echo [1/4] Checking libraries...
%PY% -c "import PySide6, PIL, pillow_heif, piexif, pypdf" >nul 2>nul || (
  %PY% -m pip install -r requirements.txt || goto :fail
)
%PY% -c "import PyInstaller" >nul 2>nul || (
  %PY% -m pip install "pyinstaller>=6.0" || goto :fail
)

echo [2/4] Creating icon...
%PY% make_icon.py >nul || goto :fail
%PY% tools\make_version_info.py >nul || goto :fail

echo [3/4] Building (this takes a few minutes)...
if exist "build\ImageViewer" rmdir /s /q "build\ImageViewer"
if defined ONEFILE (
  if exist "dist\ImageViewer.exe" del /q "dist\ImageViewer.exe"
) else (
  if exist "dist\ImageViewer" rmdir /s /q "dist\ImageViewer"
)
%PY% -m PyInstaller --noconfirm --clean --log-level WARN ImageViewer.spec || goto :fail

echo [4/4] Done.
if defined ONEFILE (
  set "OUT=%~dp0dist\ImageViewer.exe"
) else (
  set "OUT=%~dp0dist\ImageViewer\ImageViewer.exe"
)
if not exist "%OUT%" goto :fail
echo.
echo   %OUT%
echo.
if not defined ONEFILE echo   Copy the whole "dist\ImageViewer" folder when moving the app.
if not defined NOPAUSE pause
exit /b 0

:fail
echo.
echo Build failed.
if not defined NOPAUSE pause
exit /b 1
