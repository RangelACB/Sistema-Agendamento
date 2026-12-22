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

if (-not (Test-Path -LiteralPath $pgDump)) {
    throw "pg_dump não foi encontrado em $pgDump."
}

$env:PGPASSWORD = $env:DB_PASSWORD
try {
    & $pgDump "-w" "-h" $env:DB_HOST "-p" $env:DB_PORT "-U" $env:DB_USER "-d" $env:DB_NAME "-Fc" "-f" $backupFile

    if ($LASTEXITCODE -ne 0) {
        if (Test-Path -LiteralPath $backupFile) {
            Remove-Item -LiteralPath $backupFile -Force
        }
        throw "pg_dump terminou com código $LASTEXITCODE."
    }

    $backup = Get-Item -LiteralPath $backupFile
    if ($backup.Length -eq 0) {
        Remove-Item -LiteralPath $backupFile -Force
        throw "O arquivo de backup está vazio."
    }
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

Write-Output "Backup criado em $backupFile"
