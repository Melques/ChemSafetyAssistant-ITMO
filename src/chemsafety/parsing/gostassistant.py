#!/usr/bin/env python3
"""Collect GOSTAssistant search records and optionally download document pages."""
import argparse
import csv
import http.cookiejar
import json
import re
import sys
import time
from pathlib import Path

import requests

_CLI_DESCRIPTION = """Сбор doc_id с поиска gostassistent.ru и (опционально) скачивание /doc/{uuid}.

Два источника записей (достаточно указать один):
  --json-dir FOLDER   все *.json из папки (сохранённые из браузера ответы API)
  --search-url URL    адрес API-запроса; скрипт пройдёт page=1..totalPages сам

Выход (в --outdir):
  documents.csv      name(full_name),short_name,type_name,doc_groups,status,from_date,doc_id,url
  documents.jsonl    те же записи целиком (purpose и всё остальное)
  doc_ids.txt        по одному uuid на строку (для grep/wc -l)
  downloads/         оболочки /doc/{uuid} под именами веществ (только с --download)
  manifest.jsonl     журнал скачивания

Примеры:
  python collect_gost.py --json-dir chunks --outdir result
  python collect_gost.py --search-url "https://gostassistent.ru/api/search?types=1,8&oks=71" --cookies cookies.txt --outdir result --download
"""


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/html, */*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
SHELL_MARKERS = ("gostassistent.ru/_next", 'id="__next"', "_2tOqOW_wrapper")
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
META_RE = re.compile(r'<meta name="description"\s+content="([^"]*)"', re.S)

KEY_CANDIDATES = ("suggestions", "items", "results", "data", "documents", "list")


def load_cookies(path: Path) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.MozillaCookieJar()
    try:
        jar.load(str(path), ignore_discard=True, ignore_expires=True)
    except FileNotFoundError:
        print(f"cookies не найдены: {path} — сначала экспорт из залогиненного браузера", file=sys.stderr)
    return jar


def sanitize(name: str) -> str:
    name = name.strip().strip(". ")
    name = FORBIDDEN.sub("_", name)
    name = re.sub(r"\s+", " ", name)
    return name or "unnamed"


def extract_items(payload: dict | list) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in KEY_CANDIDATES:
            items = payload.get(key)
            if isinstance(items, list) and items:
                return items
        if "doc_id" in payload:
            return [payload]
    return []


def total_pages(payload: dict | list) -> int:
    if isinstance(payload, dict):
        pg = payload.get("pagination") or {}
        if isinstance(pg, dict) and isinstance(pg.get("totalPages"), int):
            return pg["totalPages"]
    return 1


def apply_page(url: str, page: int, post_body: str | None) -> tuple[str, str | None]:
    """Substitute the page placeholder or add a page query parameter."""
    if post_body is not None and "{page}" in post_body:
        return url, post_body.replace("{page}", str(page))
    if "{page}" in url:
        return url.replace("{page}", str(page)), post_body
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}page={page}", post_body


def fetch(session: requests.Session, method: str, url: str, body: str | None,
          retries: int) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            if method == "POST":
                resp = session.post(url, json=json.loads(body) if body else None,
                                    headers=HEADERS, timeout=60)
            else:
                resp = session.get(url, headers=HEADERS, timeout=60)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            print(f"  попытка {attempt}/{retries}: {exc}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2 ** attempt)
    return None


def collect_from_dir(folder: Path) -> tuple[list[dict], int]:
    items, pages = [], 1
    for path in sorted(folder.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"  не JSON, пропускаю: {path.name}", file=sys.stderr)
            continue
        got = extract_items(payload)
        print(f"  {path.name}: {len(got)} записей, totalPages={total_pages(payload)}")
        items.extend(got)
        pages = max(pages, total_pages(payload))
    return items, pages


def collect_from_api(url: str, session: requests.Session, max_pages: int,
                     post_body: str | None, retries: int, delay: float) -> tuple[list[dict], int]:
    items, pages = [], 1
    for n in range(1, max_pages + 1):
        p_url, p_body = apply_page(url, n, post_body)
        resp = fetch(session, "POST" if post_body else "GET", p_url, p_body, retries)
        if resp is None:
            print(f"  page={n}: не получен ответ — стоп", file=sys.stderr)
            break
        try:
            payload = resp.json()
        except json.JSONDecodeError:
            print(f"  page={n}: не JSON ({len(resp.content)} б, ct={resp.headers.get('Content-Type')}) — стоп", file=sys.stderr)
            break
        got = extract_items(payload)
        pages = total_pages(payload) if n == 1 else pages
        print(f"  page={n}: {len(got)} записей, totalPages={pages}")
        items.extend(got)
        if n >= pages or n >= max_pages:
            break
        time.sleep(delay)
    return items, pages


def dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        doc_id = (it.get("doc_id") or "").strip()
        if doc_id and doc_id not in seen:
            seen.add(doc_id)
            out.append(it)
    return out


def write_outputs(out: Path, items: list[dict]) -> None:
    out.mkdir(exist_ok=True, parents=True)
    csv_path = out / "documents.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "short_name", "type_name", "doc_groups", "status", "from_date", "doc_id", "url"])
        for it in items:
            doc_id = it.get("doc_id", "")
            w.writerow([
                it.get("full_name") or it.get("short_name") or "",
                it.get("short_name", ""),
                it.get("type_name", ""),
                it.get("doc_groups", ""),
                it.get("status_name", ""),
                it.get("from_date", ""),
                doc_id,
                f"https://gostassistent.ru/doc/{doc_id}" if doc_id else "",
            ])
    jl = out / "documents.jsonl"
    with jl.open("w", encoding="utf-8") as fh:
        for it in items:
            json.dump(it, fh, ensure_ascii=False)
            fh.write("\n")
    ids = out / "doc_ids.txt"
    ids.write_text("\n".join(it.get("doc_id", "") for it in items if it.get("doc_id")), encoding="utf-8")
    print(f"\nитого уникальных doc_id: {len(items)} -> {csv_path}, {jl}, {ids}")


def is_doc_shell(html: str) -> bool:
    return bool(TITLE_RE.search(html)) and any(k in html for k in SHELL_MARKERS)


def save_unique(dir_: Path, base: str, ext: str, data: bytes) -> Path:
    dest = dir_ / f"{base}{ext}"
    i = 1
    while dest.exists():
        dest = dir_ / f"{base}_{i}{ext}"
        i += 1
    dest.write_bytes(data)
    return dest


def download_docs(rows: list[dict], out: Path, session: requests.Session,
                  delay: float, retries: int) -> None:
    dl = out / "downloads"
    dl.mkdir(exist_ok=True, parents=True)
    manifest = dl / "manifest.jsonl"
    for it in rows:
        doc_id = it.get("doc_id", "")
        if not doc_id:
            continue
        base = sanitize(it.get("full_name") or it.get("short_name") or doc_id)
        url = f"https://gostassistent.ru/doc/{doc_id}"
        resp = fetch(session, "GET", url, None, retries)
        if resp is None:
            status = "failed"
            dest = None
        else:
            html = resp.content.decode("utf-8", errors="replace")
            title = TITLE_RE.search(html)
            title = title.group(1).strip() if title else ""
            if is_doc_shell(html):
                dest = save_unique(dl, base, ".html", resp.content)
                status = "ok"
                print(f"  {base[:60]} -> {dest.name} ({len(resp.content)} б)")
            else:
                dest = save_unique(dl, base, ".blocked.html", resp.content)
                status = "blocked"
                print(f"  {base[:60]} -> страница входа/капчи (cookies?)", file=sys.stderr)
        with manifest.open("a", encoding="utf-8") as fh:
            json.dump({"name": base, "doc_id": doc_id, "url": url,
                       "file": str(dest) if dest else "", "status": status}, fh, ensure_ascii=False)
            fh.write("\n")
        time.sleep(delay)


def main() -> int:
    ap = argparse.ArgumentParser(description=_CLI_DESCRIPTION)
    ap.add_argument("--json-dir", type=Path, default=None)
    ap.add_argument("--search-url", default=None)
    ap.add_argument("--post-body", default=None, help="тело POST с {page} внутри, напр. '{\"page\":{page}}'")
    ap.add_argument("--cookies", type=Path, default=None)
    ap.add_argument("--outdir", type=Path, default=Path("result"))
    ap.add_argument("--max-pages", type=int, default=200, help="потолок страниц, если totalPages врут")
    ap.add_argument("--delay", type=float, default=0.8)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--download", action="store_true", help="докачать оболочки /doc/{uuid} под именами full_name")
    args = ap.parse_args()

    if not args.json_dir and not args.search_url:
        print("укажите --json-dir (сохранённые чанки) или --search-url (API)", file=sys.stderr)
        return 2

    session = requests.Session()
    session.headers.update(HEADERS)
    if args.cookies:
        session.cookies.update(load_cookies(args.cookies))
    if args.search_url:
        session.headers.update({"Referer": "https://gostassistent.ru/catalog/search"})

    if args.json_dir:
        items, pages = collect_from_dir(args.json_dir)
    else:
        items, pages = collect_from_api(args.search_url, session, args.max_pages,
                                        args.post_body, args.retries, args.delay)
    items = dedupe(items)
    if not items:
        print("записей не собрано — проверьте ключ массива (ожидается 'suggestions')", file=sys.stderr)
        return 1
    write_outputs(args.outdir, items)

    if args.download:
        print("\nскачивание /doc/{uuid}:")
        download_docs(items, args.outdir, session, args.delay, args.retries)
    return 0


if __name__ == "__main__":
    sys.exit(main())