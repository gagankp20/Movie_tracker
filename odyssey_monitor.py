#!/usr/bin/env python3
"""
Odyssey IMAX Reading — showtime monitor.

Checks for NEW or newly-available showtimes of Christopher Nolan's "The Odyssey"
at the Jordan's Furniture IMAX in Reading, MA. Emails on any change.

Sources:
  1. showtimes.com theater page  -> plain HTTP fetch (date driven by a cookie)
  2. imaxtixs.jordans.com/Reading -> Jordan's real box office (Angular SPA),
     rendered with Playwright. This is the authoritative source for
     "Sold Out" vs available and for the direct booking link.

An "open slot" is:
  * a (date, time) that was not seen on the previous run, OR
  * a (date, time) whose status flipped from sold-out/listed to AVAILABLE.

State is persisted to state.json so we only alert on changes.
Every run is appended to monitor.log.

Email uses Gmail SMTP. The app password MUST be provided via the
GMAIL_APP_PASSWORD environment variable (never hard-coded).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import smtplib
import sys
import traceback
from email.mime.text import MIMEText
from email.utils import formatdate
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "state.json"
LOG_FILE = BASE_DIR / "monitor.log"

SHOWTIMES_URL = (
    "https://www.showtimes.com/movie-theaters/"
    "imax-theater-at-jordans-furniture-10164/the-odyssey-184810/"
)
JORDANS_IMAX_URL = "https://www.jordans.com/imax"
BOX_OFFICE_URL = "https://imaxtixs.jordans.com/Reading"  # direct booking

# Recipients / sender — configured via environment variables so no personal
# addresses live in source control.
#   ODYSSEY_EMAIL_FROM : the Gmail address that sends alerts (also the SMTP login)
#   ODYSSEY_EMAIL_TO   : comma-separated list of recipients
EMAIL_FROM = os.environ.get("ODYSSEY_EMAIL_FROM", "")
EMAIL_TO = [
    addr.strip()
    for addr in os.environ.get("ODYSSEY_EMAIL_TO", EMAIL_FROM).split(",")
    if addr.strip()
]
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}

TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*[apAP]\.?[mM]\b")


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
def log(msg: str) -> None:
    line = f"{dt.datetime.now().isoformat(timespec='seconds')}  {msg}"
    print(line)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Slot model
# --------------------------------------------------------------------------- #
# A "slot" is a dict: {date, time, status, source, booking_url}
#   status: "available" | "soldout" | "listed"
# The canonical key used for change detection is date + time (source-agnostic
# so that a slot listed on showtimes.com and then bookable on the box office
# is treated as the same physical showing).
def slot_key(slot: dict) -> str:
    return f"{normalize_date(slot['date'])} {normalize_time(slot['time'])}"


def normalize_time(t: str) -> str:
    t = t.strip().lower().replace(".", "").replace(" ", "")
    m = re.match(r"(\d{1,2}):(\d{2})(am|pm)", t)
    if not m:
        return t
    return f"{int(m.group(1))}:{m.group(2)}{m.group(3)}"


def normalize_date(d: str) -> str:
    """Return YYYY-MM-DD."""
    d = d.strip()
    # already ISO-ish e.g. 2026-7-31 or 2026-07-31
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})$", d)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # M/D/YYYY
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", d)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    # Month name, e.g. "August 2, 2026" / "Aug 2"
    for fmt in ("%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%A, %B %d, %Y",
                "%B %d", "%b %d"):
        try:
            parsed = dt.datetime.strptime(d, fmt)
            if parsed.year == 1900:
                parsed = parsed.replace(year=dt.date.today().year)
            return parsed.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return d  # give up; keep raw


# --------------------------------------------------------------------------- #
# Source 1: showtimes.com  (plain fetch, date driven by cookie)
# --------------------------------------------------------------------------- #
def fetch_showtimes_com() -> list[dict]:
    slots: list[dict] = []
    sess = requests.Session()
    try:
        root = sess.get(SHOWTIMES_URL, headers=HEADERS, timeout=30)
        root.raise_for_status()
    except Exception as e:
        log(f"  [showtimes.com] fetch failed: {e}")
        return slots

    dates = sorted(set(re.findall(r"dateFilterChanged\('([\d-]+)'\)", root.text)))
    if not dates:
        log("  [showtimes.com] no date buttons found on page")
        return slots

    for d in dates:
        try:
            r = sess.get(SHOWTIMES_URL, headers=HEADERS,
                         cookies={"date": d}, timeout=30)
            r.raise_for_status()
        except Exception as e:
            log(f"  [showtimes.com] date {d} fetch failed: {e}")
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        for btn in soup.find_all(["button", "a"], class_=re.compile("buttonticket")):
            txt = btn.get_text(" ", strip=True)
            if not TIME_RE.search(txt):
                continue
            # showtimes.com is a third-party listing and cannot be trusted for
            # real-time seat availability, so we use it for DISCOVERY only
            # (surfacing that a date/time exists). All availability decisions
            # come from the authoritative Reading box office. Hence status is
            # always "listed" here; if the box office also has this showing,
            # its record wins in collect_slots().
            slots.append({
                "date": d,
                "time": TIME_RE.search(txt).group(0),
                "status": "listed",
                "source": "showtimes.com",
                "booking_url": BOX_OFFICE_URL,
            })
    log(f"  [showtimes.com] {len(slots)} slot(s) across dates {dates}")
    return slots


# --------------------------------------------------------------------------- #
# Source 2: imaxtixs.jordans.com/Reading  (Jordan's real box office)
#
# The box office is an Angular SPA, but it is backed by a clean JSON endpoint
# (/Reading/Search/SearchEvents) that returns full seat-availability data. We
# call that directly with requests. If it ever returns nothing (e.g. the site
# adds anti-bot protection), we fall back to rendering the SPA with Playwright
# and capturing the same JSON from the network — satisfying the "use a headless
# browser if a plain fetch returns no showtimes" requirement.
# --------------------------------------------------------------------------- #
SEARCH_EVENTS_PATH = "/Reading/Search/SearchEvents"
BOX_OFFICE_ROOT = "https://imaxtixs.jordans.com"
DATE_WINDOW_DAYS = 60  # how far ahead to look for showings


def _search_params() -> dict:
    today = dt.date.today()
    end = today + dt.timedelta(days=DATE_WINDOW_DAYS)
    return {
        "pageSize": 200,
        "pageNumber": 0,
        "orderByColumn": "aToZ",
        "onlyPairedEvents": "false",
        "startDateTime": f"{today.month}/{today.day}/{today.year}",
        "endDateTime": f"{end.month}/{end.day}/{end.year}",
    }


def _is_reading(e: dict) -> bool:
    """Guard: only accept the Reading, MA venue."""
    blob = " ".join(str(e.get(k) or "") for k in
                    ("VenueName", "VenueMailingCity")).lower()
    # If venue fields are populated they must say Reading; if blank, allow
    # (the endpoint itself is already Reading-scoped by URL path).
    if blob.strip():
        return "reading" in blob
    return True


def _event_to_slot(ev: dict) -> dict | None:
    e = ev.get("Event", {})
    name = (e.get("EventMasterDisplayName") or "").lower()
    if "odyssey" not in name:
        return None
    if not _is_reading(e):
        return None
    avail = ev.get("EventSeatAvailability") or {}
    capacity = avail.get("Capacity", 0) or 0
    seats_sold = avail.get("SeatsSold", 0) or 0
    raw_left = avail.get("SeatsLeft", 0) or 0

    # The box office stops selling at StopSaleLevel (e.g. 0.98 = 98% of
    # capacity), so a showing can display "Sold Out" on the website while raw
    # SeatsLeft is still > 0. Availability must respect that cutoff.
    stop_level = e.get("TicketingServiceStopSaleLevel")
    if stop_level is None:
        stop_level = 1.0
    if capacity:
        sellable_left = int(capacity * stop_level) - seats_sold
    else:
        sellable_left = raw_left
    sellable_left = max(sellable_left, 0)

    active = e.get("IsActive") and not e.get("IsCanceled")
    on_sale = (e.get("TicketingServiceIsActive")
               and not e.get("TicketingServiceIsLocked"))
    if not active:
        status = "listed"
    elif on_sale and sellable_left > 0:
        status = "available"
    elif on_sale:
        status = "soldout"          # on sale but past the stop-sale cutoff
    else:
        status = "listed"           # active but ticketing not open yet
    return {
        "date": e.get("EventDateString", ""),
        "time": e.get("EventTimeString", ""),
        "status": status,
        "seats_left": sellable_left,
        "source": "imaxtixs.jordans.com",
        "booking_url": BOX_OFFICE_URL,
    }


def _slots_from_search_json(data: dict) -> list[dict]:
    slots: list[dict] = []
    for sr in data.get("SearchResults", []):
        for ev in sr.get("Events", []):
            slot = _event_to_slot(ev)
            if slot:
                slots.append(slot)
    return slots


def fetch_box_office() -> list[dict]:
    # --- Primary: direct JSON API ---
    try:
        sess = requests.Session()
        sess.get(BOX_OFFICE_URL, headers=HEADERS, timeout=30)  # seed cookies
        api_headers = {**HEADERS, "X-Requested-With": "XMLHttpRequest",
                       "Accept": "application/json, text/plain, */*"}
        r = sess.get(BOX_OFFICE_ROOT + SEARCH_EVENTS_PATH, headers=api_headers,
                     params=_search_params(), timeout=30)
        r.raise_for_status()
        slots = _slots_from_search_json(r.json())
        if slots:
            log(f"  [box office] {len(slots)} Odyssey slot(s) via JSON API")
            return slots
        log("  [box office] JSON API returned no Odyssey events; "
            "trying Playwright fallback")
    except Exception as e:
        log(f"  [box office] JSON API failed ({e}); trying Playwright fallback")

    # --- Fallback: render SPA and capture the SearchEvents JSON ---
    return fetch_box_office_playwright()


def fetch_box_office_playwright() -> list[dict]:
    slots: list[dict] = []
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        log("  [box office] Playwright not installed; cannot fall back")
        return slots

    captured: list[dict] = []

    def _grab(resp):
        try:
            if "SearchEvents" in resp.url and "json" in resp.headers.get(
                    "content-type", ""):
                captured.append(resp.json())
        except Exception:
            pass

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=USER_AGENT)
            page.on("response", _grab)
            page.goto(BOX_OFFICE_URL, wait_until="networkidle", timeout=60000)
            try:
                page.wait_for_selector("text=Odyssey", timeout=15000)
            except Exception:
                pass
            browser.close()
    except Exception as e:
        log(f"  [box office] Playwright render failed: {e}")
        return slots

    for data in captured:
        slots.extend(_slots_from_search_json(data))
    log(f"  [box office] {len(slots)} Odyssey slot(s) via Playwright fallback")
    return slots


# --------------------------------------------------------------------------- #
# Collect from all sources
# --------------------------------------------------------------------------- #
def collect_slots() -> dict[str, dict]:
    """Return {slot_key: slot}. When the same physical showing appears in more
    than one source, the AVAILABLE / box-office record wins."""
    merged: dict[str, dict] = {}
    all_slots = fetch_showtimes_com() + fetch_box_office()
    priority = {"available": 2, "soldout": 1, "listed": 0}
    for s in all_slots:
        if s.get("date") in ("", "unknown"):
            continue
        k = slot_key(s)
        cur = merged.get(k)
        if cur is None or priority[s["status"]] > priority[cur["status"]]:
            merged[k] = s
    return merged


# --------------------------------------------------------------------------- #
# State + change detection
# --------------------------------------------------------------------------- #
def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log(f"  state.json unreadable ({e}); starting fresh")
    return {"slots": {}}


def save_state(slots: dict[str, dict]) -> None:
    payload = {
        "updated": dt.datetime.now().isoformat(timespec="seconds"),
        "slots": slots,
    }
    STATE_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def diff_slots(old: dict[str, dict], new: dict[str, dict]) -> list[dict]:
    """Return the list of slots that are NEW or flipped to available."""
    changes = []
    for k, s in new.items():
        prev = old.get(k)
        if prev is None:
            changes.append({**s, "change": "NEW"})
        elif prev.get("status") != "available" and s["status"] == "available":
            changes.append({**s, "change": "NOW AVAILABLE"})
    return changes


# --------------------------------------------------------------------------- #
# Email
# --------------------------------------------------------------------------- #
def send_email(subject: str, body: str) -> None:
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not password:
        raise RuntimeError(
            "GMAIL_APP_PASSWORD environment variable is not set. "
            "Create a Gmail App Password and set it before running.")
    if not EMAIL_FROM or not EMAIL_TO:
        raise RuntimeError(
            "Email is not configured. Set ODYSSEY_EMAIL_FROM (sender) and "
            "ODYSSEY_EMAIL_TO (comma-separated recipients) before running.")
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = EMAIL_FROM
    msg["To"] = ", ".join(EMAIL_TO)
    msg["Date"] = formatdate(localtime=True)
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as server:
        server.login(EMAIL_FROM, password)
        server.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())


def format_changes(changes: list[dict]) -> str:
    lines = ["New / changed showtimes for \"The Odyssey\" at the "
             "Jordan's Furniture IMAX, Reading MA:\n"]
    for c in sorted(changes, key=lambda x: (normalize_date(x["date"]),
                                            normalize_time(x["time"]))):
        seats = c.get("seats_left")
        seats_txt = f", {seats} seats left" if isinstance(seats, int) else ""
        lines.append(
            f"  [{c['change']}] {c['date']} @ {c['time']}  "
            f"(status: {c['status']}{seats_txt}, via {c['source']})\n"
            f"      Book: {c['booking_url']}")
    lines.append("\nBox office: " + BOX_OFFICE_URL)
    lines.append("Listings:   " + SHOWTIMES_URL)
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def run(test_email: bool = False) -> int:
    log("=== run start ===")
    try:
        current = collect_slots()
    except Exception as e:
        log(f"  ERROR collecting slots: {e}\n{traceback.format_exc()}")
        current = {}

    old_state = load_state()
    old_slots = old_state.get("slots", {})
    changes = diff_slots(old_slots, current)

    summary = (f"found {len(current)} slot(s); "
               f"{len(changes)} new/changed; "
               f"{sum(1 for s in current.values() if s['status']=='available')} available")
    log("  " + summary)

    # First run: seed state without alerting (avoid emailing the whole list).
    first_run = not old_state.get("slots")
    if changes and not first_run:
        try:
            send_email("Odyssey IMAX Reading — new slots available",
                       format_changes(changes))
            log(f"  ALERT emailed: {len(changes)} change(s) -> {EMAIL_TO}")
        except Exception as e:
            log(f"  ERROR sending alert email: {e}")
    elif first_run:
        log("  first run: seeding state, no alert sent")

    if current:
        save_state(current)

    if test_email:
        body = ("This is a confirmation that the Odyssey IMAX monitor pipeline "
                "is working.\n\n" + summary + "\n\n"
                "Current known slots:\n" +
                ("\n".join(f"  {v['date']} @ {v['time']} "
                           f"({v['status']}, {v['source']})"
                           for v in sorted(current.values(),
                                           key=lambda x: (normalize_date(x['date']),
                                                          normalize_time(x['time']))))
                 or "  (none parsed yet)") +
                f"\n\nBox office: {BOX_OFFICE_URL}")
        try:
            send_email("Odyssey IMAX Reading — monitor test / confirmation", body)
            log(f"  TEST confirmation email sent -> {EMAIL_TO}")
        except Exception as e:
            log(f"  ERROR sending test email: {e}")
            return 1

    log("=== run end ===")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Odyssey IMAX Reading monitor")
    ap.add_argument("--test-email", action="store_true",
                    help="Send a confirmation email regardless of changes.")
    args = ap.parse_args()
    sys.exit(run(test_email=args.test_email))
