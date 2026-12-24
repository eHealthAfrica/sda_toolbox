<#
.SYNOPSIS
  Shrinks the Docker database to a test database that holds only some states (default: Kebbi, Sokoto, Borno, Kano, Zamfara).

.DESCRIPTION
  Works on the db container (sda-toolbox-db). The full database is never changed until you choose to, and every step
  can be stopped after:

    inspect   Read-only. Lists every table, what would be done to it, and how many rows would be kept.
    build     Creates <DB>_subset beside the original: tables, the wanted rows, indexes and constraints, then checks the
              row counts. The original is only read. Needs enough free disk for the small copy.
    swap      Stops the app, renames the original to <DB>_full and the new one to <DB>, and starts the app again. The
              app's .env does not change. Reversible: rename them back.
    dropfull  Deletes <DB>_full for good, which frees the space inside the Docker volume. Asks you to type DROP.

  A table that has a state column (statename) is filtered on it. A table with no state column but a foreign key to a
  filtered table is filtered through that key. A small table with neither is copied whole. A large one with neither is
  never guessed: inspect lists it and build refuses until you decide with -CopyWhole or -EmptyTables.

  Run dropfull only once the online server is checked to hold every table and row you still need. Docker Desktop on
  Windows does not shrink its disk file when data is deleted, so the space on your drive comes back only after that
  disk image is compacted (Docker Desktop > Settings > Resources > Disk image, or compact the VHDX).

.EXAMPLE
  .\scripts\subset-test-db.ps1 inspect
  .\scripts\subset-test-db.ps1 build
  .\scripts\subset-test-db.ps1 build -Force -CopyWhole "public.some_large_lookup" -EmptyTables "public.huge_log"
  .\scripts\subset-test-db.ps1 swap
  .\scripts\subset-test-db.ps1 dropfull
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('inspect', 'build', 'swap', 'dropfull')]
    [string]$Action = 'inspect',
    [string]$States = 'kebbi,sokoto,borno,kano,zamfara',
    [string]$StateColumns = 'statename',
    [double]$MaxWholeMB = 50,
    [string]$CopyWhole = '',
    [string]$EmptyTables = '',
    [string]$Database = '',
    [string]$Container = 'sda-toolbox-db',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Read-EnvValue([string]$name) {
    if (-not (Test-Path '.env')) { return '' }
    foreach ($line in Get-Content '.env') {
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#')) { continue }
        $i = $t.IndexOf('=')
        if ($i -lt 1) { continue }
        if ($t.Substring(0, $i).Trim() -eq $name) { return $t.Substring($i + 1).Trim().Trim('"').Trim("'") }
    }
    return ''
}

# Windows PowerShell 5.1 turns anything a native command writes to stderr into a terminating error while
# ErrorActionPreference is Stop, so native calls whose failure is expected go through here.
function Invoke-Quiet {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $out = & $args[0] @($args | Select-Object -Skip 1) 2>&1; return @{ Code = $LASTEXITCODE; Output = $out } }
    finally { $ErrorActionPreference = $previous }
}

$User = Read-EnvValue 'USER'
if (-not $User) { $User = 'postgres' }
$Password = Read-EnvValue 'PASSWORD'
$Db = if ($Database) { $Database } else { Read-EnvValue 'DB' }
if (-not $Db) { Write-Host 'DB is not set in .env and no -Database was given.' -ForegroundColor Red; exit 1 }
$HostValue = Read-EnvValue 'HOST'
if ($HostValue -and $HostValue -ne 'db') {
    Write-Host "Note: HOST in .env is '$HostValue', not the local db container. This script changes the container database only." -ForegroundColor Yellow
}

$state = Invoke-Quiet docker inspect -f '{{.State.Running}}' $Container
if ($state.Code -ne 0 -or ("$($state.Output)".Trim() -ne 'true')) {
    Write-Host "The container '$Container' is not running. Start it with:  docker compose up -d db" -ForegroundColor Red
    exit 1
}

function Stop-Apps {
    Write-Host 'Stopping the app and the sandbox API so nothing is using the database...' -ForegroundColor Cyan
    Invoke-Quiet docker compose stop app | Out-Null
    Invoke-Quiet docker stop sda-toolbox-api-sandbox | Out-Null
}

if ($Action -eq 'swap') {
    Write-Host "This renames the database '$Db' to '${Db}_full' and puts the trimmed copy '${Db}_subset' in its place." -ForegroundColor Yellow
    if (-not $Force) {
        $answer = Read-Host 'Type SWAP to continue'
        if ($answer -ne 'SWAP') { Write-Host 'Not done.'; exit 0 }
    }
    Stop-Apps
}

$confirm = ''
if ($Action -eq 'dropfull') {
    Write-Host "This deletes '${Db}_full', the complete database, for good." -ForegroundColor Red
    Write-Host 'Only do this once the online server is confirmed to hold every table and row you still need.' -ForegroundColor Red
    $answer = Read-Host 'Type DROP to continue'
    if ($answer -ne 'DROP') { Write-Host 'Nothing was dropped.'; exit 0 }
    $confirm = 'DROP'
}

# Settings go in as environment variables, named only on the docker command line, so the password never appears there.
$env:ACTION = $Action
$env:PGUSER = $User
$env:PGPASSWORD = $Password
$env:SRC_DB = $Db
$env:STATES = $States
$env:STATE_COLS = $StateColumns
$env:MAX_WHOLE_MB = "$MaxWholeMB"
$env:COPY_WHOLE = $CopyWhole
$env:EMPTY_TABLES = $EmptyTables
$env:FORCE = $(if ($Force) { '1' } else { '0' })
$env:CONFIRM = $confirm

try {
    docker cp ".\scripts\subset-test-db.sh" "${Container}:/tmp/subset-test-db.sh"
    if ($LASTEXITCODE -ne 0) { throw 'Could not copy the script into the container.' }

    # The script is copied with whatever line endings Git gave it; bash needs LF.
    $names = @('ACTION', 'PGUSER', 'PGPASSWORD', 'SRC_DB', 'STATES', 'STATE_COLS', 'MAX_WHOLE_MB', 'COPY_WHOLE', 'EMPTY_TABLES', 'FORCE', 'CONFIRM')
    $envArgs = @()
    foreach ($n in $names) { $envArgs += @('-e', $n) }
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    docker exec @envArgs $Container bash -c "tr -d '\r' < /tmp/subset-test-db.sh > /tmp/subset-run.sh && bash /tmp/subset-run.sh"
    $code = $LASTEXITCODE
    $ErrorActionPreference = $previous
}
finally {
    foreach ($n in @('ACTION', 'PGUSER', 'PGPASSWORD', 'SRC_DB', 'STATES', 'STATE_COLS', 'MAX_WHOLE_MB', 'COPY_WHOLE', 'EMPTY_TABLES', 'FORCE', 'CONFIRM')) {
        Remove-Item "Env:$n" -ErrorAction SilentlyContinue
    }
    Invoke-Quiet docker exec $Container rm -f /tmp/subset-test-db.sh /tmp/subset-run.sh | Out-Null
}

if ($Action -eq 'swap') {
    if ($code -eq 0) {
        Write-Host 'Starting the app again...' -ForegroundColor Cyan
        docker compose up -d app
    } else {
        Write-Host 'The swap did not complete, so the app was left stopped. Start it with: docker compose up -d app' -ForegroundColor Yellow
    }
}
if ($Action -eq 'dropfull' -and $code -eq 0) {
    Write-Host 'Space inside the volume is free again. To get it back on your drive, compact the Docker disk image (see the notes at the top of this script).' -ForegroundColor Green
}
if ($Action -eq 'inspect' -and $code -eq 3) {
    Write-Host 'Decide the tables listed above, then run build with -CopyWhole and/or -EmptyTables.' -ForegroundColor Yellow
}
exit $code
