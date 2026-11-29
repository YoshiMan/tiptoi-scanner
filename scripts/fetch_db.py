import csv
import io
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

URLS = [
    "https://cdn.ravensburger.de/db/tiptoi.csv",
    "https://ssl-static.ravensburger.de/db/tiptoi.csv",
    "https://cdn.ravensburger.de/db/tiptoi.xml",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; tiptoi-audio-finder/1.0)"
}


def fetch_content():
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
    raise RuntimeError("Keine Ravensburger-Produktquelle erreichbar.")


def normalize_digits(val):
    if not val:
        return ""
    return re.sub(r"[^0-9X]", "", str(val).upper())


def parse_csv(text):
    items = []
    # Trennzeichen automatisch erkennen (; oder ,)
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,")
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)

    for row in reader:
        # Spaltennamen flexibel matchen
        lower_map = {k.strip().lower(): (v.strip() if v else "") for k, v in row.items() if k}

        gme_url = ""
        for k, v in lower_map.items():
            if ".gme" in v.lower():
                gme_url = v
                break

        if not gme_url:
            continue

        if gme_url.startswith("/"):
            gme_url = "https://cdn.ravensburger.de" + gme_url
        elif not gme_url.startswith("http"):
            gme_url = "https://cdn.ravensburger.de/db/" + gme_url.lstrip("/")

        title = (
            lower_map.get("titel")
            or lower_map.get("title")
            or lower_map.get("name")
            or lower_map.get("produktname")
            or "Unbekannter Titel"
        )
        isbn = normalize_digits(lower_map.get("isbn", ""))
        ean = normalize_digits(lower_map.get("ean", ""))
        article = normalize_digits(
            lower_map.get("artikelnr")
            or lower_map.get("artikelnummer")
            or lower_map.get("article")
            or lower_map.get("id")
            or ""
        )

        # Bei deutschen tiptoi-Büchern ist ISBN-13 oft identisch mit der EAN (978-3-473-...)
        if not isbn and ean.startswith("978"):
            isbn = ean
        if not ean and isbn.startswith("978"):
            ean = isbn

        items.append({
            "title": title,
            "isbn": isbn,
            "ean": ean,
            "article": article,
            "url": gme_url,
        })

    return items


def parse_xml(text):
    items = []
    root = ET.fromstring(text)
    for elem in root.iter():
        gme_url = ""
        for child in elem:
            if child.text and ".gme" in child.text.lower():
                gme_url = child.text.strip()
                break
        if not gme_url:
            continue

        if gme_url.startswith("/"):
            gme_url = "https://cdn.ravensburger.de" + gme_url

        data = {c.tag.lower(): (c.text.strip() if c.text else "") for c in elem}
        title = data.get("title") or data.get("titel") or data.get("name") or "Unbekannter Titel"
        isbn = normalize_digits(data.get("isbn", ""))
        ean = normalize_digits(data.get("ean", ""))
        article = normalize_digits(data.get("article") or data.get("id") or "")

        if not isbn and ean.startswith("978"):
            isbn = ean
        if not ean and isbn.startswith("978"):
            ean = isbn

        items.append({
            "title": title,
            "isbn": isbn,
            "ean": ean,
            "article": article,
            "url": gme_url,
        })
    return items


def main():
    source_url, content = fetch_content()
    print(f"Quelle geladen: {source_url}")

    if source_url.endswith(".xml") or content.lstrip().startswith("<"):
        items = parse_xml(content)
    else:
        items = parse_csv(content)

    # Duplikate anhand von URL + EAN bereinigen
    seen = set()
    unique_items = []
    for item in items:
        key = (item["url"], item["ean"], item["title"])
        if key not in seen:
            seen.add(key)
            unique_items.append(item)

    unique_items.sort(key=lambda x: x["title"].lower())

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(unique_items),
        "items": unique_items,
    }

    with open("data/books.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Erfolgreich gespeichert: {len(unique_items)} Einträge in data/books.json")


if __name__ == "__main__":
    main()
