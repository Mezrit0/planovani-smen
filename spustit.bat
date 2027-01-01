@echo off
cd /d "%~dp0"
set PY=python
where py >nul 2>nul
if not errorlevel 1 set PY=py
%PY% src\main.py
if errorlevel 1 pause
