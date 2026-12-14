# Refreshes the containerized PostGIS database (the `db` service) from your native Windows Postgres.
#
# Why: the container's copy was made by one earlier dump of the native database. Changes made natively since then
# (for example the `statename` column on settlement_extent) are not in the container, so the app, which reads the
# container (HOST=db in .env), fails with errors such as: column "statename" does not exist.
#
# What it does, in order:
#   1. stops the app, so nothing is reading the container database;
#   2. dumps the native database (localhost:5432) with a throwaway helper container, so no pg_dump install is needed;
#   3. keeps a safety dump of what is in the container now (ehealth_container_before_refresh.dump);
#   4. drops and recreates the container's database, restores the native dump into it, and checks the result;
#   5. starts the app again.
# The native database is only read, never changed.
#
# Before you run it: the native Postgres service must be running on port 5432 (Services > postgresql-x64-18), and
# Docker Desktop must be running. The container's own port is 5433, so both can run at once.
# Run from the repo root (C:\Workspace\DEV\Toolbox) in PowerShell:   .\scripts\refresh-db-from-native.ps1
#
# The native password is read from PASSWORD in .env. If the native install uses a different one:
#   .\scripts\refresh-db-from-native.ps1 -NativePassword "the-native-password"

param(
    [string]$NativePassword = "",
    [string]$NativeUser = "",
    [string]$Database = "",
    # Must match the native server's major version (pg_dump refuses a server newer than itself).
    [string]$PgImage = "postgis/postgis:18-3.6"
)

$ErrorActionPreference = "Stop"

function Read-EnvValue([string]$name) {
    if (-not (Test-Path ".env")) { return "" }
    foreach ($line in Get-Content ".env") {
        $t = $line.Trim()
        if ($t -eq "" -or $t.StartsWith("#")) { continue }
        $i = $t.IndexOf("=")
        if ($i -lt 1) { continue }
        if ($t.Substring(0, $i).Trim() -eq $name) { return $t.Substring($i + 1).Trim().Trim('"').Trim("'") }
    }
    return ""
}

$User = Read-EnvValue "USER"
if (-not $User) { $User = "postgres" }
$Db = Read-EnvValue "DB"
if ($Database) { $Db = $Database }
if (-not $Db) { Write-Host "DB is not set in .env and no -Database was given." -ForegroundColor Red; exit 1 }
$ContainerPassword = Read-EnvValue "PASSWORD"
if (-not $NativePassword) { $NativePassword = $ContainerPassword }
if (-not $NativeUser) { $NativeUser = $User }
$Dump = "ehealth_native.dump"
$Safety = "ehealth_container_before_refresh.dump"

Write-Host "== Step 1: stop the app ==" -ForegroundColor Cyan
docker compose stop app
docker compose up -d db
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    docker compose exec -T db pg_isready -U $User -d postgres | Out-Null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready) { Write-Host "The db container did not become ready. Check: docker compose logs db" -ForegroundColor Red; exit 1 }

Write-Host "== Step 2: dump the native database ($NativeUser@host.docker.internal:5432/$Db) ==" -ForegroundColor Cyan
docker rm -f pg-dump-helper 2>$null | Out-Null
docker run --name pg-dump-helper -e PGPASSWORD=$NativePassword $PgImage pg_dump -h host.docker.internal -p 5432 -U $NativeUser -d $Db --exclude-schema=tiger --exclude-schema=tiger_data --exclude-schema=topology -F c -f "/tmp/$Dump"
if ($LASTEXITCODE -ne 0) {
    Write-Host "pg_dump failed. Is the native Postgres running on port 5432, and is the password right (use -NativePassword)?" -ForegroundColor Red
    docker rm -f pg-dump-helper | Out-Null
    docker compose up -d app
    exit 1
}
docker cp "pg-dump-helper:/tmp/$Dump" ".\$Dump"
docker rm -f pg-dump-helper | Out-Null
if (-not (Test-Path $Dump)) { Write-Host "The dump file was not created." -ForegroundColor Red; docker compose up -d app; exit 1 }
Write-Host "Native dump written to $Dump" -ForegroundColor Green

Write-Host "== Step 3: safety dump of the container's current database ==" -ForegroundColor Cyan
docker compose exec -T db pg_dump -U $User -d $Db -F c -f "/tmp/$Safety"
if ($LASTEXITCODE -eq 0) {
    docker cp "sda-toolbox-db:/tmp/$Safety" ".\$Safety"
    Write-Host "Kept as $Safety" -ForegroundColor Green
} else {
    Write-Host "No safety dump could be made (the container database may be empty). Continuing." -ForegroundColor Yellow
}

Write-Host "== Step 4: recreate the container database and restore ==" -ForegroundColor Cyan
docker compose exec -T db psql -U $User -d postgres -c "DROP DATABASE IF EXISTS $Db WITH (FORCE);"
docker compose exec -T db psql -U $User -d postgres -c "CREATE DATABASE $Db TEMPLATE template0;"
docker cp ".\$Dump" "sda-toolbox-db:/tmp/$Dump"
docker compose exec -T db pg_restore -U $User -d $Db --no-owner --no-privileges "/tmp/$Dump"
if ($LASTEXITCODE -ne 0) {
    Write-Host "pg_restore reported errors (exit code $LASTEXITCODE). Notices about extensions that already exist are harmless;" -ForegroundColor Yellow
    Write-Host "anything that names one of your own tables is not. Read the output above." -ForegroundColor Yellow
}

Write-Host "== Check: the column that was missing ==" -ForegroundColor Cyan
docker compose exec -T db psql -U $User -d $Db -c "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'statename' ORDER BY table_name;"
Write-Host "Public tables and row counts:" -ForegroundColor Cyan
docker compose exec -T db psql -U $User -d $Db -c "SELECT relname AS table_name, n_live_tup AS approx_rows FROM pg_stat_user_tables WHERE schemaname = 'public' ORDER BY relname;"

Write-Host "== Step 5: start the app ==" -ForegroundColor Cyan
docker compose up -d app
Write-Host "Done. If something looks wrong, the previous container database is in $Safety (restore it with pg_restore the same way)." -ForegroundColor Green
