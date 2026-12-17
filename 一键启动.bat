@echo off
chcp 65001 >nul
title 果儿食光智订 - 一键启动
echo ========================================
echo   果儿食光智订管理系统 - 一键启动
echo ========================================
echo.

REM ---- 1. 杀掉所有残留的 python 和 node ----
echo [1/4] 清理残留进程...
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM node.exe >nul 2>&1
timeout /t 2 /nobreak >nul

REM ---- 2. 清理 Milvus LOCK ----
echo [2/4] 清理 Milvus LOCK 文件...
if exist "backend\data\milvus.db\LOCK" del /F "backend\data\milvus.db\LOCK"
if exist "backend\data\milvus.db\.database-staging" rmdir /S /Q "backend\data\milvus.db\.database-staging"

REM ---- 3. 清理 Vite 缓存 ----
echo [3/4] 清理 Vite 缓存...
if exist "frontend\node_modules\.vite" rmdir /S /Q "frontend\node_modules\.vite"

REM ---- 4. 启动后端 ----
echo [4/4] 启动后端 (port 8000) ...
start "BACKEND" cmd /k "cd /d %~dp0backend && C:\Users\yun\miniforge3\envs\venv_guoer\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1"

timeout /t 5 /nobreak >nul

REM ---- 5. 启动前端 ----
echo       启动前端 (port 5173) ...
start "FRONTEND" cmd /k "cd /d %~dp0frontend && npm.cmd run dev"

echo.
echo ========================================
echo   ✅ 启动完成！
echo.
echo   管理后台:  http://localhost:5173
echo   数据统计:  http://localhost:5173/statistics
echo   API 文档:  http://127.0.0.1:8000/docs
echo.
echo   关闭方法: 关掉这两个命令行窗口即可
echo ========================================
echo.
pause
