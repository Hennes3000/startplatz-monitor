"""Prüft die Köln-Marathon-Startplatzbörse und mailt bei JEDEM neuen Tabelleneintrag."""
import hashlib, json, os, smtplib, sys
from email.message import EmailMessage
from pathlib import Path
from playwright.sync_api import sync_playwright

URL = "https://generali-koeln-marathon.de/startplatzboerse/"
START = "Folgende Startplätze werden aktuell angeboten"
END_MARKERS = ["Our free newsletter", "Rechtliches"]
STATE = Path("state.json")

JS_ROWS = """() => [...document.querySelectorAll('tr')]
  .filter(tr => tr.querySelector('td'))
  .map(tr => [...tr.children].map(c => c.innerText.trim()).join(' | '))
  .filter(t => t.replace(/[| ]/g, '').length > 0)"""


def fetch_entries() -> list[str]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(URL, wait_until="networkidle", timeout=60000)
        try:
            page.wait_for_function(
                "() => !document.body.innerText.includes('Lade')", timeout=30000
            )
        except Exception:
            pass
        page.wait_for_timeout(2000)
        rows = page.evaluate(JS_ROWS)
        text = page.inner_text("body")
        browser.close()

    idx = text.find(START)
    if idx == -1:
        raise RuntimeError("Überschrift der Startplatz-Liste nicht gefunden (Seite geändert?)")
    segment = text[idx + len(START):]
    for m in END_MARKERS:
        j = segment.find(m)
        if j != -1:
            segment = segment[:j]
    if "Lade …" in segment or "Lade ..." in segment:
        raise RuntimeError("Liste wurde nicht fertig geladen, nächster Versuch beim nächsten Lauf")

    if rows:
        return rows
    # Fallback, falls die Liste keine echte <table> ist: nicht-leere Textzeilen
    return [l.strip() for l in segment.splitlines() if l.strip()]


def send_mail(subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["MAIL_TO"]
    msg.set_content(body)
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(msg)


def h(entry: str) -> str:
    return hashlib.sha256(entry.encode()).hexdigest()[:16]


def main() -> None:
    if "--test-mail" in sys.argv:
        send_mail("Test: Startplatz-Monitor", "Die E-Mail-Einrichtung funktioniert.")
        print("Test-Mail gesendet.")
        return

    entries = fetch_entries()
    if "--debug" in sys.argv:
        print(f"---- {len(entries)} Eintrag/Einträge gefunden ----")
        for e in entries:
            print(e)
        print("--------------------------------------------")

    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    first_run = "seen" not in state
    seen = set(state.get("seen", []))

    new = [e for e in entries if h(e) not in seen]

    if first_run:
        print(f"Erster Lauf: {len(entries)} bestehende Einträge als Ausgangsstand gespeichert.")
    elif new:
        half = any("halbmarathon" in e.lower() for e in new)
        subject = f"Neuer Startplatz in der Köln-Marathon-Börse ({len(new)})"
        if half:
            subject = "HALBMARATHON! " + subject
        send_mail(subject, "Neue Einträge:\n\n" + "\n\n".join(new) + f"\n\n{URL}")
        print(f"Benachrichtigung gesendet ({len(new)} neu).")
    else:
        print("Keine neuen Einträge.")

    seen.update(h(e) for e in entries)
    STATE.write_text(json.dumps({"seen": sorted(seen)[-2000:]}))


if __name__ == "__main__":
    main()
