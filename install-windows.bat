@echo off
rem Puts LaPad on this laptop with a desktop icon. Uses the Python that is already here.
title Setting up LaPad
set "APP=%LOCALAPPDATA%\LaPad"
if not exist "%~dp0window.py" goto unzip
echo Setting up LaPad. This can take a few minutes the first time. Please keep this window open.
if not exist "%APP%" mkdir "%APP%"
for %%f in (lapad.py secure.py sound.py stream.py memory.py activity.py update.py window.py window.html ipad.html lapad.ico requirements.txt requirements-windows.txt) do copy /y "%~dp0%%f" "%APP%" >nul
if not exist "%APP%\window.py" goto failed
xcopy /y /q /i "%~dp0art" "%APP%\art" >nul
if errorlevel 1 goto failed
if not exist "%APP%\.venv\Scripts\pythonw.exe" py -3 -m venv "%APP%\.venv"
if errorlevel 1 goto failed
"%APP%\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%APP%\requirements-windows.txt"
if errorlevel 1 goto failed
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; foreach($d in 'Desktop','Programs'){$s=$w.CreateShortcut((Join-Path ([Environment]::GetFolderPath($d)) 'LaPad.lnk')); $s.TargetPath=$env:APP+'\.venv\Scripts\pythonw.exe'; $s.Arguments=[char]34+$env:APP+'\window.py'+[char]34; $s.WorkingDirectory=$env:APP; $s.IconLocation=$env:APP+'\lapad.ico'; $s.Save()}"
if errorlevel 1 goto noicon
echo Done. LaPad is on your desktop and in the Start menu.
start "" "%APP%\.venv\Scripts\pythonw.exe" "%APP%\window.py"
exit /b 0

:noicon
echo LaPad is installed, but the desktop icon could not be made. Opening LaPad now.
start "" "%APP%\.venv\Scripts\pythonw.exe" "%APP%\window.py"
pause
exit /b 1

:unzip
echo Please right-click the zip, choose Extract All, and open this file from the new folder.
pause
exit /b 1

:failed
echo.
echo Setup stopped. If LaPad is open, close it and try again. Otherwise send a picture of this window.
pause
exit /b 1
