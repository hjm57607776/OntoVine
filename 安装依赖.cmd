@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
".venv\Scripts\python.exe" -B -X utf8 -m unittest tests.test_project || goto fail
echo Installation and offline check passed.
pause
exit /b 0
:fail
echo Installation or offline check failed.
pause
exit /b 1
