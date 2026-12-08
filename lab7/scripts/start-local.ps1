param(
    [ValidateSet('memory', 'postgres')]
    [string]$Mode = 'postgres',
    [string]$DatabaseUrl = 'postgresql://lab7:lab7@localhost:5432/lab7'
)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
$children = @()
$oldValues = @{}
$names = @('DATABASE_URL', 'COUNTER_MODE', 'ENABLE_JOB', 'INSTANCE_ID', 'PORT', 'BACKENDS')
foreach ($name in $names) { $oldValues[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    $env:DATABASE_URL = $DatabaseUrl
    $env:COUNTER_MODE = $Mode
    $env:ENABLE_JOB = if ($Mode -eq 'postgres') { '1' } else { '0' }
    New-Item -ItemType Directory -Force tmp | Out-Null
    $pythonPath = if (Test-Path '.venv/Scripts/python.exe') {
        (Resolve-Path '.venv/Scripts/python.exe').Path
    } else { (Get-Command python).Source }
    foreach ($number in 1..3) {
        $env:INSTANCE_ID = "service$number"
        $env:PORT = [string](5000 + $number)
        $children += Start-Process -FilePath $pythonPath -ArgumentList 'service/app.py' `
            -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput "tmp/service$number.out.log" `
            -RedirectStandardError "tmp/service$number.err.log"
    }
    $env:PORT = '8000'
    $env:BACKENDS = 'localhost:5001,localhost:5002,localhost:5003'
    $children += Start-Process -FilePath $pythonPath -ArgumentList 'balancer/app.py' `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput 'tmp/balancer.out.log' `
        -RedirectStandardError 'tmp/balancer.err.log'
    Write-Host 'Стенд: http://localhost:8000. Логи: tmp/. Для остановки нажмите Enter.'
    Read-Host | Out-Null
} finally {
    foreach ($child in $children) {
        if (-not $child.HasExited) { Stop-Process -Id $child.Id -ErrorAction SilentlyContinue }
    }
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $oldValues[$name], 'Process') }
    Pop-Location
}
