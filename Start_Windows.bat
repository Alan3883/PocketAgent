@echo off
setlocal
set "PA_PY=%~dp0runtime\windows-x64\python\python.exe"
if not exist "%PA_PY%" (
  echo Bundled Windows x64 Python is missing. 1>&2
  exit /b 2
)
"%PA_PY%" -I -S -B -X utf8 "%~dp0scripts\portable_entry.py" %*
exit /b %ERRORLEVEL%
