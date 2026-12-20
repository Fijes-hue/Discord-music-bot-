@echo off
setlocal
cd /d "%~dp0" || goto fail
if exist ".venv\Scripts\python.exe" goto ready
py -3 --version >nul 2>&1
if errorlevel 1 goto python
py -3 -m venv .venv || goto fail
goto ready

:python
python -m venv .venv || goto fail

:ready
set "PATH=%CD%\.venv\Scripts;%PATH%"
if /i "%~1"=="--update" goto install
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if not errorlevel 1 goto run

:install
".venv\Scripts\python.exe" -m pip install -U -r requirements.txt || goto fail
copy /y requirements.txt .venv\installed.txt >nul || goto fail

:run
if not exist .env (
    copy .env.example .env >nul || goto fail
)
".venv\Scripts\python.exe" main.py
if errorlevel 1 goto fail
exit /b 0

:fail
echo Startup failed. See the error above and README.md.
pause
exit /b 1
