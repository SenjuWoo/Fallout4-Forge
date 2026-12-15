@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Run Fallout 4 Forge from this folder. Paths may hold spaces, "!" and parentheses:
rem no parenthesised blocks, so %ERRORLEVEL% is read after the program ran.
rem Python runs isolated (-I), so a folder named f4forge in the caller's current folder never shadows the package.
set "F4FORGE_ROOT=%~dp0"
if not exist "%F4FORGE_ROOT%.venv\Scripts\python.exe" goto :nopython
"%F4FORGE_ROOT%.venv\Scripts\python.exe" -I -m f4forge %*
exit /b %ERRORLEVEL%
:nopython
python -I -c "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module('f4forge', run_name='__main__', alter_sys=True)" "%F4FORGE_ROOT%src" %*
exit /b %ERRORLEVEL%
