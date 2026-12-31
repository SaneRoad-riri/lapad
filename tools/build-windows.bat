@echo off
rem Makes the Windows app in dist\LaPad, and the installer if Inno Setup 6 is on the PATH.
cd /d "%~dp0\.."
python -m pip install -q -r requirements-windows.txt pyinstaller==6.22.3 || exit /b 1
python -m PyInstaller --noconfirm --clean --windowed --name LaPad --icon lapad.ico --add-data "ipad.html;." --add-data "lapad.ico;." --add-data "art;art" --collect-data customtkinter window.py || exit /b 1
where ISCC >nul 2>nul && ISCC tools\lapad.iss
