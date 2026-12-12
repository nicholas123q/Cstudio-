@echo off
REM Builds CppStudio.exe (no console window, icon embedded). Needs Python on PATH.
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --name CppStudio --icon icon.ico --add-data "icon.ico;." cpp_studio.pyw
echo.
echo Done: dist\CppStudio.exe  - right-click it ^> Pin to taskbar / Pin to Start.
pause
