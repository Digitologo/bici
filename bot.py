"""
Bot offerte bici elettriche -> Telegram.
Sorgente predefinita: offerte.csv. Con --amazon usa la Creators API (quando l'account è idoneo).

Uso:
  python bot.py --dry-run        # mostra il post senza inviarlo (dal CSV)
  python bot.py                  # pubblica la prossima offerta del CSV
  python bot.py --inspect        # mostra la struttura di un risultato Amazon
  python bot.py --amazon         # pubblica dalla ricerca Amazon
  python bot.py --amazon --dry-run
"""
import csv
import html
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

CREDENTIAL_ID = os.getenv("AMAZON_CREDENTIAL_ID")
CREDENTIAL_SECRET = os.getenv("AMAZON_CREDENTIAL_SECRET")
CREDENTIAL_VERSION = os.getenv("AMAZON_CREDENTIAL_VERSION")
PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

BASE_DIR = Path(__file__).parent
CSV_FILE = BASE_DIR / "offerte.csv"
HISTORY_FILE = BASE_DIR / "posted.json"

KEYWORDS = "bicicletta elettrica"
MIN_DISCOUNT = 15
MAX_ITEMS = 10
COUNTRY = "IT"

DRY_RUN = "--dry-run" in sys.argv
INSPECT = "--inspect" in sys.argv
USE_AMAZON = "--amazon" in sys.argv

RESOURCES = [
    "images.primary.large",
    "itemInfo.title",
    "offersV2.listings.price",
    "offersV2.listings.dealDetails",
]


# ---------- Messaggio e Telegram (comuni a entrambe le sorgenti) ----------

def build_message(offer: dict) -> str:
    sconto = f" (-{offer['discount']}%)" if offer.get("discount") else ""
    return (
        f"🚲 <b>{html.escape(offer['title'])}</b>\n"
        f"💶 <b>{html.escape(offer['price'])}</b>{sconto}\n\n"
        f'👉 <a href="{offer["link"]}">Vai all\'offerta</a>\n\n'
        "<i>Link affiliato: se acquisti ricevo una commissione, "
        "senza costi extra per te.</i>"
    )


def send_telegram(text: str, image_url: str | None) -> None:
    base = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
    if image_url:
        r = requests.post(f"{base}/sendPhoto", data={
            "chat_id": TELEGRAM_CHAT_ID, "photo": image_url,
            "caption": text, "parse_mode": "HTML",
        }, timeout=20)
    else:
        r = requests.post(f"{base}/sendMessage", data={
            "chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML",
        }, timeout=20)
    r.raise_for_status()


# ---------- Sorgente CSV ----------

def read_csv() -> tuple[list[str], list[dict]]:
    with CSV_FILE.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def write_csv(fieldnames: list[str], rows: list[dict]) -> None:
    with CSV_FILE.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def next_csv_offer() -> tuple[dict, list[dict], list[str]] | None:
    """Prima riga con 'pubblicato' vuoto. Salta le righe di esempio (CANCELLA)."""
    fieldnames, rows = read_csv()
    for row in rows:
        titolo = (row.get("titolo") or "").strip()
        if not titolo or "CANCELLA" in titolo.upper():
            continue
        if (row.get("pubblicato") or "").strip():
            continue
        sconto = (row.get("sconto") or "").strip()
        offer = {
            "title": titolo,
            "price": (row.get("prezzo") or "").strip(),
            "discount": int(sconto) if sconto.isdigit() else None,
            "link": (row.get("link") or "").strip(),
            "image": (row.get("immagine") or "").strip() or None,
        }
        return offer, rows, fieldnames, row
    return None


def run_csv() -> None:
    if not CSV_FILE.exists():
        sys.exit(f"File non trovato: {CSV_FILE}")
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        sys.exit("Mancano TELEGRAM_TOKEN o TELEGRAM_CHAT_ID nel file .env")

    found = next_csv_offer()
    if found is None:
        print("Nessuna offerta da pubblicare nel CSV (tutte già pubblicate o vuote).")
        return
    offer, rows, fieldnames, row = found
    message = build_message(offer)

    if DRY_RUN:
        print(message)
        print("\n[dry-run: non inviato, CSV non modificato]")
        return

    send_telegram(message, offer["image"])
    row["pubblicato"] = date.today().isoformat()
    write_csv(fieldnames, rows)
    print(f"Pubblicato: {offer['title']}")


# ---------- Sorgente Amazon (Creators API) ----------

def dig(obj, *path):
    for name in path:
        if obj is None:
            return None
        obj = getattr(obj, name, None)
    return obj


def load_history() -> set:
    if HISTORY_FILE.exists():
        return set(json.loads(HISTORY_FILE.read_text(encoding="utf-8")))
    return set()


def save_history(history: set) -> None:
    HISTORY_FILE.write_text(json.dumps(sorted(history), indent=2), encoding="utf-8")


def get_items_list(result) -> list:
    for path in (("items",), ("search_result", "items")):
        found = dig(result, *path)
        if found:
            return list(found)
    return []


def first_listing(item):
    listings = dig(item, "offers_v2", "listings") or dig(item, "offers", "listings")
    return listings[0] if listings else None


def amount_and_display(price_obj):
    money = dig(price_obj, "money") or price_obj
    return getattr(money, "amount", None), getattr(money, "display_amount", None)


def to_offer(item) -> dict | None:
    listing = first_listing(item)
    if listing is None:
        return None
    price, price_text = amount_and_display(dig(listing, "price"))
    basis_obj = dig(listing, "saving_basis") or dig(listing, "price", "saving_basis")
    basis, _ = amount_and_display(basis_obj)
    if not price or not basis or basis <= price:
        return None
    discount = round((basis - price) / basis * 100)
    if discount < MIN_DISCOUNT:
        return None
    return {
        "asin": item.asin,
        "title": dig(item, "item_info", "title", "display_value") or "Bici elettrica",
        "price": price_text or f"{price} €",
        "discount": discount,
        "link": item.detail_page_url,
        "image": dig(item, "images", "primary", "large", "url"),
    }


def run_amazon() -> None:
    from amazon_creatorsapi import AmazonCreatorsApi

    missing = [name for name, val in {
        "AMAZON_CREDENTIAL_ID": CREDENTIAL_ID,
        "AMAZON_CREDENTIAL_SECRET": CREDENTIAL_SECRET,
        "AMAZON_CREDENTIAL_VERSION": CREDENTIAL_VERSION,
        "AMAZON_PARTNER_TAG": PARTNER_TAG,
    }.items() if not val]
    if missing:
        sys.exit(f"Mancano nel file .env: {', '.join(missing)}")

    api = AmazonCreatorsApi(
        credential_id=CREDENTIAL_ID,
        credential_secret=CREDENTIAL_SECRET,
        version=CREDENTIAL_VERSION,
        tag=PARTNER_TAG,
        country=COUNTRY,
    )

    if INSPECT:
        result = api.search_items(keywords=KEYWORDS, item_count=1, resources=RESOURCES)
        items = get_items_list(result)
        if not items:
            sys.exit("Nessun risultato. Controlla credenziali e parola chiave.")
        print(repr(items[0]))
        return

    result = api.search_items(
        keywords=KEYWORDS, item_count=MAX_ITEMS,
        resources=RESOURCES, min_saving_percent=MIN_DISCOUNT,
    )
    history = load_history()
    offers = [o for o in (to_offer(i) for i in get_items_list(result)) if o]
    fresh = [o for o in offers if o["asin"] not in history]
    if not fresh:
        print("Nessuna offerta nuova sopra la soglia. Non pubblico nulla.")
        return

    offer = max(fresh, key=lambda o: o["discount"])
    message = build_message(offer)
    if DRY_RUN:
        print(message)
        print("\n[dry-run: non inviato]")
        return

    send_telegram(message, offer["image"])
    history.add(offer["asin"])
    save_history(history)
    print(f"Pubblicato: {offer['title']} (-{offer['discount']}%)")


if __name__ == "__main__":
    if USE_AMAZON or INSPECT:
        run_amazon()
    else:
        run_csv()
