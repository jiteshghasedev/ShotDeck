@echo off
rem Runs sg_latency.py with the embedded Python.
rem Usage: sg_latency.bat [project] [rounds]
rem Key: SG_SCRIPT_KEY from the environment, or typed when asked.
if not defined SG_SCRIPT_KEY set /p "SG_SCRIPT_KEY=ShotGrid script key: "
"C:\Users\jitesh\Downloads\python-3.13.17-embed-amd64\python.exe" "%~dp0sg_latency.py" %*
pause
