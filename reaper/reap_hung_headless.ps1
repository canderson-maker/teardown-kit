<#
.SYNOPSIS
    Kill headless agent runs that finished their work and then hung at exit.

.DESCRIPTION
    A scheduled headless run is supposed to print its result and exit. Some
    do not. The work completes, the transcript ends with a final message,
    and the process sits there holding memory and a session slot forever.
    Nothing else notices, because from the outside a hung run and a long
    run look identical.

    Two conditions are required before anything is killed, and they are
    both narrow on purpose:

      1. The executable lives under the headless runtime directory
         (-HeadlessRoot). Editor extensions and desktop apps ship the same
         binary name from different locations, and they are not targets.
      2. The command line contains the headless marker (-CommandLineMarker).
         An interactive terminal session never carries it.

    Plus an age gate. Set -MaxAgeMinutes above the longest run you ever
    legitimately expect. If you later add a lane that genuinely runs for
    hours, give it a different entry point rather than widening this cap
    for everything.

    Every decision is logged, including the sweeps that find nothing. A
    reaper you cannot audit is a reaper you will eventually be afraid of.

.EXAMPLE
    powershell -NoProfile -File reaper\reap_hung_headless.ps1 -DryRun

    Prints and logs what it WOULD kill. Run this first. Always.

.NOTES
    Windows only. See reap_hung_headless.sh for the POSIX sketch.
#>

param(
    # Above the longest run you legitimately expect, with room to spare.
    [int]$MaxAgeMinutes = 90,

    # The headless runtime directory. Confirm yours with:
    #   Get-CimInstance Win32_Process -Filter "Name = 'claude.exe'" |
    #     Select-Object ProcessId, ExecutablePath
    [string]$HeadlessRoot = (Join-Path $env:APPDATA 'Claude\claude-code'),

    [string]$ProcessName = 'claude.exe',

    # The headless marker. Interactive sessions do not carry it.
    [string]$CommandLineMarker = '--output-format stream-json',

    # Optional second sweep for orphaned helper processes your runs spawn
    # (a bridge, an MCP server, a sidecar). Matched against the command
    # line, and killed only when the PARENT is already gone. Empty skips
    # the sweep entirely, which is the default because a wrong pattern
    # here is the one way this script can hurt you.
    [string]$HelperCommandLineMatch = '',
    [string]$HelperProcessName = 'python%',

    # Resolved in the body: see the note in lane\run_lane.ps1 about
    # $PSScriptRoot and parameter defaults.
    [string]$LogPath,

    # Log the decisions, kill nothing.
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ($PSVersionTable.PSEdition -eq 'Core' -and -not $IsWindows) {
    Write-Error 'This script uses Win32_Process and is Windows only. See reap_hung_headless.sh.'
    exit 1
}

if (-not $LogPath) { $LogPath = Join-Path $PSScriptRoot '..\data\reaper.log' }
$logDir = Split-Path -Parent $LogPath
try {
    if ($logDir -and -not (Test-Path $logDir)) {
        New-Item -ItemType Directory -Force $logDir | Out-Null
    }
} catch {
    # A reaper that cannot open its log must still reap. It just says so.
    Write-Warning "could not create the log directory: $($_.Exception.Message)"
}

function Write-Log([string]$message) {
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $message
    Write-Host $line
    try {
        Add-Content -Path $LogPath -Value $line -Encoding utf8 -ErrorAction Stop
    } catch {
        Write-Warning "log write failed: $($_.Exception.Message)"
    }
}

function Stop-Target($proc, [double]$ageMin, [string]$what) {
    if ($DryRun) {
        Write-Log ('DRY RUN would reap {0} pid {1}, age {2:N0} min' -f $what, $proc.ProcessId, $ageMin)
        return $true
    }
    try {
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
    } catch {
        # Usually the process exited on its own between the scan and the
        # kill, which is a normal race, not an incident. Logged either way.
        Write-Log ('could not kill {0} pid {1}: {2}' -f $what, $proc.ProcessId, $_.Exception.Message)
        return $false
    }
    Write-Log ('reaped {0} pid {1}, age {2:N0} min' -f $what, $proc.ProcessId, $ageMin)
    return $true
}

$now = Get-Date
$reaped = 0

try {
    $candidates = Get-CimInstance Win32_Process -Filter "Name = '$ProcessName'" -ErrorAction Stop
} catch {
    Write-Log "process enumeration failed: $($_.Exception.Message)"
    exit 1
}

foreach ($p in $candidates) {
    if (-not $p.ExecutablePath -or -not $p.ExecutablePath.StartsWith($HeadlessRoot)) { continue }
    if (-not $p.CommandLine -or $p.CommandLine -notmatch [regex]::Escape($CommandLineMarker)) { continue }
    if (-not $p.CreationDate) { continue }  # unknown age is not an old age
    $ageMin = ($now - $p.CreationDate).TotalMinutes
    if ($ageMin -lt $MaxAgeMinutes) { continue }
    if (Stop-Target $p $ageMin $ProcessName) { $reaped++ }
}

if ($HelperCommandLineMatch) {
    $helpers = $null
    try {
        $helpers = Get-CimInstance Win32_Process -Filter "Name like '$HelperProcessName'" -ErrorAction Stop
    } catch {
        Write-Log "helper enumeration failed: $($_.Exception.Message)"
    }
    foreach ($p in $helpers) {
        if (-not $p) { continue }
        if (-not $p.CommandLine -or $p.CommandLine -notmatch $HelperCommandLineMatch) { continue }
        if (-not $p.CreationDate) { continue }
        $ageMin = ($now - $p.CreationDate).TotalMinutes
        if ($ageMin -lt $MaxAgeMinutes) { continue }
        # Only orphans. A helper whose parent is alive is doing its job.
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($p.ParentProcessId)" -ErrorAction SilentlyContinue
        if ($parent) { continue }
        if (Stop-Target $p $ageMin 'orphaned helper') { $reaped++ }
    }
}

if ($reaped -eq 0) { Write-Log 'sweep clean, nothing to reap' }
