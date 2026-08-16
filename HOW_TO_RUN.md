# How to run the Odyssey IMAX monitor

**You normally don't have to run anything.** The Windows Task Scheduler job
`OdysseyIMAXMonitor` runs automatically **every 10 minutes** in the background.
You only get an email when a NEW showtime appears or a sold-out one opens up.

All commands below are PowerShell. Project folder: `D:\projects\Odyssey`.

---

## Run on demand

Run the scheduled task now:
```powershell
schtasks /run /tn "OdysseyIMAXMonitor"
```

Run directly and watch the output live:
```powershell
python D:\projects\Odyssey\odyssey_monitor.py
```

Send yourself a confirmation email anytime (proves the pipeline works):
```powershell
python D:\projects\Odyssey\odyssey_monitor.py --test-email
```

---

## Check that it's working

See the per-run history (timestamp + what it found):
```powershell
Get-Content D:\projects\Odyssey\monitor.log -Tail 20
```

See the schedule status (next run, last run, last result):
```powershell
schtasks /query /tn "OdysseyIMAXMonitor" /v /fo LIST
```

See the currently known showtimes:
```powershell
Get-Content D:\projects\Odyssey\state.json
```

---

## Pause / resume / remove the schedule

```powershell
schtasks /change /tn "OdysseyIMAXMonitor" /disable    # pause
schtasks /change /tn "OdysseyIMAXMonitor" /enable     # resume
schtasks /delete /tn "OdysseyIMAXMonitor" /f          # remove entirely
```

Re-create the schedule if ever deleted:
```powershell
schtasks /create /tn "OdysseyIMAXMonitor" /sc minute /mo 10 /f `
  /tr "powershell -NoProfile -ExecutionPolicy Bypass -File `"D:\projects\Odyssey\run_monitor.ps1`""
```

---

## Good to know

- The task runs **only while you're logged into Windows** (it runs as your user so
  it can read the `GMAIL_APP_PASSWORD` env var). If the PC is asleep/off, it resumes
  on the next 10-minute tick after you're back. To run even when logged out, the task
  needs your Windows account password stored — ask to reconfigure it.
- The email secret lives in the `GMAIL_APP_PASSWORD` User environment variable
  (never in code). To rotate it: create a new Gmail App Password, then
  `setx GMAIL_APP_PASSWORD "new-value"`.
- Alerts go to whoever is listed in the `ODYSSEY_EMAIL_TO` env var, sent from
  `ODYSSEY_EMAIL_FROM`. Booking link in each alert: https://imaxtixs.jordans.com/Reading
