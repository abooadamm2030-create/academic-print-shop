@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================================================
echo   PrintFlow Pro - Commercial PyInstaller Build Script (Win7 SP1 / 10 / 11)
echo   Support / Renewal WhatsApp: 01000640799
echo ============================================================================
echo.

REM 1. Verify Python is available (recommended: Python 3.8.10 32-bit for universal Win7/10/11)
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not in PATH. Please install Python 3.8.10 and activate your venv.
    pause
    exit /b 1
)

for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo [INFO] Detected Python version: %PYVER%
echo %PYVER% | findstr /b "3.8." >nul
if errorlevel 1 (
    echo [WARNING] Recommended build Python is 3.8.10 for Windows 7 SP1 compatibility.
    echo           Current version is %PYVER%. Continuing anyway...
)

REM 2. Verify portable 32-bit SumatraPDF.exe exists in bin\
if not exist "bin\SumatraPDF.exe" (
    echo.
    echo [ERROR] Missing required binary: bin\SumatraPDF.exe
    echo         Download Portable 32-bit SumatraPDF ^(e.g. SumatraPDF-3.5.2-32.zip or 3.7 pre-release^)
    echo         extract it, rename the executable to SumatraPDF.exe, and place it in:
    echo         %~dp0bin\SumatraPDF.exe
    echo.
    pause
    exit /b 1
)

REM 3. Verify PyInstaller is installed
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller is not installed. Run: pip install -r requirements.txt
    pause
    exit /b 1
)

echo [INFO] Cleaning previous build artifacts...
if exist "build" rmdir /s /q "build"
if exist "dist\PrintFlowPro" rmdir /s /q "dist\PrintFlowPro"

echo [INFO] Running PyInstaller (--onedir --windowed --name PrintFlowPro)...
REM IMPORTANT: admin_keygen/ and private_key.pem are STRICTLY excluded from client builds!
python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name "PrintFlowPro" ^
    --exclude-module "admin_keygen" ^
    --add-data "bin\SumatraPDF.exe;bin" ^
    --hidden-import "PyQt5.sip" ^
    --hidden-import "ecdsa" ^
    --hidden-import "win32print" ^
    --hidden-import "win32api" ^
    --hidden-import "win32com" ^
    --hidden-import "win32com.client" ^
    --hidden-import "pythoncom" ^
    --hidden-import "pywintypes" ^
    --hidden-import "fitz" ^
    --hidden-import "img2pdf" ^
    --hidden-import "PIL" ^
    --hidden-import "PIL.Image" ^
    --hidden-import "PIL.ImageOps" ^
    main.py

if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed! Check the output above.
    pause
    exit /b 1
)

REM 4. Ensure runtime directories exist right next to PrintFlowPro.exe
if not exist "dist\PrintFlowPro\bin" mkdir "dist\PrintFlowPro\bin"
if not exist "dist\PrintFlowPro\bin\SumatraPDF.exe" (
    copy /Y "bin\SumatraPDF.exe" "dist\PrintFlowPro\bin\SumatraPDF.exe" >nul
)
if not exist "dist\PrintFlowPro\temp" mkdir "dist\PrintFlowPro\temp"

REM 5. Safety guard: verify private admin tools/keys are NEVER inside dist\PrintFlowPro
if exist "dist\PrintFlowPro\admin_keygen" rmdir /s /q "dist\PrintFlowPro\admin_keygen"
del /s /q "dist\PrintFlowPro\*.pem" >nul 2>&1

echo.
echo ============================================================================
echo [SUCCESS] PrintFlow Pro offline client build completed!
echo Output folder: %~dp0dist\PrintFlowPro
echo Executable:    %~dp0dist\PrintFlowPro\PrintFlowPro.exe
echo.
echo Next step (optional): Compile installer.iss with Inno Setup to create
echo Output\PrintFlowPro_Setup.exe (installs to C:\PrintFlowPro).
echo ============================================================================
pause
exit /b 0
