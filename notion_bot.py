"""
Bot offerte bici elettriche: legge le offerte da un database Notion,
aggiunge il tag affiliato ai link Amazon, pubblica la prima non ancora
pubblicata su Telegram e scrive la data nella colonna 'Pubblicato'.
"""
import html
import os
import sys
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from dotenv import load_dotenv

load_dotenv()

NOTION_TOKEN = os.getenv("NOTION_TOKEN")
NOTION_DATABASE_ID = os.getenv("NOTION_DATABASE_ID")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG")

NOTION_VERSION = "2022-06-28"
NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}
HEADER = "🔥 <b>OFFERTE BiCi ELETTRICHE</b> 🔥"
DRY_RUN = "--dry-run" in sys.argv


def add_affiliate_tag(url: str) -> str:
    """Aggiunge il tag affiliato a un link Amazon, se non è già presente."""
    if not PARTNER_TAG or "amazon." not in url:
        return url
    parts = urlparse(url)
    query = dict(parse_qsl(parts.query))
    if "tag" not in query:
        query["tag"] = PARTNER_TAG
    return urlunparse(parts._replace(query=urlencode(query)))


def plain_text(prop: dict) -> str:
    """Estrae il testo da una proprietà 'title' o 'rich_text'."""
    parts = prop.get("title") or prop.get("rich_text") or []
    return "".join(p.get("plain_text", "") for p in parts).strip()


def next_offer() -> dict | None:
    """Prima pagina del database con 'Pubblicato' vuoto."""
    r = requests.post(
        f"https://api.notion.com/v1/databases/{NOTION_DATABASE_ID}/query",
        headers=NOTION_HEADERS,
        json={
            "filter": {"property": "Pubblicato", "date": {"is_empty": True}},
            "page_size": 20,
        },
        timeout=20,
    )
    r.raise_for_status()

    for page in r.json().get("results", []):
        p = page["properties"]
        titolo = plain_text(p.get("Titolo", {}))
        link_raw = (p.get("Link", {}).get("url") or "").strip()
        if not titolo or not link_raw or "CANCELLA" in titolo.upper():
            continue
        prezzo = plain_text(p.get("Prezzo", {}))
        sconto = p.get("Sconto", {}).get("number")
        stelle = p.get("Stelle", {}).get("number")
        return {
            "page_id": page["id"],
            "title": titolo,
            "price": prezzo,
            "discount": int(sconto) if sconto else None,
            "stars": int(stelle) if stelle else None,
            "link": add_affiliate_tag(link_raw),
        }
    return None


def build_message(o: dict) -> str:
    lines = [HEADER]
    if o["stars"]:
        lines.append(f"{o['stars']} ⭐")
    lines.append(html.escape(o["title"]))
    lines.append("")
    prezzo = f"💶 <b>{html.escape(o['price'])}</b>"
    if o["discount"]:
        prezzo += f" (-{o['discount']}%)"
    lines.append(prezzo)
    lines.append("")
    lines.append(html.escape(o["link"]))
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


def mark_published(page_id: str) -> None:
    r = requests.patch(
        f"https://api.notion.com/v1/pages/{page_id}",
        headers=NOTION_HEADERS,
        json={"properties": {"Pubblicato": {"date": {"start": date.today().isoformat()}}}},
        timeout=20,
    )
    r.raise_for_status()


def main() -> None:
    missing = [n for n, v in {
        "NOTION_TOKEN": NOTION_TOKEN,
        "NOTION_DATABASE_ID": NOTION_DATABASE_ID,
    }.items() if not v]
    if not DRY_RUN:
        missing += [n for n, v in {
            "TELEGRAM_TOKEN": TELEGRAM_TOKEN,
            "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
        }.items() if not v]
    if missing:
        sys.exit(f"Mancano le variabili: {', '.join(missing)}")

    offer = next_offer()
    if offer is None:
        print("Nessuna offerta da pubblicare nel database Notion.")
        return

    message = build_message(offer)
    if DRY_RUN:
        print(message)
        print("\n[dry-run: non inviato, Notion non modificato]")
        return

    send_telegram(message)
    mark_published(offer["page_id"])
    print(f"Pubblicato: {offer['title']}")


if __name__ == "__main__":
    main()
