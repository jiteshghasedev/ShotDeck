@echo off
rem Runs task_load_timing.py with the embedded Python.
rem Usage: task_load_timing.bat [artist email] [project]   (email defaults to jitesh@5and8.ai)
rem Key: SG_SCRIPT_KEY from the environment, or typed when asked.
if not defined SG_SCRIPT_KEY set /p "SG_SCRIPT_KEY=ShotGrid script key: "
"C:\Users\jitesh\Downloads\python-3.13.17-embed-amd64\python.exe" "%~dp0task_load_timing.py" %*
pause
