@echo off
rem Potatotop - the best AI for your potato. Opens your browser; a small minimised window keeps it running.
rem Stop it with Quit in the page (or close the minimised window).
cd /d "%~dp0"
set PY=python
if exist "%~dp0.venv\Scripts\python.exe" set PY="%~dp0.venv\Scripts\python.exe"
start "Potatotop" /min %PY% "%~dp0potatotop_app.py"
