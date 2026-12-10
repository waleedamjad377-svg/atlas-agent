@echo off
rem ===================================================================
rem  stop-atlas.bat - stops the Atlas web server.
rem  Finds the process listening on Atlas's port and ends it.
rem  (Closing the "Atlas server" window does the same thing.)
rem ===================================================================
setlocal
cd /d "%~dp0..\.."

set "PORT=8000"
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
        if /i "%%A"=="ATLAS_PORT" set "PORT=%%B"
    )
)
if defined ATLAS_PORT set "PORT=%ATLAS_PORT%"

rem 1) Close the "Atlas server" window that start-atlas.bat opened.
rem    /T also ends its child processes (the Python server).
taskkill /FI "WINDOWTITLE eq Atlas server*" /T /F >nul 2>&1

rem 2) Anything still listening on the port (e.g. started some other way).
rem netstat -ano lists connections with the owning process id (last column).
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /r /c:"127\.0\.0\.1:%PORT% .*LISTENING"') do (
    taskkill /PID %%P /F >nul
)
echo Atlas is stopped (nothing is serving port %PORT% now).
timeout /t 3 >nul
