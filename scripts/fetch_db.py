import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

URLS = [
    "https://cdn.ravensburger.de/db/tiptoi.csv",
    "https://ssl-static.ravensburger.de/db/tiptoi.csv",
    "https://cdn.ravensburger.de/db/tiptoi.xml",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; tiptoi-audio-finder/1.1)"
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


def title_from_url(url):
    path = urllib.parse.urlparse(url).path
    filename = path.split("/")[-1]
    stem = re.sub(r"\.gme$", "", filename, flags=re.IGNORECASE)
    stem = urllib.parse.unquote(stem)
    # Typische Präfixe wie CREATE_ oder Produkt-IDs am Anfang aufräumen
    cleaned = re.sub(r"^[A-Z0-9]+[-_]", "", stem) if "_" in stem or "-" in stem else stem
    cleaned = cleaned.replace("_", " ").replace("-", " ")
    # CamelCase trennen (z. B. WissenQuizzenFCBayernMuenchen -> Wissen Quizzen FC Bayern Muenchen)
    cleaned = re.sub(r"([a-z])([A-Z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or filename


def extract_13_digit_code(values):
    for v in values:
        if not v:
            continue
        match = re.search(r"\b(978\d{10}|400\d{10}|\d{13})\b", str(v))
        if match:
            return match.group(1)
    return ""


def parse_csv(text):
    items = []
    lines = [line for line in text.splitlines() if line.strip()]
    print("Erste 5 Rohzeilen der Quelle:")
    for line in lines[:5]:
        print("  ", line[:240])

    sample = "\n".join(lines[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,|\t")
        delim = dialect.delimiter
    except csv.Error:
        delim = ";" if ";" in lines[0] else ","

    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
    rows = list(reader)
    if not rows:
        return items

    # Prüfen, ob erste Zeile wie ein Header aussieht
    first_row = rows[0]
    has_header = any(
        any(k in cell.lower() for k in ("title", "titel", "name", "isbn", "ean", "gme", "url", "art", "id"))
        for cell in first_row
    )

    if has_header:
        headers = [h.strip().lower() for h in first_row]
        print("Erkannte Spalten:", headers)
        data_rows = rows[1:]
    else:
        print("Kein Header erkannt – nutze Spaltenindexierung.")
        headers = [f"col_{i}" for i in range(len(first_row))]
        data_rows = rows

    for row in data_rows:
        if not row:
            continue
        row_map = {
            headers[i]: row[i].strip()
            for i in range(min(len(headers), len(row)))
            if row[i] and row[i].strip()
        }

        gme_url = ""
        for val in row_map.values():
            if ".gme" in val.lower():
                gme_url = val
                break

        if not gme_url:
            continue

        if gme_url.startswith("/"):
            gme_url = "https://cdn.ravensburger.de" + gme_url
        elif not gme_url.startswith("http"):
            gme_url = "https://cdn.ravensburger.de/db/" + gme_url.lstrip("/")

        title = ""
        for key in ("titel", "title", "produktname", "productname", "name", "bezeichnung"):
            if key in row_map:
                title = row_map[key]
                break
        if not title:
            title = title_from_url(gme_url)

        isbn = normalize_digits(row_map.get("isbn", ""))
        ean = normalize_digits(row_map.get("ean", "") or row_map.get("gtin", ""))
        article = ""
        for key in ("artikelnr", "artikelnummer", "article", "articlenumber", "sku", "id"):
            if key in row_map and row_map[key] != gme_url:
                article = normalize_digits(row_map[key])
                break

        found_13 = extract_13_digit_code(row_map.values())
        if not ean and found_13:
            ean = found_13
        if not isbn and (ean.startswith("978") or ean.startswith("979")):
            isbn = ean
        if not ean and (isbn.startswith("978") or isbn.startswith("979")):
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
        title = (
            data.get("title")
            or data.get("titel")
            or data.get("name")
            or title_from_url(gme_url)
        )
        isbn = normalize_digits(data.get("isbn", ""))
        ean = normalize_digits(data.get("ean", "") or data.get("gtin", ""))
        article = normalize_digits(data.get("article") or data.get("id") or "")

        found_13 = extract_13_digit_code(data.values())
        if not ean and found_13:
            ean = found_13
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
    
