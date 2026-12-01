# Arrête l'instance de NetLab SIO qui occupe le port (fenêtre restée ouverte ou cachée).
# Ne touche qu'à un processus Python qui exécute server.py : jamais à un autre programme.
param([int]$Port = 8765, [switch]$Quiet)
$conns = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
if (-not $conns) {
    if (-not $Quiet) { Write-Host "Aucune instance de NetLab sur le port $Port." }
    exit 0
}
$blocked = $false
foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($p -and $p.Name -match '^pythonw?\.exe$|^py\.exe$' -and $p.CommandLine -match 'server\.py') {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        Write-Host "Ancienne instance de NetLab arrêtée (PID $procId)." -ForegroundColor Yellow
    } else {
        $name = if ($p) { $p.Name } else { "PID $procId" }
        Write-Host "Le port $Port est utilisé par un autre programme ($name) : NetLab ne l'arrête pas." -ForegroundColor Red
        Write-Host "Fermez ce programme, ou lancez NetLab sur un autre port : python server.py --port 8766" -ForegroundColor Red
        $blocked = $true
    }
}
Start-Sleep -Milliseconds 800
if ($blocked) { exit 1 } else { exit 0 }
