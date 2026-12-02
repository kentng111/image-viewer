@echo off
rem Creates an "Image Viewer" shortcut on the Desktop (with icon).
cd /d "%~dp0"
python make_icon.py >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Image Viewer.lnk'); $s.TargetPath='%~dp0ImageViewer.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0assets\app.ico'; $s.WindowStyle=7; $s.Save()"
echo Shortcut created on the Desktop.
pause
