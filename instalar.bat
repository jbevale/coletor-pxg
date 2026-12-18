@echo off
cd /d "%~dp0"
set "PY="
for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (where py >nul 2>nul && set "PY=py")
if not defined PY (
  echo Nao achei o Python instalado. Instale pelo python.org e tente de novo.
  pause
  exit /b 1
)
echo Usando Python: %PY%
"%PY%" -m pip install -r requirements.txt
pause
