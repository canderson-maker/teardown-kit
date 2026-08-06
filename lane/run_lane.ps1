<#
.SYNOPSIS
    Run one scheduled lane and judge the result honestly.

.DESCRIPTION
    About 80 lines on purpose. Read all of them before you schedule it.

    The judgement is the point. A headless run that exits 0 having
    written nothing is the most common failure mode in an autonomous
    system, and it is invisible unless something checks the artifact. So
    this script separates three outcomes and names them differently:

      exit 0 : the output file was written during this run
      exit 2 : the process failed, timed out, or was killed
      exit 3 : the process succeeded and produced nothing (look here first)
      exit 1 : the lane is misconfigured, nothing ran

.EXAMPLE
    powershell -NoProfile -File lane\run_lane.ps1 -LaneId weekly-research -DryRun
#>

param(
    [Parameter(Mandatory = $true)][string]$LaneId,
    # Resolved in the body, not here: a param block containing a
    # [Parameter()] attribute binds its defaults before $PSScriptRoot is
    # populated, so a path default written here silently comes out empty.
    [string]$SchedulePath,
    [string]$ClaudeCommand = 'claude',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $SchedulePath) { $SchedulePath = Join-Path $PSScriptRoot 'schedule.example.json' }

function Fail([string]$message, [int]$code) {
    # Straight to stderr, no PowerShell error-record decoration, because
    # the reader is usually a scheduled-task log at 06:00.
    [Console]::Error.WriteLine($message)
    exit $code
}

if (-not (Test-Path $SchedulePath)) { Fail "no schedule file at $SchedulePath" 1 }
try {
    $schedule = Get-Content -Raw -Path $SchedulePath | ConvertFrom-Json
} catch {
    Fail "schedule file is not valid JSON: $($_.Exception.Message)" 1
}

$lane = $schedule.lanes | Where-Object { $_.id -eq $LaneId } | Select-Object -First 1
if (-not $lane) {
    $known = ($schedule.lanes | ForEach-Object { $_.id }) -join ', '
    Fail "no lane '$LaneId' in $SchedulePath. Known lanes: $known" 1
}

$promptPath = Join-Path $repoRoot $lane.prompt_file
if (-not (Test-Path $promptPath)) { Fail "prompt file missing: $promptPath" 1 }

$outputPath = Join-Path $repoRoot $lane.output
$transcriptDir = Join-Path $repoRoot $lane.transcript_dir
# The pid suffix is not decoration: two runs starting in the same second
# would otherwise share a filename, and the second would overwrite the
# transcript of the first. Transcripts are never overwritten.
$stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + "-$PID"
$transcript = Join-Path $transcriptDir "$stamp.jsonl"
$stderrLog = Join-Path $transcriptDir "$stamp.stderr.txt"

# Flags move between CLI versions. Confirm yours with: claude --help
$claudeArgs = '-p', '--output-format', 'stream-json', '--verbose'

if ($DryRun) {
    Write-Host "lane        : $($lane.id)"
    Write-Host "prompt      : $promptPath"
    Write-Host "command     : $ClaudeCommand $($claudeArgs -join ' ') < prompt"
    Write-Host "transcript  : $transcript"
    Write-Host "output      : $outputPath"
    Write-Host "timeout     : $($lane.timeout_minutes) min"
    Write-Host 'DRY RUN, nothing started.'
    exit 0
}

# After the dry-run exit on purpose: a dry run must not create directories.
New-Item -ItemType Directory -Force $transcriptDir | Out-Null
New-Item -ItemType Directory -Force (Split-Path -Parent $outputPath) | Out-Null

# Resolve to an absolute path now. Task Scheduler runs with a different
# PATH than your shell, so "it works when I run it" and "it works at
# 06:00" are two separate claims.
$resolved = Get-Command $ClaudeCommand -ErrorAction SilentlyContinue
if (-not $resolved) {
    Fail "'$ClaudeCommand' is not on PATH. Install the CLI or pass -ClaudeCommand with a full path." 1
}
$exePath = if ($resolved.Source) { $resolved.Source } else { $ClaudeCommand }

# The freshness baseline. "The output file exists" is not proof this run
# wrote it; last week's file sitting there is exactly how a dead lane
# looks alive for a month.
$before = if (Test-Path $outputPath) { (Get-Item $outputPath).LastWriteTimeUtc } else { [DateTime]::MinValue }
$started = Get-Date

$proc = Start-Process -FilePath $exePath -ArgumentList $claudeArgs `
    -RedirectStandardInput $promptPath -RedirectStandardOutput $transcript `
    -RedirectStandardError $stderrLog -NoNewWindow -PassThru

# Touching .Handle caches the process handle. Without this line, .ExitCode
# reads as $null after the process ends and every run looks like a failure,
# including the ones that worked. Verified the hard way.
$null = $proc.Handle

# A missing timeout would cast to 0 and kill the run instantly, so an
# unset value gets a real default rather than an accidental one.
$timeoutMin = if ($lane.timeout_minutes) { [int]$lane.timeout_minutes } else { 30 }
if (-not $proc.WaitForExit($timeoutMin * 60 * 1000)) {
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    Fail "lane '$LaneId' exceeded $timeoutMin min and was killed. Transcript: $transcript" 2
}

$code = if ($null -ne $proc.ExitCode) { $proc.ExitCode } else { -1 }
$elapsed = [int]((Get-Date) - $started).TotalSeconds
Write-Host "lane '$LaneId' exited $code after ${elapsed}s. Transcript: $transcript"

if ($code -ne 0) { Fail "lane '$LaneId' failed. Stderr: $stderrLog" 2 }

if (-not (Test-Path $outputPath)) {
    Fail "lane '$LaneId' exited clean but wrote no output at $outputPath" 3
}
$item = Get-Item $outputPath
if ($item.Length -eq 0 -or $item.LastWriteTimeUtc -le $before) {
    Fail "lane '$LaneId' exited clean but its output is empty or stale: $outputPath" 3
}

Write-Host "output written: $outputPath ($($item.Length) bytes), awaiting review."
exit 0
