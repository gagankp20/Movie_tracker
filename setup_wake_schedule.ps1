# Reconfigures the OdysseyIMAXMonitor task to run whether logged on or not
# (S4U logon = no stored password needed) and to wake the PC from sleep.
# Must be run elevated (as administrator). Writes a result log it can be checked.
$ErrorActionPreference = "Stop"
$out = "D:\projects\Odyssey\_setup_result.txt"
try {
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument '-NoProfile -ExecutionPolicy Bypass -File "D:\projects\Odyssey\run_monitor.ps1"'
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes 30)
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName "OdysseyIMAXMonitor" -Action $action `
        -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null

    # Allow wake timers on AC and battery so WakeToRun can actually fire
    $wake = 'bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d'
    powercfg -setacvalueindex SCHEME_CURRENT SUB_SLEEP $wake 1
    powercfg -setdcvalueindex SCHEME_CURRENT SUB_SLEEP $wake 1
    powercfg -setactive SCHEME_CURRENT

    $t = Get-ScheduledTask -TaskName "OdysseyIMAXMonitor"
    "OK  LogonType=$($t.Principal.LogonType)  WakeToRun=$($t.Settings.WakeToRun)  StartWhenAvailable=$($t.Settings.StartWhenAvailable)" | Set-Content $out
} catch {
    "ERROR: $($_.Exception.Message)" | Set-Content $out
}
