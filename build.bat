@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed --name MeshDex --icon assets/meshdex.ico --add-data "assets/meshdex.ico;assets" --collect-all vtkmodules app.py
if errorlevel 1 goto fail
echo Build output: dist\MeshDex\MeshDex.exe
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
