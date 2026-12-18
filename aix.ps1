# aix.ps1 — thin launcher (Windows): all the logic lives in .agents\scripts\aix.py.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ok = { param($c, $a) try { & $c @a -c "import sys; sys.exit(int(sys.version_info < (3, 9)))" 2>$null; $LASTEXITCODE -eq 0 } catch { $false } }
if (& $ok "python" @()) { & python "$here\.agents\scripts\aix.py" @args; exit $LASTEXITCODE }
if (& $ok "py" @("-3")) { & py -3 "$here\.agents\scripts\aix.py" @args; exit $LASTEXITCODE }
Write-Host "aix: Python 3.9+ was not found. Run 'claude' in this folder and type /workspace-setup (it installs Python),"
Write-Host "     then open your ticket again with: .\aix.ps1 <CODE>"
exit 1
