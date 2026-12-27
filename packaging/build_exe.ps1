# Build the portable PoniaMDM folder for Windows. Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1
# Output:
#   dist\PoniaMDM\PoniaMDM.exe   run it from the folder (settings are saved next to the exe)
#   dist\PoniaMDM-portable.zip   the same folder, zipped for download
# Needs: Python 3.12 (python.org), Node.js 20+ (skipped when frontend\dist already exists).
#
# Arcade check (L0-L3) parts, copied into _internal next to the program when given:
#   -DatDir    folder made by packaging\build_pack.py (poniaident.pidb, .pidx, tables, licenses)
#   -CoresDir  folder with the libretro cores (fbneo_libretro.dll, mame2003_plus_libretro.dll, ...)
#   -Runner    ponia-l3run.exe built from runner\ (make windows)
# poniaident.exe is downloaded from the PoniaIdent release pinned below and checked against its hash.
param([string]$DatDir = "", [string]$CoresDir = "", [string]$Runner = "")
$IdentVersion = "1.0.0-rc9"
$IdentSha256 = "dbba44c9e564af93635797f7f8a9eb8f027ae0b6da4fe9c1679ad1a450c61041"
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot\.."
Set-Location $root
if (-not (Test-Path "frontend\dist\index.html")) {
    Push-Location frontend; npm ci; npm run build; Pop-Location
}
python -m pip install -r requirements.txt

# stamp the release date shown in Help > About, and put it back afterwards
$info = "backend\ponia_mdm\buildinfo.py"
$original = Get-Content $info -Raw
$date = Get-Date -Format "yyyy/MM/dd"
$original -replace 'RELEASE = ".*"', "RELEASE = `"$date`"" | Set-Content $info -NoNewline -Encoding utf8
try {
    python -m PyInstaller --noconfirm --clean --windowed --onedir --name PoniaMDM `
        --paths backend `
        --icon packaging\ponia.ico --add-data "packaging\ponia.ico;." `
        --add-data "frontend\dist;frontend_dist" `
        --add-data "backend\ponia_mdm\zh_overrides.json;ponia_mdm" `
        --collect-data opencc `
        --collect-submodules webview `
        --hidden-import uvicorn.logging --hidden-import uvicorn.loops.auto `
        --hidden-import uvicorn.protocols.http.auto --hidden-import uvicorn.lifespan.on `
        backend\run_app.py
} finally {
    Set-Content $info $original -NoNewline -Encoding utf8
}

# the license texts travel with the program; the exe folder itself holds only the exe and _internal
Copy-Item LICENSE.md, NOTICE.md "dist\PoniaMDM\_internal" -Force

# arcade check parts: copied after PyInstaller so it never scans the cores for dependencies
$internal = Join-Path $root "dist\PoniaMDM\_internal"
$identDir = Join-Path $internal "poniaident"
New-Item -ItemType Directory -Force $identDir | Out-Null
New-Item -ItemType Directory -Force (Join-Path $root "build") | Out-Null
$cache = Join-Path $root "build\poniaident-$IdentVersion-windows-x64.zip"
if (-not (Test-Path $cache)) {
    $url = "https://github.com/ponia2026/PoniaIdent/releases/download/v$IdentVersion/poniaident-$IdentVersion-windows-x64.zip"
    Invoke-WebRequest -Uri $url -OutFile $cache -UseBasicParsing
}
if ((Get-FileHash $cache -Algorithm SHA256).Hash.ToLower() -ne $IdentSha256) {
    Remove-Item $cache
    throw "poniaident download does not match the pinned hash"
}
$unpack = Join-Path $root "build\poniaident-unpack"
Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive $cache $unpack
$identSrc = Get-ChildItem $unpack -Directory | Select-Object -First 1
Copy-Item (Join-Path $identSrc.FullName "*") $identDir -Recurse -Force
if ($DatDir) {
    Copy-Item $DatDir (Join-Path $identDir "dat") -Recurse -Force
} else {
    Write-Warning "no -DatDir: the arcade check has no data and stays off"
}
if ($CoresDir) {
    Copy-Item $CoresDir (Join-Path $internal "cores") -Recurse -Force
} else {
    Write-Warning "no -CoresDir: real runs (L3) are off"
}
if ($Runner) {
    New-Item -ItemType Directory -Force (Join-Path $internal "runner") | Out-Null
    Copy-Item $Runner (Join-Path $internal "runner\ponia-l3run.exe") -Force
} else {
    Write-Warning "no -Runner: real runs (L3) are off"
}
# antivirus software may hold a freshly written dll for a moment, so retry the zip a few times
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = Join-Path $root "dist\PoniaMDM-portable.zip"
for ($i = 1; $i -le 6; $i++) {
    Remove-Item $zip -ErrorAction SilentlyContinue
    try {
        [System.IO.Compression.ZipFile]::CreateFromDirectory((Join-Path $root "dist\PoniaMDM"), $zip,
            [System.IO.Compression.CompressionLevel]::Optimal, $true)
        break
    } catch {
        if ($i -eq 6) { throw }
        Start-Sleep -Seconds 5
    }
}
Write-Host "Done: dist\PoniaMDM\PoniaMDM.exe and dist\PoniaMDM-portable.zip"
