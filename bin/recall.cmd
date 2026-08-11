@echo off
rem The `recall` command for cmd.exe and PowerShell. See the sh twin next to it.
rem Two files because Windows will not run an extensionless script and Git Bash
rem will not run a .cmd - npm ships the same pair for the same reason.
setlocal
for %%P in (py.exe python3.exe python.exe) do (
  where %%P >nul 2>nul && (
    "%%P" -E -B "%~dp0_cli.py" %*
    exit /b %errorlevel%
  )
)
echo recall: no Python found on PATH. Install Python 3.10+ and retry. 1>&2
exit /b 1
