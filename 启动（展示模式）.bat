@echo off
rem ============================================================
rem  QQBot Launcher - DEMO mode (for README screenshots)
rem
rem  Starts the manager with a **fake** bot config:
rem    demo bot A: three programs, each printing a different kind of log
rem                (colored lines / progress bar / mixed)
rem    demo bot B: a single program (shows the layout without a tab bar)
rem
rem  Nothing connects to QQ, no database, no personal paths.
rem  Use it to take the four shots listed in docs\demo\README.md
rem
rem  Args are passed through, e.g.
rem      start-demo.bat --theme dark
rem      start-demo.bat --theme light
rem
rem  IMPORTANT: keep this file ASCII-only (cmd parses .bat by the ANSI
rem  code page; a full-width bracket's trailing byte can break the block).
rem ============================================================
setlocal
cd /d "%~dp0"

if not exist "main.py" (
    echo [ERROR] main.py not found next to this script.
    pause
    exit /b 2
)

set "PY="

rem  ---- candidate 1: the python.org install used on this machine ----
call :try "%LOCALAPPDATA%\Programs\Python\Python314"
rem  ---- candidate 2: classic install location ----
call :try "C:\Python314"
rem  ---- candidate 3..n: whatever is on PATH ----
for /f "delims=" %%I in ('where python.exe 2^>nul') do call :try "%%~dpI"

if not defined PY (
    echo [ERROR] No Python with PyQt6 was found.
    echo         Install it with:  python -m pip install -r requirements.txt
    pause
    exit /b 3
)

echo Using: %PY%
echo Starting DEMO mode with docs\demo\bots_config.demo.json
rem  Default log font 13pt (the screenshots look better than 10pt);
rem  pass --log-font-size 16 on the command line to override it.
start "" "%PY%" "main.py" --config "docs\demo\bots_config.demo.json" --log-font-size 13 --demo %*
exit /b 0

rem ------------------------------------------------------------
rem  :try <folder>  - if that folder has python.exe + PyQt6, remember it
rem ------------------------------------------------------------
:try
set "D=%~1"
if "%D%"=="" exit /b 0
if not "%D:~-1%"=="\" set "D=%D%\"
if defined PY exit /b 0
if not exist "%D%python.exe" exit /b 0
"%D%python.exe" -c "import PyQt6" >nul 2>&1
if errorlevel 1 exit /b 0
set "PY=%D%python.exe"
exit /b 0
