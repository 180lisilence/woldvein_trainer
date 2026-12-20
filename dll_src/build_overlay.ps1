# build_overlay.ps1 - 编译 woldvein_overlay.dll（游戏内 Overlay 框架）
#
# 用法：
#   pwsh -File dll_src\build_overlay.ps1
#
# 产物：dist\woldvein_overlay.dll
# 编译器优先级：MinGW-w64 g++（源码用 C++ 风格 COM 调用）→ MinGW gcc 降级
#
# 注意：当前 overlay.c 为框架占位——InstallOverlayHook() 未安装 Present Hook，
#       RenderOverlay() 渲染为空；本脚本仅产出可加载的 DLL 骨架，渲染层待补。

$ErrorActionPreference = "Stop"

$scriptDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Split-Path -Parent $scriptDir
$src        = Join-Path $scriptDir "overlay.c"
$outDir     = Join-Path $projectDir "dist"
$out        = Join-Path $outDir "woldvein_overlay.dll"

if (-not (Test-Path $src))    { throw "找不到源码: $src" }
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }

if (Test-Path $out) {
    $backup = Join-Path $outDir ("woldvein_overlay.{0}.bak.dll" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
    Copy-Item $out $backup -Force
    Write-Host "[备份] $([System.IO.Path]::GetFileName($backup))"
}

Write-Host "============================================================"
Write-Host "  编译 woldvein_overlay.dll"
Write-Host "  源码: $src"
Write-Host "  输出: $out"
Write-Host "============================================================"

$libs = @("-ld3d11", "-ldxgi", "-luser32", "-lkernel32")

function Invoke-Build($cxx) {
    $comp = Get-Command $cxx -ErrorAction SilentlyContinue
    if (-not $comp) { return $false }
    Write-Host "[编译器] $cxx : $($comp.Source)"
    if (Test-Path $out) { Remove-Item $out -Force }
    & $comp.Source -shared -O2 -Wall -m64 -finput-charset=UTF-8 -o $out $src $libs
    return (Test-Path $out)
}

$ok = $false
try { $ok = Invoke-Build "g++" } catch { Write-Host "[WARN] g++ 编译异常: $_" }
if (-not $ok) {
    try { $ok = Invoke-Build "gcc" } catch { Write-Host "[WARN] gcc 编译异常: $_" }
}

if (-not $ok) {
    throw "未找到可用编译器（MinGW g++ / gcc）。检查 D:\TOOL\mingw64\bin 是否在 PATH。"
}

$item = Get-Item $out
$hash = (Get-FileHash $out -Algorithm SHA256).Hash
Write-Host ""
Write-Host "[OK] 编译成功"
Write-Host ("  文件: {0}" -f $item.Name)
Write-Host ("  大小: {0} 字节" -f $item.Length)
Write-Host ("  时间: {0}" -f $item.LastWriteTime)
Write-Host ("  SHA256: {0}" -f $hash)
