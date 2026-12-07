#!/usr/bin/env python3
"""Collect PDF URLs from Meganorm sitemaps and optionally download the documents."""
import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_CLI_DESCRIPTION = """meganorm.ru: sitemap.xml -> sitemap_pdf_1..5.xml -> список URL -> скачивание.

Сайт сам публикует полный перечень PDF: /sitemap.xml -> 5 карт sitemap_pdf_N.xml
(обе схемы: /Data/M/N.pdf и /Data2/M/N1/N2.pdf). Никакого перебора M/N не нужно.

Шаги:
  1. (по умолчанию) скачать индекс, собрать все .pdf-<loc> из *_pdf_*.xml
     -> urls.txt (по одному), urls.csv (scheme,M,N,N2,url), counts в stdout
  2. (--download) скачать каждый URL: id-имя Data_164_16479.pdf,
     опц. переименование по --titles CSV (url,title) и/или --first-page
     (pdftotext первой страницы -> первая непустая строка = заголовок)
  3. журнал downloads/manifest.jsonl

Запуск:
  python meganorm_sitemap.py --outdir meganorm
  python meganorm_sitemap.py --outdir meganorm --download --titles titles.csv --first-page --concurrency 8
"""


UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
BASE = "https://meganorm.ru"
RE_LOC = re.compile(r"<loc>(https://meganorm\.ru/[^<]+\.pdf)</loc>")
RE_DATA = re.compile(r"/Data/(\d+)/(\d+)\.pdf$")
RE_DATA2 = re.compile(r"/Data2/(\d+)/(\d+)/(\d+)\.pdf$")
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def get(url: str, retries: int = 3) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as exc:
            print(f"  {url}: попытка {attempt}/{retries}: {exc}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2 ** attempt)
    return None


def parse_pdf_urls(xml: bytes) -> list[str]:
    return sorted(set(RE_LOC.findall(xml.decode("utf-8", "replace"))))


def collect(out: Path) -> list[dict]:
    idx = get(f"{BASE}/sitemap.xml")
    if idx is None:
        print("не открылся sitemap.xml — проверьте сеть/UA", file=sys.stderr)
        sys.exit(1)
    pdf_maps = sorted(set(re.findall(r"<loc>(https://meganorm\.ru/sitemap/sitemap_pdf_\d+\.xml)</loc>", idx.decode())))
    print(f"карт с pdf: {len(pdf_maps)}")
    rows = []
    for sm in pdf_maps:
        body = get(sm)
        if body is None:
            print(f"  пропала карта: {sm}", file=sys.stderr)
            continue
        urls = parse_pdf_urls(body)
        print(f"  {Path(sm).name}: {len(urls)} url")
        for u in urls:
            m = RE_DATA2.match(u) or RE_DATA.match(u)
            scheme = "Data2" if RE_DATA2.match(u) else "Data"
            parts = [p for p in m.groups()] if m else []
            rows.append({"url": u, "scheme": scheme,
                         "M": parts[0] if len(parts) > 0 else "",
                         "N": parts[1] if len(parts) > 1 else "",
                         "N2": parts[2] if len(parts) > 2 else ""})
    return rows


def sanitize(name: str) -> str:
    name = name.strip().strip(". ")
    name = FORBIDDEN.sub("_", name)
    name = re.sub(r"\s+", " ", name)
    return name or "unnamed"


def id_name(url: str) -> str:
    m = RE_DATA2.match(url) or RE_DATA.match(url)
    if m:
        return "_".join(p for p in m.groups() if p)
    return Path(url).name.rsplit(".", 1)[0]


def first_page_title(pdf: Path) -> str | None:
    try:
        import subprocess
        out = subprocess.run(["pdftotext", "-f", "1", "-l", "1", str(pdf), "-"],
                             capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        s = line.strip()
        if s:
            return s
    return None


def download_one(row: dict, out: Path, titles: dict[str, str], first_page: bool,
                 retries: int) -> dict:
    url = row["url"]
    base = id_name(url)
    existing = next((f for f in out.glob(f"{base}*.pdf") if not f.name.endswith(".part")), None)
    if existing:
        return {"url": url, "file": str(existing), "status": "exists"}
    attempt_path = out / f"{base}.part"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    ok = False
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                attempt_path.write_bytes(r.read())
            ok = True
            break
        except Exception as exc:
            print(f"  {base}: попытка {attempt}/{retries}: {exc}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2 ** attempt)
    if not ok:
        return {"url": url, "file": "", "status": "failed"}
    dest = out / f"{base}.pdf"
    if titles and url in titles:
        dest = out / f"{sanitize(titles[url])} ({base}).pdf"
    elif first_page:
        t = first_page_title(attempt_path)
        if t:
            dest = out / f"{sanitize(t[:120])} ({base}).pdf"
    if dest != attempt_path:
        attempt_path.replace(dest)
    else:
        attempt_path.rename(dest)
    return {"url": url, "file": str(dest), "status": "ok", "bytes": dest.stat().st_size}


def main() -> int:
    ap = argparse.ArgumentParser(description=_CLI_DESCRIPTION)
    ap.add_argument("--outdir", type=Path, default=Path("meganorm"))
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--titles", type=Path, default=None, help="CSV заголовок url,title — имена файлов")
    ap.add_argument("--first-page", action="store_true", help="имя из первой строки PDF (нужен pdftotext)")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--only", type=Path, default=None, help="скачать только URL из файла (по строке)")
    args = ap.parse_args()

    out = args.outdir
    out.mkdir(exist_ok=True, parents=True)
    rows = collect(out)
    urls_txt = out / "urls.txt"
    urls_txt.write_text("\n".join(r["url"] for r in rows), encoding="utf-8")
    with (out / "urls.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["scheme", "M", "N", "N2", "url"])
        for r in rows:
            w.writerow([r["scheme"], r["M"], r["N"], r["N2"], r["url"]])
    print(f"итого: {len(rows)} уникальных pdf-url -> {urls_txt}, urls.csv")

    if not args.download:
        return 0

    wanted = None
    if args.only:
        wanted = set(args.only.read_text(encoding="utf-8").splitlines())
    titles = {}
    if args.titles:
        with args.titles.open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                if row.get("url") and row.get("title"):
                    titles[row["url"].strip()] = row["title"].strip()

    dl = out / "downloads"
    dl.mkdir(exist_ok=True, parents=True)
    manifest = dl / "manifest.jsonl"
    todo = [r for r in rows if not wanted or r["url"] in wanted]
    print(f"скачивание: {len(todo)} файлов, concurrency={args.concurrency}, delay={args.delay}")
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = [ex.submit(download_one, r, dl, titles, args.first_page, args.retries) for r in todo]
        done = 0
        for fut in as_completed(futs):
            res = fut.result()
            if res["status"] in ("ok", "exists"):
                done += 1
            with manifest.open("a", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False)
                fh.write("\n")
            if done % 100 == 0:
                print(f"  {done}/{len(todo)}")
            time.sleep(args.delay)
    print(f"журнал: {manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())