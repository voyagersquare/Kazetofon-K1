@echo off
setlocal
echo ======================================================
echo   Kazetofon-K1 — Windows Build Script
echo ======================================================
echo.

where node >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Node.js not found. Install Node.js 20+ from https://nodejs.org
    exit /b 1
)

where cargo >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Rust/Cargo not found. Install from https://rustup.rs
    exit /b 1
)

echo [1/3] Installing frontend dependencies...
call npm install
if errorlevel 1 exit /b 1

echo [2/3] Running audio engine tests...
call cargo test -p kazetofon-audio
if errorlevel 1 exit /b 1

echo [3/3] Building Kazetofon-K1 Windows executable and installer...
call npx tauri build
if errorlevel 1 exit /b 1

echo.
echo Build complete! Outputs located in:
echo   target\release\kazetofon-k1.exe
echo   target\release\bundle\nsis\
echo   target\release\bundle\msi\
pause
