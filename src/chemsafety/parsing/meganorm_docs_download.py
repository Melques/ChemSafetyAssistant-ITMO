#!/usr/bin/env python3
"""Скачивание документов с meganorm.ru по списку URL.

Для каждого URL:
  1. Загружаем HTML-страницу документа.
  2. Скачиваем PDF и извлекаем первую страницу (логируем для всех).
  3. Если в <title> есть слово "Реактивы" — скачиваем полный текст.
  4. Конвертируем PDF в текст (PyPDF2) и сохраняем в data/processed.
  5. Ошибки логируем в errors.log.

Работает последовательно, освобождает память после каждого файла.

Запуск:
  python meganorm_docs_download.py
  python meganorm_docs_download.py --urls meganorm/urls.txt --out data/processed
"""
import argparse
import io
import logging
import re
import sys
import time
from pathlib import Path

import requests
from pypdf import PdfReader
from pypdf.errors import PdfReadError

# ---------------------------------------------------------------------------
# Константы
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_URLS = BASE_DIR / "src" / "chemsafety" / "parsing" / "meganorm" / "urls.txt"
DEFAULT_OUT = BASE_DIR / "data" / "processed"
COOKIE_FILE = Path(__file__).resolve().parent / "cookie.txt"

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
REACTIVES_RE = re.compile(r"Реактивы", re.IGNORECASE)

RETRIES = 3
REQUEST_TIMEOUT = 120

# ---------------------------------------------------------------------------
# Логирование
# ---------------------------------------------------------------------------
LOG_PATH = BASE_DIR / "src" / "chemsafety" / "parsing" / "meganorm_errors.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Утилиты
# ---------------------------------------------------------------------------


def load_cookies() -> dict[str, str]:
    """Загружаем cookies из cookie.txt (формат Netscape / MozillaCookieJar)."""
    cookies: dict[str, str] = {}
    if not COOKIE_FILE.exists():
        log.warning("cookie.txt не найден: %s", COOKIE_FILE)
        return cookies
    text = COOKIE_FILE.read_text(encoding="utf-8").strip()
    # Формат: name1=value1, name2=value2  (через запятую)
    for pair in text.split(","):
        pair = pair.strip()
        if "=" in pair:
            key, val = pair.split("=", 1)
            cookies[key.strip()] = val.strip()
    return cookies


def fetch_page(url: str, session: requests.Session) -> bytes | None:
    """Загружаем HTML-страницу с повторами."""
    for attempt in range(1, RETRIES + 1):
        try:
            resp = session.get(url, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:
            log.warning("  %s попытка %d/%d: %s", url, attempt, RETRIES, exc)
            if attempt < RETRIES:
                time.sleep(2 ** attempt)
    log.error("  %s не получен после %d попыток", url, RETRIES)
    return None


def fetch_pdf(url: str, session: requests.Session) -> bytes | None:
    """Загружаем PDF-файл с повторами."""
    for attempt in range(1, RETRIES + 1):
        try:
            resp = session.get(url, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            if resp.headers.get("Content-Type", "").startswith("application/pdf"):
                return resp.content
            # Иногда сервер возвращает HTML вместо PDF (капча/ошибка)
            log.warning("  %s: Content-Type=%s (ожидается pdf)", url, resp.headers.get("Content-Type"))
            return None
        except Exception as exc:
            log.warning("  %s попытка %d/%d: %s", url, attempt, RETRIES, exc)
            if attempt < RETRIES:
                time.sleep(2 ** attempt)
    log.error("  %s PDF не получен после %d попыток", url, RETRIES)
    return None


def extract_title(html: bytes) -> str:
    """Извлекаем текст из <title> через regex."""
    text = html.decode("utf-8", "replace")
    m = TITLE_RE.search(text)
    return m.group(1).strip() if m else ""


def extract_first_page_text(pdf_bytes: bytes) -> str | None:
    """Извлекаем текст первой страницы PDF. Возвращает первую непустую строку."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if not reader.pages:
        return None
    page_text = reader.pages[0].extract_text()
    reader = None  # освобождаем ссылку
    if not page_text:
        return None
    for line in page_text.splitlines():
        s = line.strip()
        if s:
            return s
    return None


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Извлекаем весь текст из PDF через PyPDF2."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    parts: list[str] = []
    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            parts.append(page_text)
    reader = None  # освобождаем ссылку
    return "\n\n".join(parts)


def sanitize_filename(name: str) -> str:
    """Делаем безопасное имя файла из заголовка."""
    forbidden = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
    name = name.strip().strip(". ")
    name = forbidden.sub("_", name)
    name = re.sub(r"\s+", " ", name)
    return name or "unnamed"


# ---------------------------------------------------------------------------
# Основная логика
# ---------------------------------------------------------------------------


def process_urls(
    urls_path: Path,
    out_dir: Path,
    skip_existing: bool = True,
) -> None:
    """Последовательно обрабатываем URL из файла."""
    out_dir.mkdir(parents=True, exist_ok=True)

    # Загружаем cookies и настраиваем сессию
    cookies = load_cookies()
    session = requests.Session()
    session.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    session.cookies.update(cookies)

    urls = urls_path.read_text(encoding="utf-8").splitlines()
    urls = [u.strip() for u in urls if u.strip()]
    log.info("Загружено %d URL из %s", len(urls), urls_path)

    stats = {"total": 0, "skipped_no_title": 0, "downloaded": 0, "errors": 0}

    for idx, url in enumerate(urls, 1):
        pdf_bytes = None
        first_page_text = None
        try:
            stats["total"] += 1

            # 1. Загружаем HTML-страницу
            html = fetch_page(url, session)
            if html is None:
                stats["errors"] += 1
                continue

            # 2. Проверяем заголовок
            title = extract_title(html)
            

            # 3. Скачиваем PDF для всех URL (логирование первой страницы)
            pdf_bytes = fetch_pdf(url, session)
            if pdf_bytes is not None:
                first_page_text = extract_text_from_pdf(pdf_bytes)[:1000]

            # Лог для каждого документа: URL + первая страница
            if first_page_text:
                log.info("[%d/%d] %s | title: %s | 1-я стр: %s",
                         idx, len(urls), url, title[:120], first_page_text[:400])
            else:
                log.info("[%d/%d] %s | title: %s | 1-я стр: (пусто/ошибка)",
                         idx, len(urls), url, title[:120])

            # Если не "Реактивы" — пропускаем
            should_download = bool(REACTIVES_RE.search(first_page_text))
            if not should_download:
                stats["skipped_no_title"] += 1
                if stats["total"] % 500 == 0:
                    log.info(
                        "  прогресс: %d/%d — скачано=%d пропущено=%d ошибки=%d",
                        idx, len(urls), stats["downloaded"],
                        stats["skipped_no_title"], stats["errors"],
                    )
                continue

            log.info("  >>> скачиваем полный текст: %s", title[:120])

            # 4. Извлекаем полный текст
            text = extract_text_from_pdf(pdf_bytes)
            if not text.strip():
                log.warning("  %s: текст пустой", url)
                stats["errors"] += 1
                pdf_bytes = None
                continue

            # 5. Сохраняем
            base_name = sanitize_filename(title)
            # Добавляем ID из URL чтобы избежать коллизий
            m = re.search(r"/(\d+)/(\d+)\.pdf$", url)
            if m:
                doc_id = f"{m.group(1)}_{m.group(2)}"
            else:
                doc_id = str(idx)

            # Проверяем существование
            out_file = out_dir / f"{base_name} ({doc_id}).txt"
            if skip_existing and out_file.exists():
                stats["skipped_no_title"] += 1  # считаем как пропущенные
                pdf_bytes = None
                continue

            out_file.write_text(text, encoding="utf-8")
            stats["downloaded"] += 1
            log.info(
                "  сохранено: %s (%d символов, %d байт)",
                out_file.name, len(text), out_file.stat().st_size,
            )

        except Exception as exc:
            stats["errors"] += 1
            log.error("  ошибка обработки %s: %s", url, exc, exc_info=True)

        finally:
            # Освобождаем память
            pdf_bytes = None
            html = None
            text = None
            first_page_text = None

        # Небольшая пауза чтобы не перегружать сервер
        time.sleep(0.3)

    # Итог
    log.info("=" * 60)
    log.info("ИТОГО: всего=%d скачано=%d пропущено=%d ошибки=%d",
             stats["total"], stats["downloaded"],
             stats["skipped_no_title"], stats["errors"])
    log.info("Журнал ошибок: %s", LOG_PATH)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--urls", type=Path, default=DEFAULT_URLS,
        help="Путь к файлу с URL (по одному на строку)",
    )
    ap.add_argument(
        "--out", type=Path, default=DEFAULT_OUT,
        help="Папка для сохранения текстовых файлов",
    )
    ap.add_argument(
        "--no-skip-existing", action="store_true",
        help="Перезаписывать существующие файлы",
    )
    args = ap.parse_args()

    if not args.urls.exists():
        log.error("Файл URL не найден: %s", args.urls)
        return 1

    process_urls(args.urls, args.out, skip_existing=not args.no_skip_existing)
    return 0


if __name__ == "__main__":
    sys.exit(main())
