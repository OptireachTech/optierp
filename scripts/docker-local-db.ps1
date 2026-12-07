<#
.SYNOPSIS
  Run OptiERP in Docker against this machine's Postgres (the local `erp` database).

.DESCRIPTION
  Reads SECRET_KEY, DATABASE_URL and MIGRATIONS_DATABASE_URL from backend/.env, points
  them at host.docker.internal, and brings the compose stack up with
  docker-compose.hostdb.yml. The app is then at http://127.0.0.1:8080 (API on :8000,
  mailbox on :8025) with the same data as the local dev stack.

  Stop the local dev stack first (.\dev stop): both want ports 8000 and 8025.

.EXAMPLE
  .\scripts\docker-local-db.ps1            # build the frontend if needed and start
  .\scripts\docker-local-db.ps1 -Build     # rebuild the images first
  .\scripts\docker-local-db.ps1 -Down      # stop the stack (volumes kept)
#>
param([switch]$Build, [switch]$Down)
# docker writes progress to stderr; Windows PowerShell would turn that into errors, so
# failures are judged by exit code instead.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# local.override stops Postgres/Redis publishing ports this machine's own Postgres holds.
$files = @('-f', 'docker-compose.yml', '-f', 'docker-compose.override.yml',
           '-f', 'docker-compose.local.override.yml', '-f', 'docker-compose.hostdb.yml')

function Get-EnvValue([string]$name) {
  $line = Get-Content (Join-Path $root 'backend/.env') | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
  if (-not $line) { throw "backend/.env has no $name" }
  return ($line -split '=', 2)[1].Trim()
}
function Convert-ToDockerHost([string]$url) {
  return $url -replace '@(127\.0\.0\.1|localhost):', '@host.docker.internal:'
}

$env:HOSTDB_SECRET_KEY = Get-EnvValue 'SECRET_KEY'
$env:HOSTDB_DATABASE_URL = Convert-ToDockerHost (Get-EnvValue 'DATABASE_URL')
$env:HOSTDB_MIGRATIONS_URL = Convert-ToDockerHost (Get-EnvValue 'MIGRATIONS_DATABASE_URL')

if ($Down) {
  docker compose @files stop
  return
}
$up = @('up', '-d')
if ($Build) { $up += '--build' }
docker compose @files @up
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

Write-Host ""
Write-Host "OptiERP in Docker (local database)"
Write-Host "  App      http://127.0.0.1:8080"
Write-Host "  API      http://127.0.0.1:8000/docs"
Write-Host "  Mailbox  http://127.0.0.1:8025"
Write-Host "  Use 127.0.0.1, not localhost."
