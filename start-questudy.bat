@echo off
setlocal
rem Questudy 한 번에 켜기: 화면을 빌드한 뒤 백엔드 하나로 화면과 API를 함께 연다 (http://127.0.0.1:8000).
pushd "%~dp0" || exit /b 1

where uv >nul 2>&1
if errorlevel 1 (
    echo uv is required. Install it using the README instructions, then try again.
    goto fail
)
where node >nul 2>&1
if errorlevel 1 (
    echo Node.js 22.12 or newer is required.
    goto fail
)

pushd frontend
if not exist "node_modules\.bin\vite.cmd" (
    echo Installing frontend tools...
    call npm ci || (popd & goto fail)
)
echo Building the Questudy screens...
call npm run build || (popd & goto fail)
popd

echo Starting Questudy at http://127.0.0.1:8000 . Keep this window open. Press Ctrl+C to stop.
uv run --locked python -m backend
set "result=%errorlevel%"
popd
exit /b %result%

:fail
pause
popd
exit /b 1
