<#
.SYNOPSIS
  Keep an SSH tunnel from this Windows PC to the cluster's MongoDB open (docs/windows-backend.md).

.DESCRIPTION
  Forwards 127.0.0.1:<LocalPort> on this PC to <MongoHost>:<MongoPort> as seen from the head node.
  The backend's jobflow-remote project (deploy/jfremote/mp_prod.windows.yaml) connects to
  localhost:<LocalPort>. Reconnects automatically if the connection drops. Stop with Ctrl+C.

  Uses the OpenSSH client built into Windows 10/11 (ssh.exe). Log in once by hand first
  (ssh -i <key> <user>@<host>) to accept the head node's host key.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\deploy\start_mongodb_tunnel.ps1 `
      -HostName hpc-login01.example.org -User mpplatform -KeyFile $HOME\.ssh\id_ed25519_mpplatform
#>
param(
    [Parameter(Mandatory = $true)][string]$HostName,
    [Parameter(Mandatory = $true)][string]$User,
    [Parameter(Mandatory = $true)][string]$KeyFile,
    [int]$LocalPort = 27018,          # 27017 stays free for the local development MongoDB
    [string]$MongoHost = "127.0.0.1", # MongoDB address as seen from the head node
    [int]$MongoPort = 27017,
    [int]$RetrySeconds = 10
)

$ssh = (Get-Command ssh.exe -ErrorAction SilentlyContinue).Source
if (-not $ssh) {
    Write-Error "ssh.exe not found. Install the Windows feature 'OpenSSH Client' (Settings > System > Optional features)."
    exit 1
}
if (-not (Test-Path $KeyFile)) {
    Write-Error "Key file not found: $KeyFile"
    exit 1
}

$forward = "127.0.0.1:${LocalPort}:${MongoHost}:${MongoPort}"
Write-Host "Tunnel: localhost:$LocalPort -> $HostName -> ${MongoHost}:$MongoPort  (Ctrl+C to stop)"
while ($true) {
    $started = Get-Date
    # -N: no remote command. BatchMode: never prompt (fail instead). ExitOnForwardFailure: exit if the
    # local port is taken. ServerAlive*: detect a dead connection within ~90 s.
    & $ssh -N -L $forward -i $KeyFile `
        -o BatchMode=yes -o ExitOnForwardFailure=yes `
        -o ServerAliveInterval=30 -o ServerAliveCountMax=3 `
        "$User@$HostName"
    $code = $LASTEXITCODE
    $ran = [int]((Get-Date) - $started).TotalSeconds
    Write-Host ("{0:u}  tunnel closed (exit code {1} after {2} s), reconnecting in {3} s..." -f (Get-Date), $code, $ran, $RetrySeconds)
    Start-Sleep -Seconds $RetrySeconds
}
