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
    "User-Agent": "Mozilla/5.0 (compatible; tiptoi-audio-finder/1.3)"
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
    spaced = decoded.replace("_", " ").replace("-", " ")
    spaced = re.sub(r"([a-zäöü])([A-ZÄÖÜ])", r"\1 \2", spaced)
    spaced = re.sub(r"([A-ZÄÖÜ]{2,})([A-ZÄÖÜ][a-zäöü])", r"\1 \2", spaced)
    return re.sub(r"\s+", " ", spaced).strip() or "Unbekannter Titel"


def load_isbn_map():
    path = "data/isbn_map.json"
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        normalized = {}
        for k, v in data.items():
            clean_key = re.sub(r"[^0-9X]", "", str(k).upper())
            if not clean_key:
                continue
            if isinstance(v, str):
                normalized[clean_key] = {"title": v, "file_name": "", "id": ""}
            elif isinstance(v, dict):
                normalized[clean_key] = {
                    "title": (v.get("title") or "").strip(),
                    "file_name": (v.get("file_name") or "").strip(),
                    "id": (v.get("id") or "").strip(),
                }
        return normalized
    except Exception as e:
        print(f"Warnung beim Lesen von {path}: {e}")
        return {}


def fetch_openlibrary_title(isbn):
    url = f"https://openlibrary.org/api/books?bibkeys=ISBN:{urllib.parse.quote(isbn)}&format=json&jscmd=data"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            entry = data.get(f"ISBN:{isbn}")
            if entry and entry.get("title"):
                return entry["title"].strip()
    except Exception:
        pass
    return ""


def tokenize_words(text):
    words = re.findall(r"[a-zäöüß0-9]{3,}", (text or "").lower())
    stopwords = {"tiptoi", "ravensburger", "band", "teil", "der", "die", "das", "und", "mit", "fuer", "für"}
    return [w for w in words if w not in stopwords]


def parse_tiptoi_csv(text, isbn_map):
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]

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
            "isbns": [],
            "book_titles": [],
            "article": item_id,
            "url": url,
        })

    # ISBN-Zuordnungen auf passende .gme-Einträge mappen
    for code, mapping in isbn_map.items():
        mapped_title = mapping.get("title") or fetch_openlibrary_title(code)
        target_id = mapping.get("id", "")
        target_file = mapping.get("file_name", "")

        matched = []
        if target_id:
            matched = [it for it in items if it["id"] == target_id]
        elif target_file:
            matched = [it for it in items if it["file_name"].lower() == target_file.lower()]
        elif mapped_title:
            words = tokenize_words(mapped_title)
            if words:
                scored = []
                for it in items:
                    hay = f"{it['title']} {it['file_name']}".lower()
                    score = sum(1 for w in words if w in hay)
                    if score > 0:
                        scored.append((score, it))
                scored.sort(key=lambda x: x[0], reverse=True)
                if scored:
                    matched = [scored[0][1]]

        for it in matched:
            if code not in it["isbns"]:
                it["isbns"].append(code)
            if mapped_title and mapped_title not in it["book_titles"]:
                it["book_titles"].append(mapped_title)

    return items


def main():
    source_url, content = fetch_csv()
    print(f"Quelle geladen: {source_url}")

    isbn_map = load_isbn_map()
    print(f"Geladene ISBN-Einträge: {len(isbn_map)}")

    items = parse_tiptoi_csv(content, isbn_map)
    items.sort(key=lambda x: x["title"].lower())

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "isbn_map": isbn_map,
        "items": items,
    }

    with open("data/books.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Erfolgreich gespeichert: {len(items)} .gme-Einträge in data/books.json")


if __name__ == "__main__":
    main()
