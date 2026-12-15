#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026  Kevin White
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
#

<#
.SYNOPSIS
    Installs MSYS2 (if needed) and sets it up for Gramps development in
    UCRT64, moving an existing MINGW64 setup over.

.DESCRIPTION
    Windows side of the MSYS2 setup. It installs MSYS2 into -MsysRoot if it
    isn't there, brings it up to date, and then runs setup_msys2_ucrt64.bash
    (next to this script) inside MSYS2 for the remaining steps.

    Steps:
      install   download and install MSYS2 (skipped if already installed)  [admin]
      packages  pacman update, Gramps prerequisites from aio/build.sh, dev
                tools, MINGW64 -> UCRT64 migration, CA bundle fix          [admin]
      system    /tmp mount (fstab), TMP/TEMP in /etc/profile.d             [admin]
      user      ~/.bashrc, ~/.bash_profile, git, VS Code settings of the
                CURRENT Windows user
      venv      <WinTemp>\grampspythonenv, as aio/build.sh makes it

    [admin] steps need an elevated PowerShell when MSYS2 is under
    Program Files. Run user and venv as the user you develop as.

.PARAMETER Machine
    home: MSYS2 in "C:\Program Files\msys64", temp C:\tmp
    work: MSYS2 in C:\msys64, temp C:\temp
    Leave out to detect: an existing install, C:\tmp or C:\temp.

.PARAMETER MsysRoot
    MSYS2 install folder. Overrides -Machine.

.PARAMETER WinTemp
    Windows folder mounted at /tmp in MSYS2. Overrides -Machine.

.PARAMETER Steps
    Steps to run (see above). Default: all.

.PARAMETER GrampsSrc
    Gramps checkout whose aio\build.sh lists the packages.
    Default: C:\gramps_dev\goatgramps_core

.PARAMETER RemoveMingw64
    After migrating, uninstall the MINGW64 packages and drop MINGW64
    VS Code terminal profiles.

.PARAMETER AioPins
    Also install the older pinned package versions aio/build.sh uses. Only
    needed to build the installer (build.sh installs them itself); they can
    stop Gramps starting after an MSYS2 update.

.PARAMETER GitName
    git user.name to set (user step). Optional.

.PARAMETER GitEmail
    git user.email to set (user step). Optional.

.PARAMETER DryRun
    Show what would change; change nothing.

.EXAMPLE
    # Home laptop, elevated PowerShell, machine-wide part:
    .\setup_msys2.ps1 -Machine home -Steps install,packages,system
    # then, logged in as the "gramps" user:
    .\setup_msys2.ps1 -Machine home -Steps user,venv

.EXAMPLE
    # Work laptop, everything as the login user (elevated):
    .\setup_msys2.ps1 -Machine work

.EXAMPLE
    .\setup_msys2.ps1 -Machine home -DryRun
#>
[CmdletBinding()]
param(
    [ValidateSet('home', 'work')]
    [string]$Machine,
    [string]$MsysRoot,
    [string]$WinTemp,
    # Not a ValidateSet: with powershell -File, "packages,system" arrives as
    # one string, so the list is split and checked below.
    [string[]]$Steps = @('all'),
    [string]$GrampsSrc = 'C:\gramps_dev\goatgramps_core',
    [switch]$RemoveMingw64,
    [switch]$AioPins,
    [string]$GitName,
    [string]$GitEmail,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$ValidSteps = @('install', 'packages', 'system', 'user', 'venv', 'all')
$Steps = @($Steps | ForEach-Object { $_ -split '[,\s]+' } | Where-Object { $_ } |
    ForEach-Object { $_.ToLower() })
$badSteps = @($Steps | Where-Object { $ValidSteps -notcontains $_ })
if ($badSteps.Count -gt 0) {
    throw "Unknown step(s): $($badSteps -join ', '). Valid steps: $($ValidSteps -join ', ')"
}
$BashScript = Join-Path $PSScriptRoot 'setup_msys2_ucrt64.bash'
$InstallerUrl = 'https://github.com/msys2/msys2-installer/releases/latest/download/msys2-x86_64-latest.exe'

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Green }
function Write-Note([string]$Text) { Write-Host "    $Text" }

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal $id).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

# ---- Settings ------------------------------------------------------------
$ProgramFilesMsys = Join-Path $env:ProgramFiles 'msys64'
$Presets = @{
    home = @{ Root = $ProgramFilesMsys; Temp = 'C:\tmp' }
    work = @{ Root = 'C:\msys64'; Temp = 'C:\temp' }
}

if (-not $MsysRoot) {
    if ($Machine) {
        $MsysRoot = $Presets[$Machine].Root
    }
    elseif (Test-Path (Join-Path $ProgramFilesMsys 'usr\bin\bash.exe')) {
        $MsysRoot = $ProgramFilesMsys
    }
    else {
        $MsysRoot = 'C:\msys64'
    }
}
$MsysRoot = $MsysRoot.TrimEnd('\')

if (-not $WinTemp) {
    if ($Machine) { $WinTemp = $Presets[$Machine].Temp }
    elseif (Test-Path 'C:\tmp') { $WinTemp = 'C:\tmp' }
    elseif (Test-Path 'C:\temp') { $WinTemp = 'C:\temp' }
    else { $WinTemp = $env:TEMP }
}
$WinTemp = $WinTemp.TrimEnd('\')

if ($Steps -contains 'all') { $Steps = @('install', 'packages', 'system', 'user', 'venv') }
$Bash = Join-Path $MsysRoot 'usr\bin\bash.exe'
$IsAdmin = Test-Admin
$UnderProgramFiles = $MsysRoot.StartsWith($env:ProgramFiles, [StringComparison]::OrdinalIgnoreCase)

Write-Step 'Gramps MSYS2 setup'
Write-Note "MSYS2 root : $MsysRoot"
Write-Note "Win temp   : $WinTemp"
Write-Note "Gramps src : $GrampsSrc"
Write-Note "User       : $env:USERNAME$(if ($IsAdmin) { ' (elevated)' })"
Write-Note "Steps      : $($Steps -join ', ')$(if ($DryRun) { '  (dry run)' })"

$AdminSteps = @('install', 'packages', 'system') | Where-Object { $Steps -contains $_ }
if ($AdminSteps -and -not $IsAdmin -and -not $DryRun -and
    ($UnderProgramFiles -or -not (Test-Path $Bash))) {
    throw ("Steps $($AdminSteps -join ', ') need an elevated PowerShell " +
        "(Run as administrator). Or run only: -Steps user,venv")
}
if (($Steps -contains 'user') -and $IsAdmin) {
    Write-Note ("Note: the user step sets up $env:USERNAME. If you develop as a " +
        "different Windows user, run '-Steps user,venv' again logged in as that user.")
}

if (-not (Test-Path $WinTemp)) {
    if ($DryRun) { Write-Note "[dry-run] would create $WinTemp" }
    else { New-Item -ItemType Directory -Path $WinTemp | Out-Null }
}

# ---- Run bash inside MSYS2 ------------------------------------------------
# Shows the output and returns the exit code; with -Capture returns the output.
# The command goes to bash in an environment variable: Windows PowerShell 5.1
# mangles double quotes inside arguments passed to native programs.
function Invoke-MsysBash([string]$Command, [switch]$Capture) {
    $env:MSYSTEM = 'UCRT64'
    $env:CHERE_INVOKING = '1'
    $env:GD_CMD = $Command
    if ($Capture) { return (& $Bash -lc 'eval $GD_CMD') }
    & $Bash -lc 'eval $GD_CMD' | Out-Host
    return $LASTEXITCODE
}

# ---- Step: install --------------------------------------------------------
if ($Steps -contains 'install') {
    if (Test-Path $Bash) {
        Write-Step "MSYS2 already installed in $MsysRoot"
    }
    elseif ($DryRun) {
        Write-Step "[dry-run] would download $InstallerUrl and install MSYS2 into $MsysRoot"
    }
    else {
        Write-Step "Installing MSYS2 into $MsysRoot"
        $exe = Join-Path $WinTemp 'msys2-x86_64-latest.exe'
        Write-Note "Downloading $InstallerUrl"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $InstallerUrl -OutFile $exe -UseBasicParsing
        $sig = Get-AuthenticodeSignature $exe
        Write-Note "Installer signature: $($sig.Status) ($($sig.SignerCertificate.Subject))"
        $rootArg = $MsysRoot -replace '\\', '/'
        $proc = Start-Process -FilePath $exe -Wait -PassThru -ArgumentList @(
            'in', '--confirm-command', '--accept-messages', '--root', "`"$rootArg`"")
        if ($proc.ExitCode -ne 0 -or -not (Test-Path $Bash)) {
            throw "MSYS2 installer failed (exit code $($proc.ExitCode))"
        }
        Remove-Item $exe -ErrorAction SilentlyContinue
        Write-Note 'First start of the MSYS2 shell (creates the home folder and keys)'
        Invoke-MsysBash 'true' | Out-Null
    }
}

if (-not (Test-Path $Bash)) {
    if ($DryRun) { Write-Step "MSYS2 not installed yet; nothing more to show"; exit 0 }
    throw "MSYS2 not found at $MsysRoot. Run with -Steps install, or pass -MsysRoot."
}

# ---- Core update ----------------------------------------------------------
# An update of the MSYS2 runtime ends the bash process, so the core update
# runs here as its own process before the bash script. Close other MSYS2
# windows first; pacman can't replace the runtime while they are open.
if (($Steps -contains 'packages') -and -not $DryRun) {
    Write-Step 'Updating the MSYS2 core (pacman -Syuu, up to 3 rounds)'
    foreach ($round in 1..3) {
        Invoke-MsysBash 'pacman -Syuu --noconfirm' | Out-Null
        $pending = Invoke-MsysBash 'pacman -Qu 2>/dev/null | wc -l' -Capture
        if ("$($pending | Select-Object -Last 1)".Trim() -eq '0') { break }
    }
}

# ---- Hand over to the bash script ------------------------------------------
$bashSteps = @('packages', 'system', 'user', 'venv') | Where-Object { $Steps -contains $_ }
if (-not $bashSteps) { Write-Step 'Done.'; exit 0 }
if (-not (Test-Path $BashScript)) { throw "Missing $BashScript" }

$env:GD_SCRIPT = $BashScript
$env:GD_WINTEMP = $WinTemp
$env:GD_GRAMPS_SRC = $GrampsSrc
$env:GD_GIT_NAME = $GitName
$env:GD_GIT_EMAIL = $GitEmail
$bashArgs = @()
foreach ($s in $bashSteps) { $bashArgs += "--step $s" }
if ($RemoveMingw64) { $bashArgs += '--remove-mingw64 --yes' }
if ($AioPins) { $bashArgs += '--aio-pins' }
if ($DryRun) { $bashArgs += '--dry-run' }
$extra = ''
if ($GitName) { $extra += ' --git-name "$GD_GIT_NAME"' }
if ($GitEmail) { $extra += ' --git-email "$GD_GIT_EMAIL"' }

$cmd = 'bash "$(cygpath -u "$GD_SCRIPT")" ' + ($bashArgs -join ' ') + $extra
$rc = Invoke-MsysBash $cmd
if ($rc -ne 0) { throw "setup_msys2_ucrt64.bash failed (exit code $rc)" }

Write-Step 'Next'
Write-Note 'Close all MSYS2 windows and VS Code terminals so the /tmp mount takes effect.'
Write-Note 'In each Gramps workspace, recopy environment_create.py from gramps_devutil and run:'
Write-Note '    python environment_create.py --check   then   python environment_create.py'
