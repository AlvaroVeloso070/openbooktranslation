<#
.SYNOPSIS
OpenBookTranslation installer for Windows (Windows PowerShell 5.1 and PowerShell 7).

.DESCRIPTION
    powershell -ExecutionPolicy Bypass -c "irm https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.ps1 | iex"

1. Installs uv (https://docs.astral.sh/uv/) with Astral's installer when it is missing.
2. Installs the app with `uv tool install --python 3.12` (uv downloads its own Python).
3. Records the installation in the data folder (install.json), so the app may update itself
   when you allow it.
4. Adds the app to the Start menu and the desktop (`obt shortcuts install`), then opens it.

Running it again upgrades the app in place; your books stay where they are.

When the script is downloaded and run as a file, it takes -With, -NoLaunch and -NoDesktop.
With the one-liner, set OBT_INSTALL_WITH (e.g. "pdf,qa"), OBT_NO_LAUNCH=1 or OBT_NO_DESKTOP=1
first. OBT_INSTALL_SPEC overrides what is installed (e.g. a wheel file, for testing).

.PARAMETER With
Optional features, comma-separated: pdf (PDF import), qa (language check).

.PARAMETER NoLaunch
Do not open the app at the end.

.PARAMETER NoDesktop
No icon on the desktop (the Start menu entry is always added).
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute(
    'PSAvoidUsingWriteHost', '', Justification = 'An interactive installer talks to the user.')]
param (
    [string]$With = $env:OBT_INSTALL_WITH,
    [switch]$NoLaunch,
    [switch]$NoDesktop
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$skipLaunch = $NoLaunch -or ($env:OBT_NO_LAUNCH -eq '1')
$skipDesktop = $NoDesktop -or ($env:OBT_NO_DESKTOP -eq '1')

$RepoUrl = 'https://github.com/AlvaroVeloso070/openbooktranslation'
$UvInstaller = 'https://astral.sh/uv/install.ps1'
$PythonVersion = '3.12'

if ($With -and ($With -notmatch '^[a-z,]+$')) {
    throw "-With takes names such as pdf,qa (got: $With)"
}

function Find-Uv {
    $command = Get-Command -Name 'uv' -CommandType Application -ErrorAction SilentlyContinue
    if ($command) {
        return @($command)[0].Source
    }
    $candidates = @(
        (Join-Path -Path $env:USERPROFILE -ChildPath '.local\bin\uv.exe'),
        (Join-Path -Path $env:USERPROFILE -ChildPath '.cargo\bin\uv.exe')
    )
    if ($env:XDG_BIN_HOME) {
        $candidates = @((Join-Path -Path $env:XDG_BIN_HOME -ChildPath 'uv.exe')) + $candidates
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    return $null
}

function Assert-Success {
    param ([string]$What)
    if ($LASTEXITCODE -ne 0) {
        throw "$What failed (exit code $LASTEXITCODE)"
    }
}

$uv = Find-Uv
if (-not $uv) {
    Write-Host 'Installing uv, the tool that installs and updates OpenBookTranslation...'
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm $UvInstaller | iex"
    Assert-Success -What 'Installing uv'
    $uv = Find-Uv
    if (-not $uv) {
        throw 'uv was installed but cannot be found; open a new terminal and run this again'
    }
}
Write-Host "Using uv at $uv"

if ($env:OBT_INSTALL_SPEC) {
    $spec = $env:OBT_INSTALL_SPEC
} elseif ($With) {
    $spec = "openbooktranslation[$With]"
} else {
    $spec = 'openbooktranslation'
}

Write-Host "Installing $spec (this can take a few minutes the first time)..."
& $uv tool install --python $PythonVersion --upgrade $spec
Assert-Success -What 'uv tool install'

$binDir = (& $uv tool dir --bin | Out-String).Trim()
Assert-Success -What 'uv tool dir --bin'
$toolDir = (& $uv tool dir | Out-String).Trim()
Assert-Success -What 'uv tool dir'
$obt = Join-Path -Path $binDir -ChildPath 'obt.exe'
if (-not (Test-Path -LiteralPath $obt -PathType Leaf)) {
    throw "the installation finished but $obt is missing"
}

& $obt record-install --uv-path $uv --tool-dir $toolDir | Out-Null
Assert-Success -What 'obt record-install'
if ($skipDesktop) {
    & $obt shortcuts install --no-desktop
} else {
    & $obt shortcuts install --desktop
}
Assert-Success -What 'obt shortcuts install'

$version = ((& $obt --version | Out-String).Trim() -split ' ')[-1]
Write-Host ''
Write-Host "OpenBookTranslation $version is installed."
Write-Host "Start it from the Start menu, or with: `"$obt`" launch"
Write-Host "Remove it with: `"$obt`" uninstall"
Write-Host "More: $RepoUrl"

if (-not $skipLaunch) {
    Write-Host 'Opening it in your browser...'
    $gui = Join-Path -Path $binDir -ChildPath 'obt-app.exe'
    if (Test-Path -LiteralPath $gui -PathType Leaf) {
        Start-Process -FilePath $gui
    } else {
        Start-Process -FilePath $obt -ArgumentList 'launch' -WindowStyle Minimized
    }
}
