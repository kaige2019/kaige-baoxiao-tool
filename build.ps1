param(
    [string]$Version = ""
)

# 凯哥报销小工具 · 一键打包
# 用法：  .\build.ps1                使用 app.py 里的 VERSION
#         .\build.ps1 -Version 2.0.1 先用新版本号改写并打包

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$appPy = Join-Path $PSScriptRoot 'app.py'
$text = Get-Content -LiteralPath $appPy -Raw -Encoding UTF8
$current = [regex]::Match($text, 'VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $current) { throw 'app.py 里没有找到 VERSION' }

if ($Version -and $Version -ne $current) {
    $text = $text -replace 'VERSION\s*=\s*"[^"]+"', "VERSION = `"$Version`""
    Set-Content -LiteralPath $appPy -Value $text -Encoding UTF8 -NoNewline
    $current = $Version
    Write-Output "版本号已更新为 $current"
}

python -m PyInstaller --noconfirm --onefile --noconsole --name "凯哥报销小工具" `
    --icon "assets\app.ico" `
    --add-data "ui.html;." --add-data "assets;assets" `
    --collect-all webview --collect-all pythonnet --collect-all clr_loader `
    --hidden-import pypdfium2 --hidden-import pypdfium2_raw `
    --collect-binaries pypdfium2_raw --collect-submodules pypdfium2 --collect-submodules pypdfium2_raw `
    app.py | Select-Object -Last 2

$exe = Join-Path $PSScriptRoot 'dist\凯哥报销小工具.exe'
if (-not (Test-Path $exe)) { throw '打包失败，未生成 exe' }

$releaseDir = Join-Path $PSScriptRoot 'release'
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$target = Join-Path $releaseDir ("凯哥报销小工具_v{0}.exe" -f $current)
Copy-Item -LiteralPath $exe -Destination $target -Force

$hash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLower()
$size = (Get-Item -LiteralPath $target).Length

# 生成升级清单（URL 指向 GitHub Release 资产，上传后即可用）
$manifest = @{
    version = $current
    url     = "https://github.com/kaige2019/kaige-baoxiao-tool/releases/download/v$current/凯哥报销小工具.exe"
    size    = $size
    sha256  = $hash
    notes   = (Get-Date -Format 'yyyy-MM-dd') + ' 版本更新'
    page    = "https://github.com/kaige2019/kaige-baoxiao-tool/releases/latest"
}
$manifestJson = $manifest | ConvertTo-Json -Depth 4
$manifestJson | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'version.json') -Encoding UTF8 -NoNewline

Write-Output ''
Write-Output ("版本:   v{0}" -f $current)
Write-Output ("产物:   {0}" -f $target)
Write-Output ("大小:   {0:N1} MB" -f ($size / 1MB))
Write-Output ("SHA256: {0}" -f $hash)
Write-Output ''
Write-Output '下一步：把 release 里的 exe 上传到 GitHub Release，并提交 version.json。'
