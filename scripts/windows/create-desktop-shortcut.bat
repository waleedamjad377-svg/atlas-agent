@echo off
rem ===================================================================
rem  create-desktop-shortcut.bat - puts an "Atlas" icon on your Desktop
rem  that runs start-atlas.bat (minimised, so no console pops up big).
rem
rem  Windows has no plain command for making a .lnk file, so we ask
rem  PowerShell's WScript.Shell object to do it. It is an inline
rem  -Command (not a .ps1 file), so the script execution policy does
rem  not block it.
rem ===================================================================
setlocal
set "TARGET=%~dp0start-atlas.bat"
set "WORKDIR=%~dp0"

powershell -NoProfile -Command ^
  "$desk = [Environment]::GetFolderPath('Desktop');" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk 'Atlas.lnk'));" ^
  "$s.TargetPath = $env:TARGET;" ^
  "$s.WorkingDirectory = $env:WORKDIR;" ^
  "$s.WindowStyle = 7;" ^
  "$s.IconLocation = 'imageres.dll,1';" ^
  "$s.Description = 'Start Atlas and open it in the browser';" ^
  "$s.Save();" ^
  "Write-Host ('Created ' + $s.FullName)"
pause
