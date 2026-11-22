<#
.SYNOPSIS
  Start the portable MongoDB used for local development (no admin rights needed).

.DESCRIPTION
  Runs mongod in the foreground, bound to 127.0.0.1 only, without authentication.
  This is for development only. Production uses the existing, secured MongoDB.
  Stop it with Ctrl+C.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1
#>
param(
    [string]$Root = "$env:LOCALAPPDATA\mongodb",
    [int]$Port = 27017
)

$mongod = Get-ChildItem "$Root\mongodb-win32-x86_64-*\bin\mongod.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
if (-not $mongod) { throw "mongod.exe not found under $Root. See README.md (Local MongoDB)." }

New-Item -ItemType Directory -Force "$Root\data", "$Root\log" | Out-Null
Write-Host "Starting $($mongod.FullName) on 127.0.0.1:$Port (data: $Root\data). Ctrl+C to stop."
& $mongod.FullName --dbpath "$Root\data" --logpath "$Root\log\mongod.log" --logappend `
    --bind_ip 127.0.0.1 --port $Port
