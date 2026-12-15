# Build release files from dist\ImageViewer (called by package.bat). ASCII only.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$null = (Get-Content "$root\imgviewer\__init__.py" -Raw -Encoding UTF8) -match '__version__\s*=\s*"([^"]+)"'
$ver = $Matches[1]
if (!(Test-Path "$root\dist\ImageViewer\ImageViewer.exe")) { throw "dist\ImageViewer\ImageViewer.exe not found. Run build.bat first." }
$rel = "$root\dist\release"
$stage = "$rel\_stage\ImageViewer-$ver"
Remove-Item "$rel\_stage" -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item "$root\dist\ImageViewer" "$stage\ImageViewer" -Recurse
foreach ($f in "install.bat","install.ps1","uninstall.bat","INSTALL.txt") { Copy-Item "$root\installer\$f" $stage }
$zip = "$rel\ImageViewer-$ver-win64.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path $stage -DestinationPath $zip
Remove-Item "$rel\_stage" -Recurse -Force
Write-Host "Created: $zip"
(Get-FileHash $zip -Algorithm SHA256).Hash.ToLower() | Set-Content "$zip.sha256" -Encoding ascii   # checked by the auto updater
Write-Host "Created: $zip.sha256"
