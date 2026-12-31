@echo off
rem =====================================================================
rem  Advanced Ctrl+F - command line for Windows
rem
rem  Usage:  advanced-ctrl-f.cmd index FOLDER
rem          advanced-ctrl-f.cmd search FOLDER "QUERY" [--json]
rem          advanced-ctrl-f.cmd --help
rem
rem  Uses the Python that start.cmd prepared in .\python\. On the very
rem  first call it runs "start.cmd setup"; its messages go to stderr.
rem =====================================================================
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
call :find_python
if not defined PY call "%~dp0start.cmd" setup 1>&2
if not defined PY call :find_python
if not defined PY (
    echo advanced-ctrl-f: no Python found - see data\setup.log 1>&2
    exit /b 7
)
"%PY%" -I "%~dp0advanced_ctrl_f_cli.py" %*
exit /b %ERRORLEVEL%

:find_python
set "PY="
if defined PYTHON_BIN if exist "%PYTHON_BIN%" set "PY=%PYTHON_BIN%"
if not defined PY if exist "%~dp0python\python.exe" set "PY=%~dp0python\python.exe"
if not defined PY if exist "%~dp0python\python\python.exe" set "PY=%~dp0python\python\python.exe"
if not defined PY if exist "%~dp0python\venv\Scripts\python.exe" set "PY=%~dp0python\venv\Scripts\python.exe"
goto :eof
