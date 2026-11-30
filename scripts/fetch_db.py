import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

OAUTH_TOKEN_URL = "https://oauth.ravensburger.com/oauth/token"
OAUTH_CLIENT_ID = "tiptoi-manager-v2"
OAUTH_CLIENT_SECRET = "CYmWkYyhY3traWuGd5cHcNV"
API_CATALOG_URL = "https://ttapiv2.ravensburger.com/api/v2/catalog/de_DE"

CSV_URLS = [
    "https://cdn.ravensburger.de/db/tiptoi.csv",
    "https://ssl-static.ravensburger.de/db/tiptoi.csv",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; tiptoi-audio-finder/1.4)"
}


def format_title(file_name, url):
    raw_name = (file_name or "").strip()
    if not raw_name and url:
        path = urllib.parse.urlparse(url).path
        raw_name = re.sub(r"\.gme$", "", path.split("/")[-1], flags=re.IGNORECASE)

    decoded = urllib.parse.unquote(raw_name)
    spaced = decoded.replace("_", " ").replace("-", " ")
    spaced = re.sub(r"([a-zäöü])([A-ZÄÖÜ])", r"\1 \2", spaced)
    spaced = re.sub(r"([A-ZÄÖÜ]{2,})([A-ZÄÖÜ][a-zäöü])", r"\1 \2", spaced)
    return re.sub(r"\s+", " ", spaced).strip() or "Unbekannter Titel"


def fetch_api_catalog():
    try:
        form_data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("utf-8")
        req = urllib.request.Request(
            OAUTH_TOKEN_URL,
            data=form_data,
            headers={
                "Host": "oauth.ravensburger.com",
                "User-Agent": "tiptoiManager/5.2",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            token_data = json.loads(resp.read().decode("utf-8"))

        access_token = token_data.get("access_token")
        if not access_token:
            print("API-Hinweis: Kein access_token erhalten.")
            return []

        cat_req = urllib.request.Request(
            API_CATALOG_URL,
            headers={
                "Host": "ttapiv2.ravensburger.com",
                "Accept": "*/*",
                "User-Agent": "tiptoiManager/5.2",
                "X-Unity-Version": "2021.3.30f1",
                "Authorization": f"Bearer {access_token}",
            },
        )
        with urllib.request.urlopen(cat_req, timeout=25) as resp:
            catalog = json.loads(resp.read().decode("utf-8"))

        products = catalog.get("products") or []
        if not products:
            print("API-Hinweis: Katalog ist leer – falle auf tiptoi.csv zurück.")
            return []

        items = []
        for prod in products:
            if not isinstance(prod, dict):
                continue
            item_id = str(prod.get("id") or "").strip()
            raw_name = str(prod.get("name") or "").strip()
            game_files = prod.get("gameFiles") or []

            for gf in game_files:
                if not isinstance(gf, dict):
                    continue
                url = str(gf.get("url") or "").strip()
                if not url or ".gme" not in url.lower().split("?")[0]:
                    continue
                file_name = str(gf.get("fileName") or "").strip()
                version = str(gf.get("version") or "").strip()
                title = raw_name or format_title(file_name, url)
                items.append({
                    "id": item_id,
                    "version": version,
                    "title": title,
                    "file_name": file_name,
                    "isbns": [],
                    "book_titles": [],
                    "article": item_id,
                    "url": url,
                })

        print(f"API-Katalog geladen: {len(items)} .gme-Einträge.")
        return items
    except Exception as exc:
        print(f"API-Fallback ausgelöst ({exc}) – nutze tiptoi.csv.")
        return []


def fetch_csv_text():
    for url in CSV_URLS:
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


def parse_tiptoi_csv(text):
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
        if not url.lower().split("?")[0].endswith(".gme"):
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

    return items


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


def enrich_with_isbn_map(items, isbn_map):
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


def main():
    items = fetch_api_catalog()
    source_label = "ttapiv2 API"

    if not items:
        source_url, content = fetch_csv_text()
        source_label = source_url
        items = parse_tiptoi_csv(content)

    isbn_map = load_isbn_map()
    enrich_with_isbn_map(items, isbn_map)

    items.sort(key=lambda x: x["title"].lower())

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": source_label,
        "count": len(items),
        "isbn_map": isbn_map,
        "items": items,
    }

    with open("data/books.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"Erfolgreich gespeichert: {len(items)} Einträge aus '{source_label}' in data/books.json")


if __name__ == "__main__":
    main()
