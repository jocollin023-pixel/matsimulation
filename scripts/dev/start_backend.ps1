<#
.SYNOPSIS
  Start the Django REST backend for local development.

.DESCRIPTION
  Runs from the project root with the backend virtual environment.
  Checks that MongoDB is reachable first (start it with start_mongodb.ps1).
  With -Init it also creates the database indexes and loads the default
  catalog. Both steps are idempotent and safe to repeat.
  Stop the server with Ctrl+C.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\dev\start_backend.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\dev\start_backend.ps1 -Init -Port 8000
#>
param(
    [int]$Port = 8000,
    [string]$BindHost = "127.0.0.1",
    [switch]$Init
)

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$python = Join-Path $root ".venv-backend\Scripts\python.exe"
$manage = Join-Path $root "backend\manage.py"

if (-not (Test-Path $python)) {
    throw "Backend virtual environment not found at $python. See README.md (Setup)."
}
Set-Location $root

# Fail fast with a clear message if MongoDB is not running.
& $python -c "import os, sys, pymongo; uri = os.environ.get('MONGODB_URI', 'mongodb://localhost:27017'); pymongo.MongoClient(uri, serverSelectionTimeoutMS=3000).admin.command('ping')" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "MongoDB is not reachable. Start it first: powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1"
}

# Development convenience: use the local jobflow-remote dev project (setup_jobflow_remote_dev.py)
# unless a project is configured explicitly (environment or .env).
$devFolder = Join-Path $env:LOCALAPPDATA "materials_platform\jfremote"
$envFile = Join-Path $root ".env"
$configured = $env:JOBFLOW_REMOTE_PROJECT -or ((Test-Path $envFile) -and (Select-String -Path $envFile -Pattern '^\s*JOBFLOW_REMOTE_PROJECT\s*=\s*\S' -Quiet))
if (-not $configured -and (Test-Path (Join-Path $devFolder "mp_dev.yaml"))) {
    $env:JOBFLOW_REMOTE_PROJECT = "mp_dev"
    $env:JOBFLOW_REMOTE_PROJECTS_FOLDER = $devFolder
    Write-Host "Using the development jobflow-remote project 'mp_dev' (no Runner: submitted jobs stay queued)."
} elseif (-not $configured) {
    Write-Host "Note: no jobflow-remote project configured; submissions will need recovery. Run scripts\dev\setup_jobflow_remote_dev.py first."
}

if ($Init) {
    Write-Host "Creating indexes and loading the catalog..."
    & $python $manage setup_indexes
    if ($LASTEXITCODE -ne 0) { throw "setup_indexes failed." }
    & $python $manage seed_catalog
    if ($LASTEXITCODE -ne 0) { throw "seed_catalog failed." }
}

Write-Host "Backend API on http://${BindHost}:${Port}/api/v1/ (health: /api/v1/health/). Ctrl+C to stop."
& $python $manage runserver "${BindHost}:${Port}"
