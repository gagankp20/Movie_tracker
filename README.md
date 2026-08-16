# Odyssey IMAX Reading — showtime monitor

Automated monitor that emails when NEW or newly-available ticket slots open for
Christopher Nolan's **The Odyssey** at the **Jordan's Furniture IMAX, Reading, MA**.

## What it does
Every 10 minutes it checks two sources:

| Source | How | What it gives |
|--------|-----|---------------|
| `imaxtixs.jordans.com/Reading` (Jordan's real box office) | JSON API `/Reading/Search/SearchEvents` via plain HTTP; **Playwright** headless fallback if the API is ever blocked | dates, times, exact **seats-left**, sold-out vs available, booking link |
| `showtimes.com` theater listing | plain HTTP fetch (date driven by a cookie) | dates, times, listed/available |

Discovered from the requirement pages: `https://www.jordans.com/imax` links to the
booking site `https://imaxtixs.jordans.com/Reading`, which is the source of truth.

An **"open slot"** = a `(date, time)` not seen on the previous run, **or** one whose
status flipped from sold-out/listed to **available**.

- Known slots are stored in **`state.json`** so you're only alerted on changes.
- Every run is appended to **`monitor.log`** (timestamp + what it found).
- On a change, every address in `ODYSSEY_EMAIL_TO` gets an
  email — subject **"Odyssey IMAX Reading — new slots available"** — listing each
  new/changed showtime (date, time, seats left, booking link).

## Setup

1. Install deps (already done in this environment):
   ```
   pip install -r requirements.txt
   python -m playwright install chromium
   ```

2. **Gmail App Password** (the monitor sends mail via a Gmail account):
   - Enable 2-Step Verification on the Google account.
   - Create an App Password: https://myaccount.google.com/apppasswords
   - Store it as a persistent **User** environment variable (never hard-coded):
     ```powershell
     setx GMAIL_APP_PASSWORD "your-16-char-app-password"
     ```

3. **Email addresses** — also kept out of source, in environment variables:
   ```powershell
   setx ODYSSEY_EMAIL_FROM "you@gmail.com"
   setx ODYSSEY_EMAIL_TO   "you@gmail.com,someone-else@example.com"
   ```
   `ODYSSEY_EMAIL_FROM` is the sender / SMTP login; `ODYSSEY_EMAIL_TO` is a
   comma-separated recipient list (defaults to the sender if unset).

## Run manually
```powershell
python odyssey_monitor.py            # normal run (alerts only on changes)
python odyssey_monitor.py --test-email   # also sends a confirmation email
```

## Scheduling (Windows Task Scheduler — the Windows equivalent of cron)
Registered task name: **OdysseyIMAXMonitor**, trigger: every 10 minutes.
```powershell
# create / re-create
schtasks /create /tn "OdysseyIMAXMonitor" /sc minute /mo 10 /f `
  /tr "powershell -NoProfile -ExecutionPolicy Bypass -File `"D:\projects\Odyssey\run_monitor.ps1`""

schtasks /query /tn "OdysseyIMAXMonitor"   # inspect
schtasks /run   /tn "OdysseyIMAXMonitor"   # run now
schtasks /delete /tn "OdysseyIMAXMonitor" /f   # remove
```

## Files
- `odyssey_monitor.py` — the monitor
- `run_monitor.ps1` — Task Scheduler wrapper (sets cwd + loads the secret)
- `state.json` — known slots (created on first run)
- `monitor.log` — per-run log
- `requirements.txt` — Python deps
