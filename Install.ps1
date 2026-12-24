[CmdletBinding()]
param(
  [string]$ToolsRoot,
  [string]$WorkspaceRoot,
  [switch]$SkipTools,
  [switch]$SkipTests,
  [switch]$NoAgentIntegration,
  [switch]$NoPath,
  [switch]$DryRun,
  [switch]$AllowRedirected
)
# Fallout 4 Forge installer. The checkout is the install: a .venv here, a launcher under the forge home,
# one user PATH entry, the agent skill copied into the AI tools that exist. Running it again converges.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
if (-not $root) { $root = (Get-Location).Path }
$forgeHome = $env:F4FORGE_HOME
if (-not $forgeHome) { $forgeHome = Join-Path $env:LOCALAPPDATA 'Fallout4Forge' }
$binDir = Join-Path $forgeHome 'bin'
$launcher = Join-Path $binDir 'f4forge.cmd'
$skillSrc = Join-Path $root 'skills\fallout4-forge'
# Same provider list as the bundle's most complete skill fan-out (Hermes, Claude, Codex, Grok, Kimi) plus ~/.agents.
$skillHomes = @(
  (Join-Path $env:LOCALAPPDATA 'hermes\skills'),
  (Join-Path $env:USERPROFILE '.claude\skills'),
  (Join-Path $env:USERPROFILE '.codex\skills'),
  (Join-Path $env:USERPROFILE '.agents\skills'),
  (Join-Path $env:USERPROFILE '.grok\skills'),
  (Join-Path $env:USERPROFILE '.kimi-code\skills'),
  (Join-Path $env:USERPROFILE '.kimi\skills')
) | Where-Object { Test-Path $_ }
# Codex reads ~/.agents/skills as well as its older ~/.codex/skills and lists a skill found in both twice. With the
# shared folder there, the older one gets no copy, and a copy an earlier install left in it goes to the skill backup.
$codexDuplicate = $null
if (Test-Path (Join-Path $env:USERPROFILE '.agents\skills')) {
  $codexSkills = Join-Path $env:USERPROFILE '.codex\skills'
  $skillHomes = @($skillHomes | Where-Object { $_ -ne $codexSkills })
  $copy = Join-Path $codexSkills 'fallout4-forge'
  $copyMd = Join-Path $copy 'SKILL.md'
  if ((Test-Path $copyMd) -and ((Get-Content $copyMd -Raw) -match '(?m)^name:\s*fallout4-forge\s*$')) { $codexDuplicate = $copy }
}

function Step($text) { Write-Host "== $text" }

# Exactly one previous copy per provider: skill-backup\<provider>\fallout4-forge. Older stamped copies
# (<provider>-yyyyMMdd-HHmmss, matched exactly so .kimi never takes .kimi-code's) are pruned.
function Move-SkillToBackup([string]$Skill, [string]$BackupRoot) {
  $provider = Split-Path (Split-Path (Split-Path $Skill -Parent) -Parent) -Leaf
  $backup = Join-Path $BackupRoot $provider
  if (Test-Path $BackupRoot) {
    $stamped = '^' + [regex]::Escape($provider) + '-\d{8}-\d{6}$'
    Get-ChildItem -Path $BackupRoot -Directory | Where-Object { $_.Name -match $stamped } | Remove-Item -Recurse -Force
  }
  if (Test-Path $backup) { Remove-Item -Recurse -Force $backup }
  New-Item -ItemType Directory -Force -Path $backup | Out-Null
  Copy-Item -Recurse -Force $Skill $backup
  # A linked skill folder: only the link goes, never what it points to.
  if ((Get-Item -LiteralPath $Skill -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { [IO.Directory]::Delete($Skill) }
  else { Remove-Item -Recurse -Force $Skill }
}

# The user PATH is edited in the registry as stored: %VAR% entries stay unexpanded and the value keeps its kind
# (REG_EXPAND_SZ stays REG_EXPAND_SZ). It is written only when an entry is really added or removed ($true then).
function Update-UserPath {
  param([string]$Add, [string]$Remove, [string]$SubKey = 'Environment')
  $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($SubKey)
  try {
    $kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
    $raw = ''
    if ($key.GetValueNames() -contains 'Path') {
      $kind = $key.GetValueKind('Path')
      $raw = [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    }
    $parts = @($raw -split ';' | Where-Object { $_ })
    $new = $parts
    if ($Add -and ($parts -notcontains $Add)) { $new = @($parts + $Add) }
    if ($Remove) { $new = @($parts | Where-Object { $_ -ne $Remove }) }
    if ($new.Count -eq $parts.Count) { return $false }
    $key.SetValue('Path', ($new -join ';'), $kind)
  } finally {
    $key.Close()
  }
  if ($SubKey -eq 'Environment') {
    # Tell running programs the environment changed, as SetEnvironmentVariable does: setting and removing a
    # throwaway user variable through it broadcasts WM_SETTINGCHANGE.
    [Environment]::SetEnvironmentVariable('F4FORGE_PATH_REFRESH', '1', 'User')
    [Environment]::SetEnvironmentVariable('F4FORGE_PATH_REFRESH', $null, 'User')
  }
  return $true
}

# Packaged-app guard, before anything is written. A shell started by a packaged (MSIX) app can have every
# %LOCALAPPDATA% write redirected into that app's LocalCache, where no other program sees it. The check lives in
# src\f4forge\redirect.py (standard library only) so the installer and the test suite share one implementation.
$guardPy = Get-Command python -ErrorAction SilentlyContinue
if ($guardPy) {
  # Windows PowerShell 5.1 turns native stderr into an error record under 'Stop'; read it as plain text.
  $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $guardOut = & $guardPy.Source -I (Join-Path $root 'src\f4forge\redirect.py') 2>&1 | ForEach-Object { "$_" }
  $guardRc = $LASTEXITCODE
  $ErrorActionPreference = $eap
  if ($guardRc -eq 2) {
    $line = ($guardOut -join ' ').Trim()
    if (-not $AllowRedirected) {
      [Console]::Error.WriteLine("Fallout 4 Forge install stopped: $line")
      exit 2
    }
    Write-Warning "continuing under -AllowRedirected: $line"
  }
}

Step 'Fallout 4 Forge install'
Write-Host "checkout:   $root"
Write-Host "forge home: $forgeHome"
if ($DryRun) {
  Write-Host 'Dry run: nothing will be changed.'
  $dryPy = Get-Command python -ErrorAction SilentlyContinue
  $dryBase = if ($dryPy) { & $dryPy.Source -c "import sys; print(getattr(sys, '_base_executable', sys.executable))" } else { '(python not found)' }
  Write-Host "  venv:      $root\.venv from $dryBase (pip install -e this folder)"
  if (-not $SkipTests) { Write-Host '  tests:     tests\run_tests.py' }
  Write-Host "  launcher:  $launcher"
  if (-not $NoPath) { Write-Host "  user PATH: add $binDir once" }
  if ($ToolsRoot) { Write-Host "  config:    tools_root = $ToolsRoot" }
  if ($WorkspaceRoot) { Write-Host "  config:    workspace_root = $WorkspaceRoot" }
  if (-not $SkipTools) { Write-Host '  tools:     f4forge tools sync --approve' }
  Write-Host '  worker:    f4forge worker build (when a .NET SDK is present)'
  if ($NoAgentIntegration) { Write-Host '  skill:     skipped (-NoAgentIntegration)' }
  else {
    if ($codexDuplicate) { Write-Host "  skill:     $codexDuplicate moves to the skill backup (Codex reads .agents\skills)" }
    foreach ($t in $skillHomes) { Write-Host "  skill:     $t\fallout4-forge (a previous copy is backed up)" }
  }
  return
}

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { throw 'Python 3.10+ was not found on PATH. Install it from python.org and run this again.' }
& $py.Source -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10 or newer is required.' }

Step 'virtual environment'
$venv = Join-Path $root '.venv'
$vpy = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $vpy)) {
  # The venv is built from the base interpreter, never from another tool's private venv Python found first on PATH.
  # Outer double, inner single quotes: Windows PowerShell 5.1 strips inner double quotes from native arguments.
  $basePy = (& $py.Source -c "import sys; print(getattr(sys, '_base_executable', sys.executable))" | Select-Object -First 1)
  if ($LASTEXITCODE -ne 0 -or -not $basePy -or -not (Test-Path -LiteralPath $basePy)) { $basePy = $py.Source }
  & $basePy -m venv $venv
  if ($LASTEXITCODE -ne 0) { throw "venv creation failed ($LASTEXITCODE)" }
}
& $vpy -m pip install --disable-pip-version-check --quiet -e $root
if ($LASTEXITCODE -ne 0) { throw "pip install failed ($LASTEXITCODE)" }

if (-not $SkipTests) {
  Step 'tests'
  & $vpy (Join-Path $root 'tests\run_tests.py')
  if ($LASTEXITCODE -ne 0) { throw "tests failed ($LASTEXITCODE)" }
}

Step 'launcher'
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
$lines = @(
  '@echo off',
  'setlocal EnableExtensions DisableDelayedExpansion',
  ('if not exist "{0}" goto :moved' -f $vpy),
  ('"{0}" -I -m f4forge %*' -f $vpy),
  'exit /b %ERRORLEVEL%',
  ':moved',
  'echo Fallout 4 Forge is no longer in the folder this launcher points to. 1>&2',
  'echo Run Install.ps1 from its current folder to repair the launcher. 1>&2',
  'exit /b 3'
)
[IO.File]::WriteAllText($launcher, (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding($false)))
Write-Host "launcher: $launcher"
if (-not $NoPath) {
  if (Update-UserPath -Add $binDir) {
    Write-Host "added $binDir to the user PATH; open a new terminal to use 'f4forge'"
  } else {
    Write-Host 'user PATH already has the launcher folder'
  }
}

Step 'config'
$cfgArgs = @('config')
if ($ToolsRoot) { $cfgArgs += @('--set', "tools_root=$ToolsRoot") }
if ($WorkspaceRoot) { $cfgArgs += @('--set', "workspace_root=$WorkspaceRoot") }
& $vpy -m f4forge @cfgArgs | Out-Null
if ($LASTEXITCODE -ne 0) { throw "f4forge config failed ($LASTEXITCODE)" }
if ($WorkspaceRoot -and -not (Test-Path (Join-Path $WorkspaceRoot 'WORKSPACE.md'))) {
  New-Item -ItemType Directory -Force -Path $WorkspaceRoot | Out-Null
  $ws = "# Fallout 4 mod workspace`n`nOne folder per mod (f4forge new). Game inputs are read-only.`n`n| Mod | Folder | Kinds | Version | State |`n|---|---|---|---|---|`n"
  [IO.File]::WriteAllText((Join-Path $WorkspaceRoot 'WORKSPACE.md'), $ws, (New-Object Text.UTF8Encoding($false)))
}

if (-not $SkipTools) {
  Step 'tools'
  & $vpy -m f4forge tools sync --approve | Out-Null
  if ($LASTEXITCODE -gt 1) { throw "tools sync failed ($LASTEXITCODE); see f4forge tools status" }
  if ($LASTEXITCODE -eq 1) { Write-Warning 'some tools did not sync; f4forge tools status names them' }
}

if (Get-Command dotnet -ErrorAction SilentlyContinue) {
  Step 'records worker'
  & $vpy -m f4forge worker build | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "worker build failed ($LASTEXITCODE); records commands stay degraded until f4forge worker build succeeds" }
} else {
  Write-Host 'no .NET SDK: records worker skipped (records commands report degraded)'
}

if (-not $NoAgentIntegration) {
  Step 'agent skill'
  $backupRoot = Join-Path $forgeHome 'skill-backup'
  # Before the copies: where .codex\skills links to .agents\skills this is the same folder, and the loop fills it again.
  if ($codexDuplicate) {
    Move-SkillToBackup $codexDuplicate $backupRoot
    Write-Host "skill: $codexDuplicate moved to the skill backup (Codex reads .agents\skills)"
  }
  foreach ($t in $skillHomes) {
    $dest = Join-Path $t 'fallout4-forge'
    if (Test-Path $dest) { Move-SkillToBackup $dest $backupRoot }
    Copy-Item -Recurse $skillSrc $dest
    Write-Host "skill: $dest"
  }
}

Step 'doctor'
& $vpy -m f4forge doctor | Out-Null
Write-Host "doctor exit code: $LASTEXITCODE (0 = ready; run f4forge doctor --pretty for details)"
Write-Host 'Done. Next: f4forge papyrus sources build, then f4forge index'
