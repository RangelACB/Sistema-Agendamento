param(
    [string]$OutputDirectory = ".\backups"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null

if (Test-Path ".env") {
    Get-Content ".env" | Where-Object { $_ -match '^[^#].*=.*$' } | ForEach-Object {
        $name, $value = $_.Split('=', 2)
        [Environment]::SetEnvironmentVariable($name.Trim(), $value.Trim(), 'Process')
    }
}

$timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
$backupFile = Join-Path $OutputDirectory "agenda_$timestamp.backup"
$pgDump = "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe"

$env:PGPASSWORD = $env:DB_PASSWORD
& $pgDump "-h" $env:DB_HOST "-p" $env:DB_PORT "-U" $env:DB_USER "-d" $env:DB_NAME "-Fc" "-f" $backupFile

Write-Output "Backup criado em $backupFile"
