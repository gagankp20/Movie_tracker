# Changes the OdysseyIMAXMonitor repetition interval. Run elevated.
$ErrorActionPreference = "Stop"
$out = "D:\projects\Odyssey\_change_result.txt"
try {
    $t = Get-ScheduledTask -TaskName "OdysseyIMAXMonitor"
    $trig = $t.Triggers[0]
    $trig.Repetition.Interval = "PT10M"   # every 10 minutes
    Set-ScheduledTask -TaskName "OdysseyIMAXMonitor" -Trigger $trig | Out-Null
    $chk = Get-ScheduledTask -TaskName "OdysseyIMAXMonitor"
    "OK interval=$($chk.Triggers[0].Repetition.Interval)" | Set-Content $out
} catch {
    "ERROR: $($_.Exception.Message)" | Set-Content $out
}
