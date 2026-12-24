<#
.SYNOPSIS
  Small helper for the ERITAS API: status, build log, environment settings, redeploy and import.

.DESCRIPTION
  The API key is read from the ERITAS_API_KEY environment variable of THIS PowerShell window
  (or asked for without echo). It is never printed, never written to a file and never put in a URL.
  Every action that changes something shows what it will do and waits for a confirmation word.

  Set the key once per window (do not paste it into chat or commit it):
      $env:ERITAS_API_KEY = Read-Host 'ERITAS API key'

  Read-only actions:
      .\scripts\eritas.ps1 me
      .\scripts\eritas.ps1 projects
      .\scripts\eritas.ps1 status <slug>        # status and the end of the build log
      .\scripts\eritas.ps1 watch <slug>         # poll every 10 s until running or error
      .\scripts\eritas.ps1 repo <slug>          # ERITAS-managed repo and whether it is in sync
      .\scripts\eritas.ps1 env <slug>           # setting NAMES only; add -ShowValues to see values
      .\scripts\eritas.ps1 inspect <repo_url> -Branch master

  Actions that change something (each asks you to type a word first):
      .\scripts\eritas.ps1 redeploy <slug>
      .\scripts\eritas.ps1 set-env <slug> -Set 'KEY=value','OTHER=value' [-NoRedeploy]
      .\scripts\eritas.ps1 import <repo_url> -Name 'SDA Toolbox' -Slug sda_toolbox -Branch master -EnvFile .\eritas.env.txt -GithubUsername <you>

  Keep an EnvFile (lines of KEY=VALUE, # for comments) outside the repository. set-env sends the
  current settings plus your changes, because the API replaces the whole set. A blank secret keeps
  its current value.
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('help', 'me', 'projects', 'status', 'watch', 'repo', 'env', 'inspect', 'import', 'redeploy', 'set-env')]
    [string]$Action = 'help',
    [Parameter(Position = 1)] [string]$Target,
    [string]$Name,
    [string]$Slug,
    [string]$Branch,
    [string]$GithubUsername,
    [string]$EnvFile,
    [string[]]$Set,
    [switch]$NoRedeploy,
    [switch]$ShowValues
)

$ErrorActionPreference = 'Stop'
$Base = 'https://data-eritas.eha.im/api'

function Get-ApiKey {
    if ($env:ERITAS_API_KEY) { return $env:ERITAS_API_KEY }
    $secure = Read-Host 'ERITAS API key (not shown)' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

$script:Key = Get-ApiKey

function Invoke-Eritas {
    param([string]$Method, [string]$Path, $Body)
    $headers = @{ Authorization = ('Bearer ' + $script:Key) }
    try {
        if ($null -ne $Body) {
            $json = ConvertTo-Json $Body -Depth 8
            return Invoke-RestMethod -Method $Method -Uri ($Base + $Path) -Headers $headers -ContentType 'application/json' -Body $json
        }
        return Invoke-RestMethod -Method $Method -Uri ($Base + $Path) -Headers $headers
    }
    catch {
        $code = 0
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        $hint = switch ($code) {
            401 { 'the key is wrong, expired or cancelled' }
            403 { 'the key scope or your access does not allow this' }
            429 { 'too many calls; wait a minute and retry' }
            default { 'request failed' }
        }
        Write-Host ('ERITAS answered ' + $code + ': ' + $hint) -ForegroundColor Red
        exit 1
    }
}

function Confirm-Word {
    param([string]$Word)
    $answer = Read-Host ('Type ' + $Word + ' to continue, anything else cancels')
    if ($answer -cne $Word) { Write-Host 'Cancelled. Nothing was changed.'; exit 0 }
}

function Require-Target {
    param([string]$What)
    if (-not $Target) { Write-Host ('Give the ' + $What + ' after the action.') -ForegroundColor Red; exit 1 }
}

function ConvertTo-Table {
    param($Obj)
    $table = [ordered]@{}
    if ($null -eq $Obj) { return $table }
    if ($Obj.PSObject.Properties.Name -contains 'env') { $Obj = $Obj.env }
    foreach ($p in $Obj.PSObject.Properties) { $table[$p.Name] = [string]$p.Value }
    return $table
}

function Read-EnvFile {
    param([string]$Path)
    $table = [ordered]@{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#')) { continue }
        $i = $t.IndexOf('=')
        if ($i -lt 1) { continue }
        $k = $t.Substring(0, $i).Trim()
        $v = $t.Substring($i + 1).Trim()
        if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        $table[$k] = $v
    }
    return $table
}

function Show-Status {
    param($Result)
    Write-Host ('Status: ' + $Result.status)
    $shown = $false
    foreach ($p in $Result.PSObject.Properties) {
        if ($p.Name -match 'log' -and $p.Value -is [string]) {
            $lines = $p.Value -split "`r?`n"
            $tail = $lines | Select-Object -Last 40
            Write-Host ('--- end of ' + $p.Name + ' (last ' + @($tail).Count + ' lines) ---')
            $tail | ForEach-Object { Write-Host $_ }
            $shown = $true
        }
    }
    if (-not $shown) { Write-Host 'No build log field in the answer.' }
}

function Watch-Project {
    param([string]$Project)
    for ($i = 0; $i -lt 60; $i++) {
        $r = Invoke-Eritas -Method GET -Path ('/projects/' + $Project + '/import-status')
        Write-Host ((Get-Date -Format 'HH:mm:ss') + '  ' + $r.status)
        if ($r.status -eq 'running') { Show-Status $r; return }
        if ($r.status -eq 'error') { Show-Status $r; return }
        Start-Sleep -Seconds 10
    }
    Write-Host 'Still building after 10 minutes. Run the status action later.'
}

switch ($Action) {
    'help' { Get-Help $PSCommandPath -Detailed }
    'me' {
        $r = Invoke-Eritas -Method GET -Path '/auth/me'
        $r | ConvertTo-Json -Depth 4
    }
    'projects' {
        $r = Invoke-Eritas -Method GET -Path '/projects'
        $r | ConvertTo-Json -Depth 4
    }
    'status' {
        Require-Target 'project slug'
        Show-Status (Invoke-Eritas -Method GET -Path ('/projects/' + $Target + '/import-status'))
    }
    'watch' {
        Require-Target 'project slug'
        Watch-Project $Target
    }
    'repo' {
        Require-Target 'project slug'
        (Invoke-Eritas -Method GET -Path ('/projects/' + $Target + '/repo')) | ConvertTo-Json -Depth 4
    }
    'env' {
        Require-Target 'project slug'
        $current = ConvertTo-Table (Invoke-Eritas -Method GET -Path ('/projects/' + $Target + '/env'))
        foreach ($k in $current.Keys) {
            if ($ShowValues) { Write-Host ($k + ' = ' + $current[$k]) }
            elseif ($current[$k] -eq '') { Write-Host ($k + '  (blank)') }
            else { Write-Host ($k + '  (set)') }
        }
        if ($current.Count -eq 0) { Write-Host 'No settings returned.' }
    }
    'inspect' {
        Require-Target 'repository URL'
        $body = @{ repo_url = $Target; branch = $(if ($Branch) { $Branch } else { $null }); token = $null }
        (Invoke-Eritas -Method POST -Path '/projects/import/inspect' -Body $body) | ConvertTo-Json -Depth 6
    }
    'redeploy' {
        Require-Target 'project slug'
        Write-Host ('This pulls the latest code for ' + $Target + ', rebuilds and restarts it.')
        Confirm-Word 'REDEPLOY'
        Invoke-Eritas -Method POST -Path ('/projects/' + $Target + '/redeploy') | Out-Null
        Watch-Project $Target
    }
    'set-env' {
        Require-Target 'project slug'
        if (-not $Set -or $Set.Count -eq 0) { Write-Host 'Give at least one -Set ''KEY=value''.' -ForegroundColor Red; exit 1 }
        $current = ConvertTo-Table (Invoke-Eritas -Method GET -Path ('/projects/' + $Target + '/env'))
        $changed = @()
        foreach ($pair in $Set) {
            $i = $pair.IndexOf('=')
            if ($i -lt 1) { Write-Host ('Skipping "' + $pair + '": use KEY=value.') -ForegroundColor Yellow; continue }
            $k = $pair.Substring(0, $i).Trim()
            $v = $pair.Substring($i + 1)
            if ($current.Contains($k)) { $changed += ($k + '  (changed)') } else { $changed += ($k + '  (new)') }
            $current[$k] = $v
        }
        Write-Host ('Settings that will change on ' + $Target + ' (values are not shown):')
        $changed | ForEach-Object { Write-Host ('  ' + $_) }
        Write-Host ('The other ' + ($current.Count - $changed.Count) + ' settings are sent back as they are.')
        if ($NoRedeploy) { Write-Host 'The app will NOT restart now; it picks them up at its next redeploy.' }
        else { Write-Host 'Saving restarts the app.' }
        Confirm-Word 'SAVE'
        $body = @{ env = $current; redeploy = (-not $NoRedeploy) }
        Invoke-Eritas -Method PUT -Path ('/projects/' + $Target + '/env') -Body $body | Out-Null
        if (-not $NoRedeploy) { Watch-Project $Target }
        else { Write-Host 'Saved.' }
    }
    'import' {
        Require-Target 'repository URL'
        if (-not $Name -or -not $Slug) { Write-Host 'Give -Name and -Slug (lowercase letters, numbers, underscores).' -ForegroundColor Red; exit 1 }
        if ($Slug -cnotmatch '^[a-z0-9_]+$') { Write-Host 'Slug may only use lowercase letters, numbers and underscores.' -ForegroundColor Red; exit 1 }
        $envTable = [ordered]@{}
        if ($EnvFile) { $envTable = Read-EnvFile $EnvFile }
        $gh = $GithubUsername
        if (-not $gh) {
            $me = Invoke-Eritas -Method GET -Path '/auth/me'
            if ($me.github_username) { $gh = [string]$me.github_username }
        }
        if (-not $gh) { $gh = Read-Host 'GitHub username to make admin of the new repo' }
        $inspect = Invoke-Eritas -Method POST -Path '/projects/import/inspect' -Body @{ repo_url = $Target; branch = $(if ($Branch) { $Branch } else { $null }); token = $null }
        Write-Host '--- what ERITAS found in the repository ---'
        $inspect | ConvertTo-Json -Depth 6
        Write-Host '--- this import ---'
        Write-Host ('Name:             ' + $Name)
        Write-Host ('Slug (subdomain): ' + $Slug)
        Write-Host ('Repository:       ' + $Target)
        Write-Host ('Branch:           ' + $(if ($Branch) { $Branch } else { '(default)' }))
        Write-Host ('GitHub admin:     ' + $gh)
        Write-Host ('Settings (' + $envTable.Count + ', values hidden): ' + (($envTable.Keys) -join ', '))
        Write-Host 'This creates and publishes a hosted copy of the app.'
        Confirm-Word 'IMPORT'
        $body = @{ repo_url = $Target; name = $Name; slug = $Slug; branch = $(if ($Branch) { $Branch } else { $null }); token = $null; env = $envTable; github_username = $gh }
        Invoke-Eritas -Method POST -Path '/projects/import' -Body $body | Out-Null
        Watch-Project $Slug
    }
}
