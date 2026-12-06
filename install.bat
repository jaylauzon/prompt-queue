@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo.
echo  === Prompt Queue - installation ===
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul || goto nopython

if not exist ".venv\Scripts\python.exe" (
    echo  Creating the virtual environment / Creation de l'environnement...
    %PY% -m venv .venv || goto fail
)
echo  Installing dependencies / Installation des dependances...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail

echo.
echo  Done! / Termine !  Starting Prompt Queue...
start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py"
exit /b 0

:nopython
echo  Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH", then run install.bat again.
echo.
echo  Python 3.10 ou plus recent est requis. Installe-le depuis https://www.python.org/downloads/
echo  en cochant "Add python.exe to PATH", puis relance install.bat.
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:fail
echo.
echo  Installation failed / L'installation a echoue. See the messages above.
pause
exit /b 1
