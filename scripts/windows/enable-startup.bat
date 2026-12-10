@echo off
rem ===================================================================
rem  enable-startup.bat - start the Atlas server when you sign in to
rem  Windows (without opening the browser).
rem
rem  It puts a shortcut in your Startup folder (Win+R, shell:startup).
rem  Everything in that folder runs at sign-in, no admin rights needed.
rem  Undo with disable-startup.bat.
rem ===================================================================
setlocal
set "TARGET=%~dp0start-atlas.bat"
set "WORKDIR=%~dp0"

powershell -NoProfile -Command ^
  "$dir = [Environment]::GetFolderPath('Startup');" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $dir 'Atlas.lnk'));" ^
  "$s.TargetPath = $env:TARGET;" ^
  "$s.Arguments = '--no-browser';" ^
  "$s.WorkingDirectory = $env:WORKDIR;" ^
  "$s.WindowStyle = 7;" ^
  "$s.Save();" ^
  "Write-Host ('Atlas will start at sign-in: ' + $s.FullName)"
pause
