# Build JavFlow.exe and a ready-to-run folder (dist\JavFlow-<version>-windows-x64) plus zip.
# Usage: powershell -ExecutionPolicy Bypass -File .\build.ps1

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$version = (Select-String -Path 'javflow\__init__.py' -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$packageName = "JavFlow-$version-windows-x64"
$packageDir = Join-Path 'dist' $packageName
$zipPath = Join-Path 'dist' "$packageName.zip"

Write-Host "Building JavFlow $version"

$python = (Get-Command python).Source
$icon = Join-Path $PSScriptRoot 'assets\icon.ico'
$versionFile = Join-Path $PSScriptRoot 'assets\version_info.txt'
& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name JavFlow `
    --icon $icon `
    --version-file $versionFile `
    --paths . `
    --distpath dist `
    --workpath build `
    --specpath build `
    javflow\__main__.py

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

$exe = Join-Path 'dist' 'JavFlow.exe'
if (-not (Test-Path $exe)) { throw "Missing $exe" }

# ---- ready-to-run package -------------------------------------------------
if (Test-Path $packageDir) { Remove-Item $packageDir -Recurse -Force }
New-Item -ItemType Directory -Path $packageDir | Out-Null
Copy-Item $exe (Join-Path $packageDir 'JavFlow.exe')
Copy-Item 'config.example.toml' $packageDir
Copy-Item 'README.md' $packageDir
Copy-Item 'LICENSE' $packageDir
New-Item -ItemType Directory -Path (Join-Path $packageDir '待处理') | Out-Null
New-Item -ItemType Directory -Path (Join-Path $packageDir '媒体库') | Out-Null
New-Item -ItemType Directory -Path (Join-Path $packageDir 'Avatar') | Out-Null

$config = @"
# JavFlow 配置：首次运行请按需修改（路径相对于本文件所在目录）
[paths]
input_dir = '.\待处理'
library_dir = '.\媒体库'

[network]
proxy = ''
timeout = 20
retries = 2
interval = 1.2

[scraper]
sites = ["javdb", "jav321"]
min_size_mb = 100

[translate]
engine = "google"
target = "zh-CN"

[organize]
folder_pattern = '{actress}\[{num}] {title}'
max_title = 80
crop_bias = 0.45

[emby]
host = ''
api_key = ''

[avatars]
local_dir = "Avatar"
cache_dir = ".cache/avatars"

[pipeline]
steps = ["files", "scrape"]
"@
[System.IO.File]::WriteAllText((Join-Path $packageDir 'config.toml'), $config, (New-Object System.Text.UTF8Encoding($false)))

$readme = @"
JavFlow $version - 使用说明
==========================

1. 双击 JavFlow.exe 即可运行（无需安装 Python）。
2. 首次运行只会盘点本地影片并尝试刮削归档：把影片放进「待处理」目录，
   整理后的影片、封面与 NFO 会进入「媒体库」目录。
3. 如需 Emby 媒体库刷新与演员头像补全，请编辑同目录的 config.toml：
   - emby.host / emby.api_key 填 Emby 地址与 API 密钥
   - pipeline.steps 改为 ["files", "scrape", "refresh", "avatars"]
   - 需要代理时填写 network.proxy（如 http://127.0.0.1:7890）
4. 详细配置说明见 README.md；每次运行的日志在 logs\ 目录。
"@
[System.IO.File]::WriteAllText((Join-Path $packageDir '使用说明.txt'), $readme, (New-Object System.Text.UTF8Encoding($true)))

# ---- zip ------------------------------------------------------------------
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Compress-Archive -Path (Join-Path $packageDir '*') -DestinationPath $zipPath -Force

Write-Host ""
Write-Host "Single exe : $exe"
Write-Host "Package    : $packageDir"
Write-Host "Zip        : $zipPath"
& $exe --version
