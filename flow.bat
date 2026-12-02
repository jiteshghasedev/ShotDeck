@echo off
rem Launch Flow from source on Windows (the deployed build is Flow.exe).
rem
rem   flow.bat          start it
rem   flow.bat -v       verbose log
rem
rem Uses flow_venv\ or venv\ beside this file, else the "py" launcher.
rem Credentials: machine environment variables (GPO), or
rem C:\ProgramData\Flow\sgdesk.env, which only the frozen Flow.exe reads.

setlocal
cd /d "%~dp0"
set PY=py -3.11
if exist "%~dp0flow_venv\Scripts\pythonw.exe" set PY="%~dp0flow_venv\Scripts\python.exe"
if exist "%~dp0venv\Scripts\pythonw.exe" set PY="%~dp0venv\Scripts\python.exe"
%PY% main.py %*
