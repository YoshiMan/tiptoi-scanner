import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

URLS = [
    "https://cdn.ravensburger.de/db/tiptoi.csv",
    "https://ssl-static.ravensburger.de/db/tiptoi.csv",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; tiptoi-audio-finder/1.2)"
}


def fetch_csv():
    for url in URLS:
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
                    try:
                        return url, raw.decode(enc)
                    except UnicodeDecodeError:
                        continue
        except Exception as e:
            print(f"Warnung: {url} fehlgeschlagen ({e})")
    raise RuntimeError("Keine Ravensburger-CSV erreichbar.")


def format_title(file_name, url):
    raw_name = (file_name or "").strip()
    if not raw_name:
        path = urllib.parse.urlparse(url).path
        raw_name = re.sub(r"\.gme$", "", path.split("/")[-1], flags=re.IGNORECASE)

    decoded = urllib.parse.unquote(raw_name)
    # Unterstriche und Bindestriche in Leerzeichen umwandeln
    spaced = decoded.replace("_", " ").replace("-", " ")
    # CamelCase wie "WissenQuizzenFCBayernMuenchen" lesbar trennen
    spaced = re.sub(r"([a-zäöü])([A-ZÄÖÜ])", r"\1 \2", spaced)
    spaced = re.sub(r"([A-ZÄÖÜ]{2,})([A-ZÄÖÜ][a-zäöü])", r"\1 \2", spaced)
    return re.sub(r"\s+", " ", spaced).strip() or "Unbekannter Titel"


def parse_tiptoi_csv(text):
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]

    # Header-Zeile der Items suchen (enthält Items._url)
    header_idx = None
    for idx, line in enumerate(lines):
        if "Items._url" in line:
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError("Konnte 'Items._url'-Header in der CSV nicht finden.")

    items_block = "\n".join(lines[header_idx:])
    reader = csv.DictReader(io.StringIO(items_block))

    items = []
    for row in reader:
        url = (row.get("Items._url") or "").strip()
        if not url.lower().endswith(".gme"):
            continue

        item_id = (row.get("Items._id") or "").strip()
        version = (row.get("Items._version") or "").strip()
        raw_filename = (row.get("Items._fileName") or "").strip()
        title = format_title(raw_filename, url)

        items.append({
            "id": item_id,
            "version": version,
            "title": title,
            "file_name": raw_filename,
            "isbn": "",
            "ean": "",
            "article": item_id,
            "url": url,
        })

    return items


def main():
    source_url, content = fetch_csv()
    print(f"Quelle geladen: {source_url}")

    items = parse_tiptoi_csv(content)
    items.sort(key=lambda x: x["title"].lower())

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "items": items,
    }

    with open("data/books.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Erfolgreich gespeichert: {len(items)} .gme-Einträge in data/books.json")


if __name__ == "__main__":
    main()
