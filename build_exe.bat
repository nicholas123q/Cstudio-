
@echo off
title CppStudio Builder

echo ==================================
echo       BUILDING CPP STUDIO
echo ==================================

echo.
echo [1/3] Checking Python...
py --version
if errorlevel 1 (
    echo Python nu este instalat sau nu este in PATH!
    echo Instaleaza Python de pe python.org
    pause
    exit /b 1
)

echo.
echo [2/3] Installing PyInstaller...
py -m ensurepip --upgrade
py -m pip install --upgrade pip
py -m pip install pyinstaller

if errorlevel 1 (
    echo Eroare la instalarea PyInstaller!
    pause
    exit /b 1
)

echo.
echo [3/3] Building CppStudio.exe...

py -m PyInstaller --noconfirm --clean --onefile --windowed --name CppStudio --icon icon.ico --add-data "icon.ico;." cpp_studio.pyw

if errorlevel 1 (
    echo.
    echo BUILD FAILED!
    pause
    exit /b 1
)

echo.
echo ==================================
echo BUILD SUCCESSFUL!
echo EXE: dist\CppStudio.exe
echo ==================================

pause
