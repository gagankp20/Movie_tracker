# Wrapper invoked by Windows Task Scheduler every 30 minutes.
# Ensures the working directory is correct and that the Gmail app password
# (stored as a persistent *User* environment variable) is available to the
# python process, then runs the monitor.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

# Pull config/secrets from the User environment scope (survive reboots / new shells)
foreach ($name in 'GMAIL_APP_PASSWORD', 'ODYSSEY_EMAIL_FROM', 'ODYSSEY_EMAIL_TO') {
    if (-not (Get-Item "env:$name" -ErrorAction SilentlyContinue)) {
        $val = [Environment]::GetEnvironmentVariable($name, 'User')
        if ($val) { Set-Item "env:$name" $val }
    }
}

& "C:\Python314\python.exe" "$PSScriptRoot\odyssey_monitor.py"
