@echo off
rem ===================================================================
rem  start-atlas.bat - one-click launcher for the Atlas web app.
rem
rem  1. Finds the repo folder (two levels up from this script).
rem  2. Works out the port: ATLAS_PORT env var, else .env, else 8000.
rem  3. If Atlas is already answering on that port, just opens the
rem     browser (no second server).
rem  4. Otherwise starts "python -m atlas.web" with the venv's Python in
rem     a minimised window titled "Atlas server", waits until it
rem     answers, then opens the browser.
rem
rem  Usage:  start-atlas.bat              start (if needed) + open browser
rem          start-atlas.bat --no-browser start (if needed) only
rem  To stop Atlas: close the "Atlas server" window, or run stop-atlas.bat.
rem ===================================================================
setlocal

rem %~dp0 = folder of this script (ends with \). Repo root is two levels up.
cd /d "%~dp0..\.."

set "OPEN_BROWSER=1"
if /i "%~1"=="--no-browser" set "OPEN_BROWSER=0"

rem --- Port: same rules as Atlas itself (a real env var beats .env) ---
set "PORT=8000"
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
        if /i "%%A"=="ATLAS_PORT" set "PORT=%%B"
    )
)
if defined ATLAS_PORT set "PORT=%ATLAS_PORT%"
set "URL=http://127.0.0.1:%PORT%"

rem --- The venv's python.exe. Running it directly is what "activating"
rem     the venv achieves, without needing PowerShell scripts. ---
if not exist ".venv\Scripts\python.exe" (
    echo Could not find .venv\Scripts\python.exe in "%CD%".
    echo Create it first:  python -m venv .venv
    echo then:             .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

rem --- Already running? ---
call :is_up
if not errorlevel 1 (
    echo Atlas is already running at %URL%
    goto :open
)

echo Starting Atlas server...
rem start "title" /min  -> new minimised window, this script carries on.
rem "|| pause" keeps the window open if Atlas exits with an error,
rem so you can read the message instead of it vanishing.
start "Atlas server" /min cmd /c ".venv\Scripts\python.exe -m atlas.web || pause"

rem --- Wait up to ~120 s. The first start can be slow, and Gmail may
rem     open a browser tab asking you to sign in again (every ~7 days). ---
for /l %%i in (1,1,120) do (
    call :is_up
    if not errorlevel 1 goto :open
    rem ping localhost = a 1 second sleep that works even without a keyboard
    ping -n 2 127.0.0.1 >nul
)
echo Atlas did not answer within 2 minutes.
echo Open the "Atlas server" window on the taskbar to see what went wrong.
pause
exit /b 1

:open
if "%OPEN_BROWSER%"=="1" start "" "%URL%"
exit /b 0

rem --- :is_up  sets errorlevel 0 if Atlas answers on %URL%, 1 if not.
rem     curl.exe ships with Windows 10/11. We check the reply mentions
rem     "provider" so another program on the same port is not mistaken
rem     for Atlas. ---
:is_up
curl.exe -s -f -m 2 "%URL%/api/status" 2>nul | findstr /c:"provider" >nul
exit /b %errorlevel%
