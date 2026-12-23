@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Ski Kentei AI

if exist ".venv\installed.txt" goto run

where py >nul 2>nul
if errorlevel 1 goto nopython
set "PYVER="
for %%v in (3.12 3.13) do if not defined PYVER py -%%v -c "pass" >nul 2>nul && set "PYVER=%%v"
if not defined PYVER goto nopython
echo [Setup] First run: installing packages (several GB) with Python %PYVER%. Please wait...
py -%PYVER% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo ok> ".venv\installed.txt"

:run
".venv\Scripts\python.exe" scripts\check_env.py
echo.
echo Open http://127.0.0.1:8765  -  Close this window to stop.
".venv\Scripts\python.exe" -m skiai
pause
exit /b 0

:nopython
echo Python 3.12 or 3.13 is required: https://www.python.org/downloads/
pause
exit /b 1

:fail
echo Setup failed. Please check the messages above.
echo If this folder's path is long, move it to a short one such as C:\skiski and try again.
pause
exit /b 1
