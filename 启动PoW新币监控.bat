@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 PoW 新币监控雷达...

where python >nul 2>nul
if %errorlevel%==0 (
    python app.py %*
    goto :end
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 app.py %*
    goto :end
)

echo.
echo [错误] 未找到 Python，请先安装 Python 3.9 或更高版本，并在安装时勾选 "Add Python to PATH"。
echo 下载地址: https://www.python.org/downloads/

:end
if errorlevel 1 (
    echo.
    echo [提示] 程序异常退出，请查看上方错误信息。
)
pause
