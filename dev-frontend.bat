@echo off
setlocal
pushd "%~dp0frontend" || exit /b 1
where node >nul 2>&1
if errorlevel 1 (
    echo Node.js 22.12 or newer is required.
    pause
    popd
    exit /b 1
)
node -e "const [major, minor] = process.versions.node.split('.').map(Number); process.exit(major > 22 || (major === 22 && minor >= 12) ? 0 : 1)"
if errorlevel 1 (
    echo Node.js 22.12 or newer is required.
    pause
    popd
    exit /b 1
)
if not exist "node_modules\.bin\vite.cmd" (
    echo Installing frontend development tools...
    call npm ci
    if errorlevel 1 (
        pause
        popd
        exit /b 1
    )
)
echo Questudy: http://127.0.0.1:5173 (run dev-backend.bat too)
echo Keep this window open. Press Ctrl+C to stop.
call npm run dev
set "result=%errorlevel%"
if not "%result%"=="0" pause
popd
exit /b %result%
