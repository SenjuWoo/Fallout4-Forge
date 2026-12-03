[CmdletBinding()]
param(
  [switch]$RemoveHome,
  [switch]$KeepSkill,
  [switch]$Force
)
# Removes the launcher, the user PATH entry and the skill copies. The checkout, its .venv and the tools folder stay.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$forgeHome = $env:F4FORGE_HOME
if (-not $forgeHome) { $forgeHome = Join-Path $env:LOCALAPPDATA 'Fallout4Forge' }
$binDir = Join-Path $forgeHome 'bin'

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

# Deploy and CKPE receipts that still list files in the game: deleting them orphans those files and their backups.
function Get-LiveReceipts([string]$HomeDir) {
  $found = @()
  $deploy = Join-Path $HomeDir 'deploy'
  if (Test-Path $deploy) { $found += @(Get-ChildItem -Path $deploy -Filter '*.json' -File | ForEach-Object { $_.FullName }) }
  $ckpe = Join-Path $HomeDir 'ckpe-receipt.json'
  if (Test-Path $ckpe) { $found += $ckpe }
  return $found
}

# Checked before anything is removed, so a stop here leaves the install as it was.
if ($RemoveHome -and -not $Force) {
  $live = @(Get-LiveReceipts $forgeHome)
  if ($live.Count -gt 0) {
    Write-Host ("-RemoveHome stopped: these receipts still own files in the game: {0}. Run f4forge undeploy --approve and f4forge ck ckpe-uninstall --approve first, or add -Force to delete them anyway." -f ($live -join ', '))
    exit 1
  }
}

Update-UserPath -Remove $binDir | Out-Null
if (Test-Path $binDir) { Remove-Item -Recurse -Force $binDir }
Write-Host 'launcher and PATH entry removed'

if (-not $KeepSkill) {
  $homes = @(
    (Join-Path $env:LOCALAPPDATA 'hermes\skills'),
    (Join-Path $env:USERPROFILE '.claude\skills'),
    (Join-Path $env:USERPROFILE '.codex\skills'),
    (Join-Path $env:USERPROFILE '.agents\skills'),
    (Join-Path $env:USERPROFILE '.grok\skills'),
    (Join-Path $env:USERPROFILE '.kimi-code\skills'),
    (Join-Path $env:USERPROFILE '.kimi\skills')
  )
  foreach ($h in $homes) {
    $t = Join-Path $h 'fallout4-forge'
    $skill = Join-Path $t 'SKILL.md'
    if ((Test-Path $skill) -and ((Get-Content $skill -Raw) -match 'name: fallout4-forge')) {
      Remove-Item -Recurse -Force $t
      Write-Host "skill removed: $t"
    }
  }
}

if ($RemoveHome -and (Test-Path $forgeHome)) {
  Remove-Item -Recurse -Force $forgeHome
  Write-Host "forge home removed: $forgeHome"
} else {
  Write-Host "kept config, caches, index and worker in $forgeHome (use -RemoveHome to delete)"
}
Write-Host "the checkout and its .venv stay in $root; the tools folder is untouched"
