@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 course-studio\tablet\server.py %*
) else (
  python course-studio\tablet\server.py %*
)
pause
