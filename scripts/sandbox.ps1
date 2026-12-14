<#
.SYNOPSIS
  Start, stop and inspect the SDA Toolbox sandbox (a second copy of the app for testing).

.DESCRIPTION
  The sandbox runs next to the live app and is opened the same way:
      live     http://localhost:3000   (API http://localhost:8000)
      sandbox  http://localhost:3001   (API http://localhost:8001)
  It has its own job history and login data, so nothing done there counts toward the live success rate,
  incidents or reports, and its alerts are switched off. It uses the same accounts as the live app (read from the same database).

  This script only ever touches the two sandbox services and the two sandbox volumes. It never runs
  "docker compose down" and never removes a live volume.

.EXAMPLE
  .\scripts\sandbox.ps1 up        # build and start the sandbox
  .\scripts\sandbox.ps1 logs      # follow the sandbox API log
  .\scripts\sandbox.ps1 down      # stop it, keep its data
  .\scripts\sandbox.ps1 reset     # stop it and delete the sandbox's own jobs and login data
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('up', 'down', 'logs', 'status', 'reset', 'rebuild')]
    [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Project = 'toolbox'
$Services = @('app-sandbox', 'frontend-sandbox')
$SandboxVolumes = @("${Project}_sandbox-job-tracker-logs", "${Project}_sandbox-job-tracker-data")

$ComposeFiles = @('-f', 'docker-compose.yml')
if (Test-Path 'docker-compose.override.yml') { $ComposeFiles += @('-f', 'docker-compose.override.yml') }
$ComposeFiles += @('-f', 'docker-compose.sandbox.yml')

function Invoke-Compose {
    & docker compose -p $Project @ComposeFiles @args
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($args -join ' ') failed (exit code $LASTEXITCODE)." }
}

function Test-DockerReady {
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) { throw 'Docker is not running. Start Docker Desktop and try again.' }
}

function Test-VolumeExists([string]$Name) {
    & docker volume inspect $Name *> $null
    return ($LASTEXITCODE -eq 0)
}

Test-DockerReady

switch ($Action) {
    { $_ -in 'up', 'rebuild' } {
        if (-not (Test-Path '.env')) {
            Write-Warning 'There is no .env file, so the sandbox has no database settings. Database tools will not work.'
        }
        if (-not (Test-Path '.env.sandbox')) {
            Write-Warning 'No .env.sandbox: the sandbox uses the SAME database as the live app. Tools that write to the database would write live data. See sandbox.env.example to point it at a copy.'
        }
        # The local database must be up. This only starts it if it is not already running.
        $dbState = (& docker inspect -f '{{.State.Health.Status}}' sda-toolbox-db 2>$null)
        if ($dbState -ne 'healthy') {
            Write-Host 'Starting the local database first...'
            Invoke-Compose up -d --no-recreate db
        }
        $build = @('--build')
        if ($Action -eq 'rebuild') { $build = @('--build', '--force-recreate') }
        # --no-deps: never touch the live app or the database, only the two sandbox services.
        Invoke-Compose up -d --no-deps @build @Services
        Write-Host ''
        Write-Host 'Sandbox is starting.'
        Write-Host '  Open:  http://localhost:3001   (orange SANDBOX strip at the top)'
        Write-Host '  API:   http://localhost:8001/docs'
        Write-Host 'Sign in with your live account. Runs here do not count toward the live metrics.'
        Write-Host 'If sign-in does not work, check:  .\scripts\sandbox.ps1 logs'
    }
    'down' {
        Invoke-Compose stop @Services
        Invoke-Compose rm -f @Services
        Write-Host 'Sandbox stopped. Its jobs and login data are kept; "up" starts it again.'
    }
    'logs' {
        Invoke-Compose logs -f --tail 100 app-sandbox
    }
    'status' {
        Invoke-Compose ps @Services
    }
    'reset' {
        Write-Host 'This deletes the SANDBOX job history, incidents, sessions and login data.'
        Write-Host 'The live app, its data and the database are not touched.'
        $answer = Read-Host 'Type yes to continue'
        if ($answer -ne 'yes') { Write-Host 'Cancelled.'; return }
        Invoke-Compose stop @Services
        Invoke-Compose rm -f @Services
        foreach ($volume in $SandboxVolumes) {
            if (Test-VolumeExists $volume) {
                & docker volume rm $volume | Out-Null
                Write-Host "Removed $volume"
            }
        }
        Write-Host 'Done. Run ".\scripts\sandbox.ps1 up" to start a clean sandbox.'
    }
}
