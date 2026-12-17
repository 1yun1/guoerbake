# 一键启动脚本 - 后端 + 前端
# 在 PowerShell 里执行：powershell -ExecutionPolicy Bypass -File start.ps1

Write-Host "=== 清理残留进程 ===" -ForegroundColor Cyan
Get-Process python,node -EA SilentlyContinue | Stop-Process -Force
Start-Sleep 2

# 清理 Milvus LOCK（防止 DataDirLockedError）
$lockDir = "$PSScriptRoot\backend\data\milvus.db"
if (Test-Path "$lockDir\LOCK") { Remove-Item "$lockDir\LOCK" -Force; Write-Host "已清理 Milvus LOCK" -ForegroundColor Yellow }
if (Test-Path "$lockDir\.database-staging") { Remove-Item "$lockDir\.database-staging" -Recurse -Force -EA SilentlyContinue }

# 清理 Vite 缓存
$viteCache = "$PSScriptRoot\frontend\node_modules\.vite"
if (Test-Path $viteCache) { Remove-Item $viteCache -Recurse -Force; Write-Host "已清理 Vite 缓存" -ForegroundColor Yellow }

Write-Host "=== 启动后端 (port 8000) ===" -ForegroundColor Green
$backendJob = Start-Job -Name backend -ScriptBlock {
    param($dir)
    Set-Location $dir
    & "C:\Users\yun\miniforge3\envs\venv_guoer\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
} -ArgumentList "$PSScriptRoot\backend"

Start-Sleep 5

Write-Host "=== 启动前端 (port 5173) ===" -ForegroundColor Green
$frontendJob = Start-Job -Name frontend -ScriptBlock {
    param($dir)
    Set-Location $dir
    npm.cmd run dev
} -ArgumentList "$PSScriptRoot\frontend"

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  启动中..." -ForegroundColor Cyan
Write-Host "  后端 API:  http://127.0.0.1:8000"
Write-Host "  前端页面:  http://localhost:5173"
Write-Host "  管理后台:  http://localhost:5173/statistics"
Write-Host ""
Write-Host "  查看日志:  Receive-Job -Name backend -Keep"
Write-Host "             Receive-Job -Name frontend -Keep"
Write-Host "  停止服务:  Stop-Job -Name backend,frontend; Remove-Job *"
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# 持续显示日志
while ($true) {
    $b = Receive-Job -Name backend -Keep 2>$null
    $f = Receive-Job -Name frontend -Keep 2>$null
    if ($b) { $b | ForEach-Object { Write-Host $_ } }
    if ($f) { $f | ForEach-Object { Write-Host $_ } }
    Start-Sleep 2
}
