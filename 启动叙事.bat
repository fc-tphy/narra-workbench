@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0"
if errorlevel 1 goto directory_error

set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHONPYCACHEPREFIX=%CD%\.cache\python"
set "TMPDIR=%CD%\.cache\tmp"
set "TEMP=%CD%\.cache\tmp"
set "TMP=%CD%\.cache\tmp"
if not exist "%TMPDIR%" mkdir "%TMPDIR%"
if errorlevel 1 goto cache_error

where py >nul 2>&1
if not errorlevel 1 (
    py -3 -X utf8 -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
    if not errorlevel 1 goto run_py
)

where python >nul 2>&1
if not errorlevel 1 (
    python -X utf8 -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
    if not errorlevel 1 goto run_python
)

echo Python 3.9 or newer is required.
echo Install Python from https://www.python.org/downloads/windows/
echo Then double-click this file again. No pip packages are needed.
popd
pause
exit /b 1

:run_py
py -3 -X utf8 -B app.py %*
set "NARRA_EXIT_CODE=%ERRORLEVEL%"
goto finished

:run_python
python -X utf8 -B app.py %*
set "NARRA_EXIT_CODE=%ERRORLEVEL%"
goto finished

:finished
popd
if not "%NARRA_EXIT_CODE%"=="0" (
    echo.
    echo Narra stopped with an error. Read the message above.
    pause
)
exit /b %NARRA_EXIT_CODE%

:cache_error
echo Cannot create the project cache directory. Check folder write access.
popd
pause
exit /b 1

:directory_error
echo Cannot open the project directory.
pause
exit /b 1
