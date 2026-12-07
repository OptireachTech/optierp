<#
.SYNOPSIS
  Start, stop or check the whole OptiERP dev stack on this machine (no Docker).

.DESCRIPTION
  Services, in start order:
    postgres  Windows service postgresql-x64-18 on 127.0.0.1:5432 (database "erp")
    mail      dev mail catcher: SMTP 127.0.0.1:1025, inbox http://127.0.0.1:8025
    backend   FastAPI (uvicorn) on http://127.0.0.1:8000
    frontend  Vite on http://127.0.0.1:5173 (proxies /api to the backend)

  "start" is idempotent: a service that is already up and healthy is left alone.
  Processes are created through WMI, so they keep running after the terminal (or the
  Claude session) that started them closes. Logs and PIDs are kept in .dev-run\.

.EXAMPLE
  .\dev start            # everything; prints URLs and the demo login
  .\dev start -Open      # ...and opens the app and the mailbox in the browser
  .\dev status
  .\dev stop
  .\dev restart backend  # one service
  .\dev logs backend
#>
param(
  [Parameter(Position = 0)]
  [ValidateSet('start', 'stop', 'restart', 'status', 'logs')]
  [string]$Command = 'start',
  [Parameter(Position = 1)]
  [ValidateSet('', 'all', 'mail', 'backend', 'frontend')]
  [string]$Service = '',
  [switch]$Open
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$RunDir = Join-Path $Root '.dev-run'
New-Item -ItemType Directory -Force $RunDir | Out-Null

$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { $Python = (Get-Command python -ErrorAction Stop).Source }
$Node = (Get-Command node -ErrorAction Stop).Source
$PgService = 'postgresql-x64-18'

# Env vars beat backend\.env: a shell left over from a test run would point the backend at a
# test database, so the backend is started with these cleared.
$ClearEnv = 'set "DATABASE_URL=" & set "TEST_DATABASE_URL=" & set "RLS_APP_URL=" & set "RLS_OWNER_URL=" & '

$Services = [ordered]@{
  mail     = @{ Name = 'Mail catcher'; Port = 8025; Dir = 'backend'; Timeout = 20
                Url = 'http://127.0.0.1:8025'; Match = 'dev_mail_catcher'
                Cmd = "set PYTHONUNBUFFERED=1 & `"$Python`" -m scripts.dev_mail_catcher" }
  backend  = @{ Name = 'Backend'; Port = 8000; Dir = 'backend'; Timeout = 90
                Url = 'http://127.0.0.1:8000/docs'; Match = 'uvicorn app.main:app'
                Cmd = $ClearEnv + "set PYTHONUNBUFFERED=1 & `"$Python`" -m uvicorn app.main:app --host 127.0.0.1 --port 8000" }
  frontend = @{ Name = 'Frontend'; Port = 5173; Dir = 'frontend'; Timeout = 60
                Url = 'http://127.0.0.1:5173'; Match = 'vite'
                Cmd = "`"$Node`" ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort" }
}

# --- probes ---------------------------------------------------------------------------------

function Get-HttpStatus([string]$Url, [int]$TimeoutSec = 4) {
  try { return [int](Invoke-WebRequest -UseBasicParsing -TimeoutSec $TimeoutSec -Uri $Url).StatusCode }
  catch [System.Net.WebException] {
    if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
    return 0
  }
  catch { return 0 }
}

function Test-Port([int]$Port) {
  $c = New-Object System.Net.Sockets.TcpClient
  try { $c.Connect('127.0.0.1', $Port); return $true } catch { return $false } finally { $c.Close() }
}

function Test-Smtp {
  $c = New-Object System.Net.Sockets.TcpClient
  try {
    $c.ReceiveTimeout = 3000
    $c.Connect('127.0.0.1', 1025)
    $line = (New-Object System.IO.StreamReader($c.GetStream())).ReadLine()
    return ($line -like '220*')
  } catch { return $false } finally { $c.Close() }
}

function Test-Healthy([string]$Key) {
  switch ($Key) {
    'mail'     { return ((Get-HttpStatus 'http://127.0.0.1:8025/') -eq 200) -and (Test-Smtp) }
    'backend'  {
      try { return (Invoke-RestMethod -TimeoutSec 4 'http://127.0.0.1:8000/health').status -eq 'ok' }
      catch { return $false }
    }
    'frontend' { return (Get-HttpStatus 'http://127.0.0.1:5173/') -eq 200 }
  }
}

function Get-PortOwner([int]$Port) {
  $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $conn) { return $null }
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($conn.OwningProcess)" -ErrorAction SilentlyContinue
  return [pscustomobject]@{ Pid = [int]$conn.OwningProcess; Name = $proc.Name; CommandLine = [string]$proc.CommandLine }
}

function Test-Alive([int]$ProcessId) {
  return [bool](Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}

# --- postgres -------------------------------------------------------------------------------

function Start-Postgres {
  $svc = Get-Service $PgService -ErrorAction SilentlyContinue
  if (-not $svc) { Write-Host "  Postgres      MISSING  service $PgService is not installed" -ForegroundColor Red; return $false }
  if ($svc.Status -ne 'Running') {
    Write-Host "  Postgres      starting service $PgService ..."
    try { Start-Service $PgService -ErrorAction Stop }
    catch {
      Write-Host "  Postgres      FAILED   could not start $PgService (needs an elevated shell: Start-Service $PgService)" -ForegroundColor Red
      return $false
    }
  }
  for ($i = 0; $i -lt 20; $i++) { if (Test-Port 5432) { return $true }; Start-Sleep -Milliseconds 500 }
  Write-Host "  Postgres      FAILED   service running but 127.0.0.1:5432 does not answer" -ForegroundColor Red
  return $false
}

# --- app services ---------------------------------------------------------------------------

function Start-Svc([string]$Key) {
  $s = $Services[$Key]
  if (Test-Healthy $Key) { return 'already' }

  $owner = Get-PortOwner $s.Port
  if ($owner) {
    if ($owner.CommandLine -like "*$($s.Match)*") {
      # Ours, but not answering yet (still booting) - give it the normal start-up time.
      if (Wait-Healthy $Key $s.Timeout $null) { return 'already' }
      return "port $($s.Port) is held by pid $($owner.Pid) ($($s.Match)) which is not healthy - try: .\dev restart $Key"
    }
    return "port $($s.Port) is held by another program: pid $($owner.Pid) $($owner.Name) - $($owner.CommandLine)"
  }
  if ($Key -eq 'mail' -and (Test-Port 1025)) {
    $o = Get-PortOwner 1025
    return "SMTP port 1025 is held by pid $($o.Pid) $($o.Name) (Docker MailHog? stop it: docker compose stop mailhog)"
  }

  $log = Join-Path $RunDir "$Key.log"
  $dir = Join-Path $Root $s.Dir
  $cmdLine = "cmd.exe /d /s /c `"$($s.Cmd) > `"$log`" 2>&1`""
  $startup = New-CimInstance -Namespace root/cimv2 -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = $cmdLine; CurrentDirectory = $dir; ProcessStartupInformation = $startup }
  if ($r.ReturnValue -ne 0) { return "could not create the process (WMI code $($r.ReturnValue))" }
  Set-Content -Path (Join-Path $RunDir "$Key.pid") -Value $r.ProcessId -Encoding ascii

  if (Wait-Healthy $Key $s.Timeout ([int]$r.ProcessId)) { return 'started' }
  return "did not become healthy within $($s.Timeout)s - see .dev-run\$Key.log"
}

function Wait-Healthy([string]$Key, [int]$Seconds, $ProcessId) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Healthy $Key) { return $true }
    if ($ProcessId -and -not (Test-Alive $ProcessId)) { return $false }
    Start-Sleep -Milliseconds 700
  }
  return $false
}

function Stop-Svc([string]$Key) {
  $s = $Services[$Key]
  $pidFile = Join-Path $RunDir "$Key.pid"
  $stopped = $false
  if (Test-Path $pidFile) {
    $p = [int](Get-Content $pidFile -Raw)
    if (Test-Alive $p) { & taskkill.exe /T /F /PID $p 2>&1 | Out-Null; $stopped = $true }
    Remove-Item $pidFile -Force
  }
  # Started some other way (by hand, an earlier session): stop it only if it is this app.
  $owner = Get-PortOwner $s.Port
  if ($owner) {
    if ($owner.CommandLine -like "*$($s.Match)*") { & taskkill.exe /T /F /PID $owner.Pid 2>&1 | Out-Null; $stopped = $true }
    else { Write-Host ("  {0,-13} port {1} belongs to another program (pid {2} {3}) - left alone" -f $s.Name, $s.Port, $owner.Pid, $owner.Name) -ForegroundColor Yellow; return }
  }
  for ($i = 0; $i -lt 20 -and (Test-Port $s.Port); $i++) { Start-Sleep -Milliseconds 300 }
  $state = if ($stopped) { 'stopped' } else { 'was not running' }
  Write-Host ("  {0,-13} {1}" -f $s.Name, $state)
}

# --- output ---------------------------------------------------------------------------------

function Show-Status {
  $allUp = $true
  Write-Host ''
  Write-Host 'OptiERP dev stack' -ForegroundColor Cyan
  $pgUp = ((Get-Service $PgService -ErrorAction SilentlyContinue).Status -eq 'Running') -and (Test-Port 5432)
  if (-not $pgUp) { $allUp = $false }
  Write-Line 'Postgres' $pgUp '127.0.0.1:5432' "service $PgService, database erp"
  foreach ($key in $Services.Keys) {
    $s = $Services[$key]
    $up = Test-Healthy $key
    if (-not $up) { $allUp = $false }
    $owner = Get-PortOwner $s.Port
    $note = if ($owner) { "pid $($owner.Pid)" } else { '' }
    if ($key -eq 'mail') { $note = "$note  SMTP 127.0.0.1:1025".Trim() }
    if ($key -eq 'frontend' -and $up) {
      $proxy = Get-HttpStatus 'http://127.0.0.1:5173/api/v1/analytics/reports' 20  # first proxied call on a cold Vite is slow
      $note = "$note  /api proxy " + $(if ($proxy -eq 401 -or $proxy -eq 200) { 'ok' } else { "FAIL ($proxy)" })
    }
    Write-Line $s.Name $up $s.Url $note
  }
  Write-Host ''
  Write-Host '  Login   admin@example.com / ChangeMe!123'
  Write-Host '  Logs    .dev-run\<service>.log     (.\dev logs backend)'
  Write-Host '  Use 127.0.0.1, not localhost (localhost can reach a different server on ::1).' -ForegroundColor DarkGray
  Write-Host ''
  return $allUp
}

function Write-Line([string]$Name, [bool]$Up, [string]$Url, [string]$Note) {
  $state = if ($Up) { 'up  ' } else { 'DOWN' }
  $color = if ($Up) { 'Green' } else { 'Red' }
  Write-Host ('  {0,-13} ' -f $Name) -NoNewline
  Write-Host $state -ForegroundColor $color -NoNewline
  Write-Host ('  {0,-28} {1}' -f $Url, $Note)
}

function Get-Targets {
  if ($Service -and $Service -ne 'all') { return @($Service) }
  return @($Services.Keys)
}

# --- commands -------------------------------------------------------------------------------

function Invoke-Start {
  Write-Host 'Starting OptiERP ...'
  $ok = $true
  if (-not $Service -or $Service -eq 'all' -or $Service -eq 'backend') {
    if (-not (Start-Postgres)) { $ok = $false }
  }
  foreach ($key in (Get-Targets)) {
    $s = $Services[$key]
    Write-Host ("  {0,-13} " -f $s.Name) -NoNewline
    $t0 = Get-Date
    $result = Start-Svc $key
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    switch ($result) {
      'already' { Write-Host 'already running' }
      'started' { Write-Host "started ($($secs)s)" -ForegroundColor Green }
      default {
        $ok = $false
        Write-Host "FAILED  $result" -ForegroundColor Red
        $log = Join-Path $RunDir "$key.log"
        if (Test-Path $log) { Get-Content $log -Tail 15 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray } }
      }
    }
  }
  $allUp = Show-Status
  if ($Open -and $allUp) { Start-Process 'http://127.0.0.1:5173'; Start-Process 'http://127.0.0.1:8025' }
  if (-not ($ok -and $allUp)) { exit 1 }
}

function Invoke-Stop {
  Write-Host 'Stopping OptiERP (Postgres is a Windows service and is left running) ...'
  $keys = @(Get-Targets)
  [array]::Reverse($keys)
  foreach ($key in $keys) { Stop-Svc $key }
}

switch ($Command) {
  'start'   { Invoke-Start }
  'stop'    { Invoke-Stop }
  'restart' { Invoke-Stop; Invoke-Start }
  'status'  { if (-not (Show-Status)) { exit 1 } }
  'logs'    {
    $key = if ($Service -and $Service -ne 'all') { $Service } else { 'backend' }
    $log = Join-Path $RunDir "$key.log"
    if (Test-Path $log) { Get-Content $log -Tail 60 } else { Write-Host "No log yet for $key (only services started by this script log to .dev-run)." }
  }
}
