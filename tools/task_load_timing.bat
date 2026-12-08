@echo off
rem Runs task_load_timing.py with the embedded Python.
rem Usage: task_load_timing.bat <artist email> [project]
rem Key: SG_SCRIPT_KEY from the environment, or typed when asked.
if not defined SG_SCRIPT_KEY set /p "SG_SCRIPT_KEY=ShotGrid script key: "
set "ARGS=%*"
if "%~1"=="" set /p "ARGS=Artist email [project]: "
"C:\Users\jitesh\Downloads\python-3.13.17-embed-amd64\python.exe" "%~dp0task_load_timing.py" %ARGS%
pause
