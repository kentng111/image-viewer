@echo off
rem Image Viewer launcher: double-click, or drop a folder onto this file.
rem Console window is hidden (pythonw). Use run_debug.bat to see errors.
setlocal
cd /d "%~dp0"

set "PY=py -3"
where py >nul 2>nul || set "PY=python"
%PY% --version >nul 2>nul || (
  echo Python 3 was not found. Install it from https://www.python.org/ and retry.
  pause & exit /b 1
)

rem First run (or missing libs): install requirements
%PY% -c "import PySide6, PIL, pillow_heif, piexif, pypdf" >nul 2>nul || (
  echo Installing required libraries, please wait...
  %PY% -m pip install -r requirements.txt || (echo Install failed. & pause & exit /b 1)
)

where pyw >nul 2>nul && (start "" pyw -3 main.py %* & exit /b 0)
where pythonw >nul 2>nul && (start "" pythonw main.py %* & exit /b 0)
%PY% main.py %*
