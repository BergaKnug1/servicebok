@echo off
set PYTHONUTF8=1
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% "%~dp0build_verkstad.py"
exit /b %errorlevel%
