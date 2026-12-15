@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Cambiar clave - Control de stock

set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo No se encontro Python.
  pause
  exit /b 1
)

%PY% cambiar_clave.py
pause
