@echo off
setlocal
cd /d "%~dp0"
title Reveil EcoleDirecte
set PYTHONUNBUFFERED=1

set "PY=py -3"
where py >nul 2>nul
if errorlevel 1 set "PY=python"

%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo.
  echo   Python 3.10 ou plus recent est necessaire.
  echo   Installe-le depuis https://www.python.org/downloads/
  echo   puis relance ce fichier.
  echo.
  pause
  exit /b 1
)

%PY% run.py %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
  echo.
  echo   Le serveur s'est arrete avec une erreur (code %CODE%).
  echo   Copie le message ci-dessus pour comprendre le probleme.
  echo.
  pause
)
