"""
Bot offerte bici elettriche -> Telegram.
Sorgente: foglio Google pubblicato come CSV (variabile SHEET_CSV_URL).
Se SHEET_CSV_URL non è impostata, legge il file locale offerte.csv (per le prove).
Le offerte già pubblicate sono registrate in posted.json (per link).

Uso:
  python bot.py --dry-run    # mostra il post senza inviarlo
  python bot.py              # pubblica la prossima offerta
"""
import csv
import html
import io
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
SHEET_CSV_URL = os.getenv("SHEET_CSV_URL")

BASE_DIR = Path(__file__).parent
LOCAL_CSV = BASE_DIR / "offerte.csv"
HISTORY_FILE = BASE_DIR / "posted.json"
HEADER = "🔥 <b>OFFERTE BiCi ELETTRICHE</b> 🔥"

DRY_RUN = "--dry-run" in sys.argv


def load_rows() -> list[dict]:
    if SHEET_CSV_URL:
        r = requests.get(SHEET_CSV_URL, timeout=20)
        r.raise_for_status()
        text = r.content.decode("utf-8-sig")
    else:
        text = LOCAL_CSV.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def load_history() -> set:
    if HISTORY_FILE.exists():
        return set(json.loads(HISTORY_FILE.read_text(encoding="utf-8")))
    return set()


def save_history(history: set) -> None:
    HISTORY_FILE.write_text(json.dumps(sorted(history), indent=2), encoding="utf-8")


def next_offer(rows: list[dict], history: set) -> dict | None:
    for row in rows:
        titolo = (row.get("titolo") or "").strip()
        link = (row.get("link") or "").strip()
        if not titolo or not link or "CANCELLA" in titolo.upper():
            continue
        if link in history:
            continue
        sconto = (row.get("sconto") or "").strip()
        return {
            "title": titolo,
            "price": (row.get("prezzo") or "").strip(),
            "discount": sconto if sconto.isdigit() else None,
            "stars": (row.get("stelle") or "").strip(),
            "link": link,
        }
    return None


def build_message(o: dict) -> str:
    lines = [HEADER]
    if o["stars"]:
        lines.append(f"{html.escape(o['stars'])} ⭐")
    lines.append(html.escape(o["title"]))
    lines.append("")
    prezzo = f"💶 <b>{html.escape(o['price'])}</b>"
    if o["discount"]:
        prezzo += f" (-{o['discount']}%)"
    lines.append(prezzo)
    lines.append("")
    lines.append(html.escape(o["link"]))  # Telegram mostra l'anteprima del link
    return "\n".join(lines)


def send_telegram(text: str) -> None:
    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        data={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=20,
    )
    r.raise_for_status()


def main() -> None:
    if not DRY_RUN and (not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID):
        sys.exit("Mancano TELEGRAM_TOKEN o TELEGRAM_CHAT_ID")

    rows = load_rows()
    history = load_history()
    offer = next_offer(rows, history)
    if offer is None:
        print("Nessuna offerta nuova da pubblicare.")
        return

    message = build_message(offer)
    if DRY_RUN:
        print(message)
        print("\n[dry-run: non inviato]")
        return

    send_telegram(message)
    history.add(offer["link"])
    save_history(history)
    print(f"Pubblicato: {offer['title']}")


if __name__ == "__main__":
    main()
