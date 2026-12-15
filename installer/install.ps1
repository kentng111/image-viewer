# Image Viewer simple installer (current user only, no admin needed). ASCII only.
#   install / update : install.bat    (overwrites; settings in %APPDATA%\ImageViewerApp are kept)
#   uninstall        : uninstall.bat  (settings kept; add -RemoveSettings to delete them too)
param([switch]$Uninstall, [switch]$RemoveSettings)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:LOCALAPPDATA "Programs\ImageViewer"
$lnk  = Join-Path ([Environment]::GetFolderPath("Programs")) "Image Viewer.lnk"

function Stop-App {
  Get-Process ImageViewer -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dest\*" } | ForEach-Object {
    Write-Host "Closing the running Image Viewer..."
    $_.CloseMainWindow() | Out-Null; Start-Sleep 2
    if (!$_.HasExited) { $_.Kill(); Start-Sleep 1 }
  }
}

if ($Uninstall) {
  Stop-App
  if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
  if (Test-Path $lnk) { Remove-Item $lnk -Force }
  if ($RemoveSettings) {
    Remove-Item (Join-Path $env:APPDATA "ImageViewerApp") -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item "HKCU:\Software\ImageViewerApp" -Recurse -ErrorAction SilentlyContinue
  }
  Write-Host "Uninstalled."
  exit 0
}

$src = Join-Path $here "ImageViewer"
if (!(Test-Path (Join-Path $src "ImageViewer.exe"))) {
  throw "ImageViewer folder not found. Run this from the unzipped folder."
}
$new = (Get-Item (Join-Path $src "ImageViewer.exe")).VersionInfo.ProductVersion
$old = $null
if (Test-Path "$dest\ImageViewer.exe") { $old = (Get-Item "$dest\ImageViewer.exe").VersionInfo.ProductVersion }
Stop-App
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }   # replace whole folder so no old files remain
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item "$src\*" $dest -Recurse -Force
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = "$dest\ImageViewer.exe"; $s.WorkingDirectory = $dest; $s.Save()
if ($old) { Write-Host "Updated: $old -> $new" } else { Write-Host "Installed: $new" }
Write-Host "Location: $dest"
Write-Host "Added 'Image Viewer' to the Start menu."
Write-Host "Later updates: Help > Check for updates in the app."
