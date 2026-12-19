@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    py -3.11 -I -m venv ".venv"
    if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -I -c "import sys; sys.exit(0 if sys.version_info[:3] == (3, 11, 9) else 1)"
if errorlevel 1 (
    echo Python 3.11.9 is required. Check the installed Python and the existing .venv.
    goto :failed
)
".venv\Scripts\python.exe" -I -m pip --isolated --disable-pip-version-check install --only-binary=:all: --index-url https://pypi.org/simple -r requirements.txt
if errorlevel 1 goto :failed
echo Image Toolbox is installed. Open start.vbs to launch it without a console.
if /i not "%~1"=="--no-pause" pause
popd
exit /b 0

:failed
echo Image Toolbox installation failed.
if /i not "%~1"=="--no-pause" pause
popd
exit /b 1
