@echo off
rem  disable-startup.bat - stop Atlas starting at sign-in
rem  (removes the shortcut that enable-startup.bat made).
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Atlas.lnk"
if exist "%LNK%" (
    del "%LNK%" && echo Atlas will no longer start at sign-in.
) else (
    echo Atlas was not set to start at sign-in.
)
pause
