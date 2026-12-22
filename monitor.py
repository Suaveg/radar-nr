import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as cffi_requests
except ImportError:
    cffi_requests = None

try:
    from seleniumbase import SB
except ImportError:
    SB = None

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz  # PyMuPDF fallback
    except ImportError:
        fitz = None

try:
    import pytesseract
    from PIL import Image
except ImportError:
    pytesseract = None
    Image = None

try:
    import docx as python_docx
except ImportError:
    python_docx = None

try:
    from pywebpush import WebPushException, webpush
except ImportError:
    webpush = None
    WebPushException = Exception

TZ = ZoneInfo("Europe/Warsaw")

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
    "Upgrade-Insecure-Requests": "1",
}

SESSION = requests.Session()
SESSION.headers.update(BROWSER_HEADERS)

SOURCES_FILE = "sources.json"
STATE_FILE = "state.json"
GARMIN_FEED_FILE = "docs/feed.json"
PHONE_FEED_FILE = "docs/feed-full.json"
ICS_FILE = "docs/kalendarz.ics"

MAX_GARMIN_ITEMS = 16
MAX_GARMIN_EVENTS = 10
MAX_PHONE_ITEMS = 120
MAX_PHONE_EVENTS = 40
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB

MEETING_TRIGGERS = (
    "sesj", "komisj", "posiedzeni", "zawiadomieni", "zwołani", "zwolani", "harmonogram", "obrad"
)

MONTHS_PL = {
    "stycznia": 1, "styczen": 1, "styczeń": 1,
    "lutego": 2, "luty": 2,
    "marca": 3, "marzec": 3,
    "kwietnia": 4, "kwiecien": 4, "kwiecień": 4,
    "maja": 5, "maj": 5,
    "czerwca": 6, "czerwiec": 6,
    "lipca": 7, "lipiec": 7,
    "sierpnia": 8, "sierpien": 8, "sierpień": 8,
    "września": 9, "wrzesnia": 9, "wrzesień": 9,
    "października": 10, "pazdziernika": 10, "październik": 10,
    "listopada": 11, "listopad": 11,
    "grudnia": 12, "grudzien": 12, "grudzień": 12,
}

# Format urzędowy z pism i PDF: "w dniu 28 grudnia 2026 r. o godz. 14:00"
DATE_TIME_RE = re.compile(
    r"(?:dniu|dnia|terminie|dn\.?)?\s*"
    r"(?P<day>\d{1,2})[\.\-\/\s]+"
    r"(?P<month>\d{1,2}|stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|"
    r"wrze[sś]nia|pa[zź]dziernika|listopada|grudnia)"
    r"[\.\-\/\s]+(?P<year>20\d{2})\s*(?:r\.?|roku)?"
    r".{0,70}?"
    r"(?:godz\.?|godzinie|o\s+g\.?)\s*(?P<hour>\d{1,2})[:\.](?P<minute>\d{2})",
    re.IGNORECASE | re.DOTALL,
)

# Format tabelaryczny z eSesji: "29.12.2026 10:00", "29.12.2026, 10:00" lub "2026-12-29 10:00"
TABLE_DATETIME_DMY_RE = re.compile(
    r"(?P<day>\d{1,2})[\.\-](?P<month>\d{1,2})[\.\-](?P<year>20\d{2})\s*[,r\.]*\s+(?P<hour>\d{1,2}):(?P<minute>\d{2})"
)
TABLE_DATETIME_ISO_RE = re.compile(
    r"(?P<year>20\d{2})-(?P<month>\d{2})-(?P<day>\d{2})[T\s]+(?P<hour>\d{2}):(?P<minute>\d{2})"
)

DATE_ONLY_RE = re.compile(
    r"(?P<day>\d{1,2})[\.\-](?P<month>\d{1,2})[\.\-](?P<year>20\d{2})"
)

COMMITTEE_NAME_RE = re.compile(
    r"(Komisj[aieę]\s+(?:(?!\bporządek\b|\b(?:zawiadomieni|posiedzeni|odbędzie|zwołuje|w\s+dniu|z\s+dnia|na\s+dzień|dnia\s+\d))[A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż0-9,\-\s]){3,85})",
    re.IGNORECASE,
)

ESESJA_SECTIONS = [
    ("Sesje", ("posiedzeni", "sesje", "sesji", "kalendarz", "harmonogram")),
    ("Komisje", ("komisj",)),
    ("Interpelacje", ("interpelacj", "zapytani")),
    ("Uchwały", ("uchwal", "uchwał", "rejestr_uchwal", "rejestr-uchwal")),
    ("Głosowania", ("glosowani", "głosowani", "wyniki")),
    ("Transmisje", ("transmisj", "nagran", "wideo")),
]

GENERIC_LINK_LABELS = {
    "szczegóły", "szczegoly", "zobacz", "więcej", "wiecej", "otwórz", "otworz",
    "pobierz", "pdf", "dokument", "treść", "tresc", "podgląd", "podglad",
    "wyniki", "transmisja", "oglądaj", "ogladaj", "pokaż", "pokaz",
}

SKIP_NAV_WORDS = (
    "rejestr zmian", "mapa serwisu", "mapa biuletynu", "instrukcja obsługi",
    "polityka prywatności", "polityce prywatności", "polityki prywatności",
    "deklaracja dostępności", "ostatnie zmiany", "strona główna", "przejdź do",
    "wróć na początek", "alt +", "alt+", "przydatne informacje", "aktualności",
    "cookies", "cookie", "rodo", "redakcja bip", "redakcja serwisu", "kontakt",
    "pomoc", "wersja kontrastowa", "wysoki kontrast", "powiększ czcionkę",
    "pomniejsz czcionkę", "szukaj w bip", "wyszukiwarka", "logowanie", "zaloguj",
    "archiwum bip", "powrót", "więcej", "czytaj więcej", "zobacz więcej",
    "zobacz wszystkie", "podmiot udostępniający", "statystyki", "dane teleadresowe",
    "godziny pracy", "menu główne", "nawigacja", "skróty klawiszowe",
    "panel redakcyjny", "drukuj", "wersja do druku", "następna", "poprzednia",
    "pierwsza", "ostatnia", "dostępny urząd", "bip.gov.pl", "regulamin",
)


def clean_text(text: str, max_len: int | None = None) -> str:
    cleaned = " ".join((text or "").split())
    if max_len and len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def make_id(*parts: str) -> str:
    raw = "|".join(parts).encode("utf-8", errors="ignore")
    return hashlib.sha1(raw).hexdigest()[:14]


def matches_filters(text: str, keywords: list[str], ignore: list[str]) -> bool:
    low = text.lower()
    if ignore and any(w.lower() in low for w in ignore):
        return False
    if keywords and not any(w.lower() in low for w in keywords):
        return False
    return True


def is_meeting_related(text: str) -> bool:
    low = text.lower()
    return any(t in low for t in MEETING_TRIGGERS)


def committee_allowed(title: str, cal_cfg: dict) -> tuple[bool, str]:
    """Zwraca (czy_pasuje, typ: 'S' dla sesji lub 'K' dla komisji)."""
    low = title.lower()
    if "komisj" in low:
        allowed = cal_cfg.get("committees", [])
        if not allowed:
            return False, "K"
        if "*" in allowed:
            return True, "K"
        return any(c.lower() in low for c in allowed), "K"
    if "sesj" in low or "obrad" in low or "posiedzeni" in low:
        return bool(cal_cfg.get("sessions", True)), "S"
    return False, "S"



def fetch_via_worker_proxy(url: str, timeout: int = 20):
    worker_url = os.environ.get("PUSH_WORKER_URL", "").strip().rstrip("/")
    worker_secret = os.environ.get("PUSH_API_SECRET", "").strip()
    if not (worker_url and worker_secret):
        return None
    host = urlparse(url).netloc.lower()
    if "esesja.pl" not in host:
        return None
    try:
        proxy_url = f"{worker_url}/proxy"
        resp = requests.get(
            proxy_url,
            params={"url": url},
            headers={"Authorization": f"Bearer {worker_secret}"},
            timeout=timeout,
        )
        if resp.status_code < 400:
            # Normalize resp.url to target URL for relative link resolution
            resp.url = url
            return resp
        print(f"  [WARN] Worker /proxy zwrócił HTTP {resp.status_code} dla {url}")
        return None
    except Exception as exc:
        print(f"  [WARN] Błąd Worker /proxy dla {url}: {exc}")
        return None


def fetch_url(url: str, timeout: int = 18, referer: str | None = None):
    """Pobiera URL przez Worker /proxy (dla eSesja), requests.Session lub curl_cffi."""
    if "esesja.pl" in urlparse(url).netloc.lower():
        proxied = fetch_via_worker_proxy(url, timeout=max(timeout, 20))
        if proxied is not None:
            return proxied

    extra_headers = {}
    if referer:
        extra_headers["Referer"] = referer

    last_err = None
    last_resp = None

    try:
        resp = SESSION.get(url, headers=extra_headers, timeout=timeout)
        if resp.status_code < 400:
            return resp
        last_resp = resp
        last_err = f"HTTP {resp.status_code}"
    except Exception as exc:
        last_err = str(exc)

    if cffi_requests is not None:
        try:
            cffi_headers = {
                "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
            }
            if referer:
                cffi_headers["Referer"] = referer
            resp2 = cffi_requests.get(
                url,
                impersonate="chrome",
                headers=cffi_headers,
                timeout=timeout,
            )
            if resp2.status_code < 400:
                return resp2
            last_resp = resp2
            last_err = f"curl_cffi HTTP {resp2.status_code}"
        except Exception as exc:
            last_err = f"{last_err} | curl_cffi: {exc}"

    diag_extra = ""
    if last_resp is not None:
        srv = last_resp.headers.get("Server", "-")
        cf = last_resp.headers.get("CF-Ray", "-")
        snippet = clean_text(getattr(last_resp, "text", "") or "", 140)
        diag_extra = f" | Server={srv} CF-Ray={cf} | Body='{snippet}'"

    print(f"  [WARN] Błąd pobierania {url}: {last_err}{diag_extra}")
    return None

def is_nav_chrome(a_tag, text: str) -> bool:
    low = text.lower()
    if any(skip in low for skip in SKIP_NAV_WORDS):
        return True
    if low.isdigit() or len(low) <= 2:
        return True

    for parent in a_tag.parents:
        pname = getattr(parent, "name", "")
        if pname in ("header", "nav", "footer", "aside"):
            return True
        if pname in ("div", "ul", "section"):
            pid = str(parent.get("id") or "").lower()
            pcls = " ".join(str(c) for c in (parent.get("class") or [])).lower()
            attrs = f"{pid} {pcls}"
            if any(safe in attrs for safe in ("tresc", "printarea", "main-content", "bip-content")):
                continue
            if any(k in attrs for k in (
                "skiplink", "skip-link", "skip-nav", "header", "footer", "stopka",
                "naglow", "accessibility", "cookie", "wcag", "top-menu", "topbar",
                "leftmenu", "rightmenu", "bipmenu", "sidebar", "menu_gorne",
                "menu_lewe", "breadcrumbs", "okruszki", "pagination", "pager"
            )):
                return True
    return False


def find_main_links(soup: BeautifulSoup) -> tuple[list, str]:
    for a in soup.find_all("a", href=True)[:15]:
        href = a["href"].strip()
        txt = a.get_text(" ", strip=True).lower()
        if href.startswith("#") and len(href) > 1 and ("treś" in txt or "tresc" in txt or "zawarto" in txt):
            target_id = href[1:]
            target = soup.find(id=target_id) or soup.find(attrs={"name": target_id})
            if target:
                inside = target.find_all("a", href=True)
                if len(inside) >= 3:
                    return inside, f"#{target_id} (wrapper)"
                parent = target.parent
                if parent and parent.name not in ("body", "html"):
                    parent_links = parent.find_all("a", href=True)
                    if 3 <= len(parent_links) <= 450:
                        return parent_links, f"parent(#{target_id})<{parent.name}>"
                after = target.find_all_next("a", href=True)
                if after:
                    return after, f"after(#{target_id})"

    for sel in (
        "#printArea", "#skip-tresc", "main", "[role='main']",
        "#tresc", ".tresc", "#bipContent", ".bip-content",
        "#main-content", ".main-content", "#content", ".content", "article"
    ):
        node = soup.select_one(sel)
        if node:
            links = node.find_all("a", href=True)
            if len(links) >= 3:
                return links, sel

    return soup.find_all("a", href=True), "full-soup"


def parse_rss_xml(content: bytes, src: dict, now_label: str) -> list[dict]:
    entries = []
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return entries

    for item in root.findall(".//item")[:12]:
        title = clean_text(item.findtext("title") or "")
        link = (item.findtext("link") or src["url"]).strip()
        if title:
            entries.append({
                "id": make_id(src["code"], title, link),
                "s": src["code"],
                "d": now_label,
                "t": title,
                "u": link,
            })

    if not entries:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns)[:12]:
            title = clean_text(entry.findtext("a:title", default="", namespaces=ns))
            link_el = entry.find("a:link", ns)
            link = link_el.attrib.get("href", src["url"]) if link_el is not None else src["url"]
            if title:
                entries.append({
                    "id": make_id(src["code"], title, link),
                    "s": src["code"],
                    "d": now_label,
                    "t": title,
                    "u": link,
                })
    return entries


# ==============================================================================
# PARSER ESESJA (POSIEDZENIA, KOMISJE, INTERPELACJE, UCHWAŁY, GŁOSOWANIA, TRANSMISJE)
# ==============================================================================
def discover_esesja_sections(soup: BeautifulSoup, base_url: str) -> list[tuple[str, str]]:
    """Automatycznie znajduje linki zakładek eSesji na stronie głównej portalu."""
    base_host = urlparse(base_url).netloc.lower()
    base_norm = base_url.rstrip("/")
    found: dict[str, str] = {}

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(base_url, href)
        parsed = urlparse(full)
        if parsed.netloc.lower() != base_host or full.rstrip("/") == base_norm:
            continue

        txt = clean_text(a.get_text(" ", strip=True)).lower()
        path_q = (parsed.path + "?" + parsed.query).lower()
        hay = f"{txt} {path_q}"

        for label, patterns in ESESJA_SECTIONS:
            if label in found:
                continue
            if any(p in hay for p in patterns):
                # Preferuj strony list/zakładek (nie pojedyncze PDF-y)
                if not path_q.endswith(".pdf"):
                    found[label] = full
                    break

    return [(lbl, found[lbl]) for lbl, _ in ESESJA_SECTIONS if lbl in found]


def format_esesja_title(raw_title: str, category_label: str) -> str:
    cleaned = clean_text(raw_title, 150)
    if not category_label or category_label == "eSesja":
        return cleaned
    low = cleaned.lower()
    prefix_hints = {
        "Interpelacje": ("interpelacj", "zapytani"),
        "Uchwały": ("uchwał", "uchwal"),
        "Głosowania": ("głosow", "glosow"),
        "Transmisje": ("transmisj", "nagrani"),
        "Komisje": ("komisj",),
        "Sesje": ("sesj", "posiedzeni"),
    }
    if any(h in low for h in prefix_hints.get(category_label, ())):
        return cleaned
    return f"[{category_label}] {cleaned}"


def parse_esesja_page(
    soup: BeautifulSoup,
    base_url: str,
    src: dict,
    now_label: str,
    category_label: str = "eSesja",
    limit: int = 6,
) -> list[dict]:
    """Wyciąga wpisy z tabel i list eSesji (obsługuje także wiersze z przyciskiem 'Szczegóły')."""
    entries = []
    seen_urls = set()
    base_norm = base_url.rstrip("/")

    # 1. Wiersze tabel (najczęstszy układ w eSesji: Interpelacje, Rejestr uchwał, Głosowania, Posiedzenia)
    for tr in soup.find_all("tr"):
        links = tr.find_all("a", href=True)
        if not links:
            continue
        cells = [clean_text(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        cells = [c for c in cells if c and c.lower() not in GENERIC_LINK_LABELS]

        best_link = None
        best_text = ""
        for a in links:
            href = a["href"].strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            txt = clean_text(a.get_text(" ", strip=True))
            if is_nav_chrome(a, txt) and txt.lower() not in GENERIC_LINK_LABELS:
                continue
            full_url = urljoin(base_url, href)
            if full_url.rstrip("/") == base_norm:
                continue
            # Preferuj link z opisowym tekstem, w przeciwnym razie pierwszy poprawny link z wiersza
            if len(txt) >= 12 and txt.lower() not in GENERIC_LINK_LABELS:
                best_link = full_url
                best_text = txt
                break
            if best_link is None:
                best_link = full_url
                best_text = txt

        if not best_link or best_link in seen_urls:
            continue

        # Jeśli tekst samego linku jest krótki (np. "Szczegóły", nr uchwały), użyj treści całego wiersza tabeli
        if len(best_text) < 16 or best_text.lower() in GENERIC_LINK_LABELS:
            row_summary = " • ".join(cells[:4])
            title_raw = row_summary if len(row_summary) >= 10 else best_text
        else:
            title_raw = best_text

        if len(title_raw) < 8:
            continue

        seen_urls.add(best_link)
        final_title = format_esesja_title(title_raw, category_label)
        entries.append({
            "id": make_id(src["code"], final_title, best_link),
            "s": src["code"],
            "d": now_label,
            "t": final_title,
            "u": best_link,
        })
        if len(entries) >= limit:
            return entries

    # 2. Fallback: linki kart/list poza tabelami (np. kafelki transmisji, lista posiedzeń)
    segments = (
        "/posiedzeni", "/transmisj", "/glosowani", "/uchwal",
        "/interpelacj", "/dokument", "/komisj", "/sesj", "/porzad",
        "/harmonogram", "idposiedzenia", "posiedzenie", "uchwala", "interpelacja"
    )
    main_links, _ = find_main_links(soup)
    for a in main_links:
        href = a["href"].strip()
        text = clean_text(a.get_text(" ", strip=True))
        if len(text) < 8 or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        if is_nav_chrome(a, text):
            continue
        low_href = href.lower()
        if category_label != "eSesja" or any(seg in low_href for seg in segments):
            full_url = urljoin(base_url, href)
            if full_url in seen_urls or full_url.rstrip("/") == base_norm:
                continue
            seen_urls.add(full_url)
            final_title = format_esesja_title(text, category_label)
            entries.append({
                "id": make_id(src["code"], final_title, full_url),
                "s": src["code"],
                "d": now_label,
                "t": final_title,
                "u": full_url,
            })
            if len(entries) >= limit:
                break

    return entries


def extract_table_events_from_soup(soup: BeautifulSoup, base_url: str, src: dict) -> list[dict]:
    """Wyłapuje terminy sesji i komisji z tabel eSesji (np. '29.12.2026 10:00' bez słowa 'godz.')."""
    now = datetime.now(TZ)
    cal_cfg = src.get("calendar") or {"sessions": True, "committees": ["*"]}
    events = []
    seen_ts = set()

    for tr in soup.find_all("tr"):
        row_text = clean_text(tr.get_text(" ", strip=True))
        if len(row_text) < 12 or not is_meeting_related(row_text):
            continue

        # 1) Najpierw klasyczny parser ze słowem "godz."
        row_link = base_url
        a = tr.find("a", href=True)
        if a and not a["href"].startswith(("#", "javascript:")):
            row_link = urljoin(base_url, a["href"])

        std = parse_datetimes_from_text(row_text, row_text, src, row_link, False)
        for ev in std:
            if ev["at"] not in seen_ts:
                seen_ts.add(ev["at"])
                events.append(ev)

        # 2) Format tabelaryczny bez słowa "godz." (DD.MM.RRRR HH:MM lub RRRR-MM-DD HH:MM)
        for pattern in (TABLE_DATETIME_DMY_RE, TABLE_DATETIME_ISO_RE):
            for m in pattern.finditer(row_text):
                try:
                    dt = datetime(
                        int(m.group("year")),
                        int(m.group("month")),
                        int(m.group("day")),
                        int(m.group("hour")),
                        int(m.group("minute")),
                        tzinfo=TZ,
                    )
                except ValueError:
                    continue
                if dt <= now or dt > now + timedelta(days=90):
                    continue
                ts = int(dt.timestamp())
                if ts in seen_ts:
                    continue

                cm = COMMITTEE_NAME_RE.search(row_text)
                ev_title = clean_text(cm.group(1).rstrip(" ,.-:;"), 90) if cm else clean_text(row_text, 90)
                allowed, kind = committee_allowed(ev_title + " " + row_text, cal_cfg)
                if not allowed:
                    continue

                seen_ts.add(ts)
                events.append({
                    "id": make_id(src["code"], kind, str(ts), ev_title[:30]),
                    "s": src["code"],
                    "k": kind,
                    "at": ts,
                    "d": dt.strftime("%d.%m %H:%M"),
                    "t": ev_title,
                    "u": row_link,
                    "ocr": False,
                })
    return events


def is_cloudflare_block(title: str, html: str) -> bool:
    tl = (title or "").strip().lower()
    if any(k in tl for k in (
        "cierpliwo", "just a moment", "chwileczk", "attention required",
        "access denied", "verify you are human", "potwierdź", "checking your browser",
        "sprawdzanie", "one more step"
    )):
        return True
    hl = (html or "").lower()
    if any(k in hl for k in (
        "cf-browser-verification",
        "cdn-cgi/challenge-platform",
        "challenges.cloudflare.com/turnstile",
        "just a moment...",
    )):
        return len(hl) < 150000
    return False


def fetch_esesja_via_browser(src: dict, now_label: str) -> tuple[list[dict], list[dict]]:
    """
    Otwiera portal eSesja w prawdziwej przeglądarce Chrome (SeleniumBase UC + Xvfb),
    przechodzi weryfikację Cloudflare (jeśli to możliwe z danego IP) i skanuje wszystkie zakładki:
    Sesje, Komisje, Interpelacje, Rejestr uchwał, Głosowania i Transmisje.
    """
    if SB is None:
        print(f"  [DIAG {src['code']}] Brak pakietu seleniumbase — pomijam tryb przeglądarki.")
        return [], []

    url = src["url"]
    collected_items: list[dict] = []
    collected_events: list[dict] = []
    seen_ids: set[str] = set()
    seen_ev_ids: set[str] = set()

    use_xvfb = (os.name != "nt") and not os.environ.get("DISPLAY")
    print(f"  [DIAG {src['code']}] Uruchamiam Chrome (SeleniumBase UC, xvfb={use_xvfb}) dla {url}...")

    try:
        with SB(uc=True, xvfb=use_xvfb, locale="pl") as sb:
            sb.uc_open_with_reconnect(url, reconnect_time=6)

            for attempt in range(4):
                title = sb.get_title() or ""
                html = sb.get_page_source() or ""
                if not is_cloudflare_block(title, html):
                    break
                print(
                    f"  [DIAG {src['code']}] Próba {attempt + 1}/4 przejścia Cloudflare "
                    f"(Title='{clean_text(title, 40)}', HTML={len(html)} B)..."
                )
                try:
                    if attempt % 2 == 0 and hasattr(sb, "uc_gui_click_captcha"):
                        sb.uc_gui_click_captcha()
                    elif hasattr(sb, "uc_gui_handle_captcha"):
                        sb.uc_gui_handle_captcha()
                    else:
                        sb.uc_gui_click_captcha()
                except Exception as cap_exc:
                    print(f"  [DIAG {src['code']}] Captcha click info: {cap_exc}")
                sb.sleep(6)

            title = sb.get_title() or ""
            html = sb.get_page_source() or ""
            print(f"  [DIAG {src['code']}] Browser Title='{clean_text(title, 60)}' | HTML={len(html)} B")

            if is_cloudflare_block(title, html):
                print(
                    f"  [WARN {src['code']}] Cloudflare nadal blokuje połączenie z IP tego serwera "
                    f"(Title='{clean_text(title, 40)}'). Jeśli to GitHub Actions (USA), potrzebny będzie Plan B z polskim IP."
                )
                return [], []



            home_soup = BeautifulSoup(html, "html.parser")
            home_url = sb.get_current_url() or url

            # 1. Wpisy i terminy ze strony głównej eSesji
            for it in parse_esesja_page(home_soup, home_url, src, now_label, "eSesja", limit=6):
                if it["id"] not in seen_ids:
                    seen_ids.add(it["id"])
                    collected_items.append(it)
            for ev in extract_table_events_from_soup(home_soup, home_url, src):
                if ev["id"] not in seen_ev_ids:
                    seen_ev_ids.add(ev["id"])
                    collected_events.append(ev)

            # 2. Automatyczne odkrycie zakładek: Sesje, Komisje, Interpelacje, Uchwały, Głosowania, Transmisje
            sections = discover_esesja_sections(home_soup, home_url)
            print(f"  [DIAG {src['code']}] Odkryte zakładki eSesji: {[lbl for lbl, _ in sections]}")
            if not sections:
                sample_links = [
                    (clean_text(a.get_text(" ", strip=True), 35), a["href"][:65])
                    for a in home_soup.find_all("a", href=True)[:12]
                ]
                print(f"  [DIAG {src['code']}] Przykładowe linki eSesji: {sample_links}")

            for cat_label, sec_url in sections:
                try:
                    sb.open(sec_url)
                    sb.sleep(2.0)
                    sec_html = sb.get_page_source() or ""
                    sec_title = sb.get_title() or ""
                    if is_cloudflare_block(sec_title, sec_html):
                        print(f"  [WARN {src['code']}] Cloudflare zablokował zakładkę {cat_label}")
                        continue
                    sec_soup = BeautifulSoup(sec_html, "html.parser")
                    sec_cur_url = sb.get_current_url() or sec_url

                    sec_items = parse_esesja_page(sec_soup, sec_cur_url, src, now_label, cat_label, limit=5)
                    print(f"  [DIAG {src['code']}] Zakładka '{cat_label}': {len(sec_items)} wpisów")
                    for it in sec_items:
                        if it["id"] not in seen_ids:
                            seen_ids.add(it["id"])
                            collected_items.append(it)

                    if cat_label in ("Sesje", "Komisje"):
                        sec_events = extract_table_events_from_soup(sec_soup, sec_cur_url, src)
                        for ev in sec_events:
                            if ev["id"] not in seen_ev_ids:
                                seen_ev_ids.add(ev["id"])
                                collected_events.append(ev)
                except Exception as exc:
                    print(f"  [WARN {src['code']}] Błąd zakładki '{cat_label}' ({sec_url}): {exc}")

    except Exception as exc:
        print(f"  [WARN {src['code']}] Błąd SeleniumBase UC: {exc}")

    return collected_items, collected_events


def parse_biuletyn_net(soup: BeautifulSoup, base_url: str, src: dict, now_label: str) -> list[dict]:
    """Parser pod rejestr zmian biuletyn.net (Nowa Ruda, Radków itd.) korzystający z #skip-tresc."""
    entries = []
    seen_hrefs = set()
    main_links, scope = find_main_links(soup)
    print(f"  [DIAG {src['code']}] biuletyn.net kontener={scope} ({len(main_links)} linków)")

    for strict_pass in (True, False):
        for a in main_links:
            href = a["href"].strip()
            text = clean_text(a.get_text(" ", strip=True))
            if len(text) < 8 or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            if is_nav_chrome(a, text):
                continue
            low_href = href.lower()
            if not any(k in low_href for k in ("bip=", "cid=", "id=", ".pdf", "plik", "dokument")):
                continue
            if "cid=19&" in low_href or low_href.endswith("cid=19") or "cid=10&" in low_href:
                continue

            if strict_pass:
                tr = a.find_parent("tr")
                row_text = tr.get_text(" ", strip=True) if tr else ""
                has_date = bool(DATE_ONLY_RE.search(row_text) or re.search(r"20\d{2}-\d{2}-\d{2}", row_text))
                is_article = ("bip=2" in low_href) or ("id=" in low_href)
                if not (has_date or is_article):
                    continue

            full_url = urljoin(base_url, href)
            if full_url == base_url or full_url in seen_hrefs:
                continue
            seen_hrefs.add(full_url)
            entries.append({
                "id": make_id(src["code"], text, full_url),
                "s": src["code"],
                "d": now_label,
                "t": text,
                "u": full_url,
            })
            if len(entries) >= 12:
                return entries
        if entries:
            return entries
    return entries


def parse_generic_html(soup: BeautifulSoup, base_url: str, src: dict, now_label: str) -> list[dict]:
    entries = []
    seen_hrefs = set()
    selector = src.get("selector")

    if selector:
        nodes = soup.select(selector)[:15]
        for node in nodes:
            a = node if node.name == "a" else node.find("a", href=True)
            if not a or not a.get("href"):
                continue
            title = clean_text(a.get_text(" ", strip=True))
            if len(title) < 6:
                continue
            full_url = urljoin(base_url, a["href"])
            if full_url in seen_hrefs:
                continue
            seen_hrefs.add(full_url)
            entries.append({
                "id": make_id(src["code"], title, full_url),
                "s": src["code"],
                "d": now_label,
                "t": title,
                "u": full_url,
            })
        return entries

    main_links, scope = find_main_links(soup)
    print(f"  [DIAG {src['code']}] generic kontener={scope} ({len(main_links)} linków)")
    for a in main_links:
        text = clean_text(a.get_text(" ", strip=True))
        href = a["href"].strip()
        if len(text) < 10 or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        if is_nav_chrome(a, text):
            continue
        full_url = urljoin(base_url, href)
        if full_url == base_url or full_url in seen_hrefs:
            continue
        seen_hrefs.add(full_url)
        entries.append({
            "id": make_id(src["code"], text, full_url),
            "s": src["code"],
            "d": now_label,
            "t": text,
            "u": full_url,
        })
        if len(entries) >= 12:
            break
    return entries


def fetch_source_entries(src: dict) -> tuple[list[dict], list[dict]]:
    """Zwraca (lista_wpisów, lista_zdarzeń_wykrytych_bezpośrednio)."""
    now_label = datetime.now(TZ).strftime("%d.%m %H:%M")
    urls_to_check = [src["url"]] + src.get("extra_urls", [])
    collected = []
    direct_events = []
    seen_ids = set()
    mode = (src.get("mode") or "auto").lower()
    is_esesja_src = mode == "esesja" or "esesja.pl" in urlparse(src["url"]).netloc.lower()

    for url in urls_to_check:
        resp = fetch_url(url)
        if not resp:
            if is_esesja_src and url == src["url"]:
                # Fallback przez prawdziwą przeglądarkę (omija Cloudflare JS challenge i skanuje 6 zakładek)
                b_items, b_events = fetch_esesja_via_browser(src, now_label)
                for it in b_items:
                    if it["id"] not in seen_ids and matches_filters(it["t"], src.get("keywords", []), src.get("ignore", [])):
                        seen_ids.add(it["id"])
                        collected.append(it)
                direct_events.extend(b_events)
            else:
                print(f"  [DIAG {src['code']}] Brak odpowiedzi dla: {url}")
            continue

        ctype = (resp.headers.get("Content-Type") or "").lower()
        items = []

        if mode == "rss" or "xml" in ctype or "rss" in ctype or "atom" in ctype:
            items = parse_rss_xml(resp.content, src, now_label)
            print(f"  [DIAG {src['code']}] RSS {resp.status_code} ({len(resp.content)} B) -> {len(items)} wpisów")
        else:
            soup = BeautifulSoup(resp.text, "html.parser")
            page_title = clean_text(soup.title.get_text(" ", strip=True), 60) if soup.title else "(brak)"
            all_links = soup.find_all("a", href=True)
            print(
                f"  [DIAG {src['code']}] HTTP {resp.status_code} | URL końcowy: {resp.url} | "
                f"HTML: {len(resp.text)} B | Title: '{page_title}' | Linki <a>: {len(all_links)}"
            )

            if mode == "auto":
                rss_link = soup.find("link", attrs={"type": re.compile(r"(rss|atom)\+xml", re.I)})
                if rss_link and rss_link.get("href"):
                    rss_resp = fetch_url(urljoin(url, rss_link["href"]), referer=url)
                    if rss_resp:
                        items = parse_rss_xml(rss_resp.content, src, now_label)

            if not items:
                host = urlparse(resp.url).netloc.lower()
                if mode == "esesja" or "esesja.pl" in host:
                    items = parse_esesja_page(soup, resp.url, src, now_label, "eSesja", limit=8)
                    direct_events.extend(extract_table_events_from_soup(soup, resp.url, src))
                    # Jeśli HTTP przeszło bez Cloudflare (np. lokalnie z polskiego IP), przeskanuj też 6 zakładek!
                    for cat_label, sec_url in discover_esesja_sections(soup, resp.url):
                        sec_resp = fetch_url(sec_url, referer=resp.url)
                        if not sec_resp:
                            continue
                        sec_soup = BeautifulSoup(sec_resp.text, "html.parser")
                        sec_items = parse_esesja_page(sec_soup, sec_resp.url, src, now_label, cat_label, limit=5)
                        print(f"  [DIAG {src['code']}] Zakładka '{cat_label}': {len(sec_items)} wpisów")
                        items.extend(sec_items)
                        if cat_label in ("Sesje", "Komisje"):
                            direct_events.extend(extract_table_events_from_soup(sec_soup, sec_resp.url, src))
                elif mode == "biuletyn_net" or "biuletyn.net" in host:
                    items = parse_biuletyn_net(soup, resp.url, src, now_label)
                if not items:
                    items = parse_generic_html(soup, resp.url, src, now_label)

            print(f"  [DIAG {src['code']}] Sparsowano: {len(items)} wpisów z {url}")

        for it in items:
            if it["id"] in seen_ids:
                continue
            if not matches_filters(it["t"], src.get("keywords", []), src.get("ignore", [])):
                continue
            seen_ids.add(it["id"])
            collected.append(it)

    return collected, direct_events


# ==============================================================================
# EKSTRAKCJA TERMINÓW Z TREŚCI I ZAŁĄCZNIKÓW (PDF + OCR + DOCX + DOC)
# ==============================================================================
def extract_text_from_pdf_bytes(data: bytes, max_pages: int = 2) -> tuple[str, bool]:
    if not fitz:
        return "", False
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        return "", False

    pages = min(len(doc), max_pages)
    text = "\n".join(doc[i].get_text("text") for i in range(pages)).strip()
    if len(text) >= 40:
        return text, False

    if pytesseract and Image:
        ocr_chunks = []
        for i in range(pages):
            pix = doc[i].get_pixmap(dpi=240)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            try:
                ocr_chunks.append(pytesseract.image_to_string(img, lang="pol"))
            except Exception:
                ocr_chunks.append(pytesseract.image_to_string(img))
        return "\n".join(ocr_chunks), True

    return text, False


def extract_text_from_docx_bytes(data: bytes) -> str:
    if not python_docx:
        return ""
    try:
        d = python_docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for table in d.tables:
            for row in table.rows:
                parts.append(" ".join(c.text.strip() for c in row.cells if c.text.strip()))
        return "\n".join(parts)
    except Exception:
        return ""


def extract_text_from_doc_bytes(data: bytes) -> str:
    try:
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=True) as tmp:
            tmp.write(data)
            tmp.flush()
            out = subprocess.check_output(["antiword", tmp.name], timeout=15, stderr=subprocess.DEVNULL)
            return out.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def parse_datetimes_from_text(text: str, default_title: str, src: dict, link: str, used_ocr: bool) -> list[dict]:
    now = datetime.now(TZ)
    norm = re.sub(r"(?<=\d)[oO](?=\d|\b)", "0", text)
    norm = re.sub(r"\b[lI](?=\d[:\.])", "1", norm)

    cal_cfg = src.get("calendar") or {"sessions": True, "committees": ["*"]}
    found = []
    seen_ts = set()

    for m in DATE_TIME_RE.finditer(norm):
        day = int(m.group("day"))
        raw_month = m.group("month").lower()
        month = int(raw_month) if raw_month.isdigit() else MONTHS_PL.get(raw_month, 0)
        year = int(m.group("year"))
        hour = int(m.group("hour"))
        minute = int(m.group("minute"))
        if not (1 <= month <= 12 and 1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
            continue
        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=TZ)
        except ValueError:
            continue

        if dt <= now or dt > now + timedelta(days=90):
            continue

        start_ctx = max(0, m.start() - 140)
        end_ctx = min(len(norm), m.end() + 100)
        ctx = norm[start_ctx:end_ctx]
        cm = COMMITTEE_NAME_RE.search(ctx)
        event_title = clean_text(cm.group(1).rstrip(" ,.-:;"), 90) if cm else clean_text(default_title, 90)

        allowed, kind = committee_allowed(event_title + " " + default_title, cal_cfg)
        if not allowed:
            continue

        ts = int(dt.timestamp())
        if ts in seen_ts:
            continue
        seen_ts.add(ts)

        ev_id = make_id(src["code"], kind, str(ts), event_title[:30])
        found.append({
            "id": ev_id,
            "s": src["code"],
            "k": kind,
            "at": ts,
            "d": dt.strftime("%d.%m %H:%M"),
            "t": event_title,
            "u": link,
            "ocr": used_ocr,
        })
    return found


def inspect_entry_for_events(entry: dict, src: dict) -> list[dict]:
    events = []
    events.extend(parse_datetimes_from_text(entry["t"], entry["t"], src, entry["u"], False))

    if not src.get("extract_pdf_dates", True):
        return events

    # Strony eSesji również przechodzą przez Worker /proxy w fetch_url

    resp = fetch_url(entry["u"], timeout=15, referer=src["url"])
    if not resp:
        return events

    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/pdf" in ctype or entry["u"].lower().endswith(".pdf"):
        if len(resp.content) <= MAX_ATTACHMENT_BYTES:
            txt, ocr = extract_text_from_pdf_bytes(resp.content)
            events.extend(parse_datetimes_from_text(txt, entry["t"], src, entry["u"], ocr))
        return events

    soup = BeautifulSoup(resp.text, "html.parser")
    page_text = soup.get_text(" ", strip=True)
    events.extend(parse_datetimes_from_text(page_text[:6000], entry["t"], src, entry["u"], False))

    attachments_checked = 0
    for a in soup.find_all("a", href=True):
        if attachments_checked >= 3:
            break
        href = a["href"].strip()
        full = urljoin(entry["u"], href)
        low = (full + " " + a.get_text(" ", strip=True)).lower()
        is_doc_link = any(ext in low for ext in (".pdf", ".docx", ".doc", "download", "pobierz", "zalacznik", "attachment"))
        if not is_doc_link:
            continue

        time.sleep(0.35)
        att_resp = fetch_url(full, timeout=20, referer=entry["u"])
        if not att_resp or len(att_resp.content) > MAX_ATTACHMENT_BYTES:
            continue

        attachments_checked += 1
        att_ct = (att_resp.headers.get("Content-Type") or "").lower()

        if "pdf" in att_ct or full.lower().endswith(".pdf"):
            txt, ocr = extract_text_from_pdf_bytes(att_resp.content)
            events.extend(parse_datetimes_from_text(txt, entry["t"], src, full, ocr))
        elif "wordprocessingml" in att_ct or full.lower().endswith(".docx"):
            txt = extract_text_from_docx_bytes(att_resp.content)
            events.extend(parse_datetimes_from_text(txt, entry["t"], src, full, False))
        elif "msword" in att_ct or full.lower().endswith(".doc"):
            txt = extract_text_from_doc_bytes(att_resp.content)
            events.extend(parse_datetimes_from_text(txt, entry["t"], src, full, False))

    return events


# ==============================================================================
# GENEROWANIE KALENDARZA .ICS
# ==============================================================================
def write_ics(events: list[dict]):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Radar Samorzadowy NR//PL",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Radar Samorządowy (Sesje i Komisje)",
        "X-WR-TIMEZONE:Europe/Warsaw",
    ]
    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for ev in events:
        dt_start = datetime.fromtimestamp(ev["at"], tz=timezone.utc)
        dt_end = dt_start + timedelta(hours=2)
        prefix = "SESJA" if ev["k"] == "S" else "KOMISJA"
        summary = f"[{ev['s']}] {prefix}: {ev['t']}"
        if ev.get("ocr"):
            summary += " (~OCR)"
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{ev['id']}@radar-nr.local",
            f"DTSTAMP:{now_utc}",
            f"DTSTART:{dt_start.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTEND:{dt_end.strftime('%Y%m%dT%H%M%SZ')}",
            f"SUMMARY:{summary.replace(',', ' ')}",
            f"DESCRIPTION:Źródło: {ev['s']}\\nLink: {ev.get('u', '')}",
            f"URL:{ev.get('u', '')}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    os.makedirs(os.path.dirname(ICS_FILE), exist_ok=True)
    with open(ICS_FILE, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")


# ==============================================================================
# POWIADOMIENIA WEB PUSH (DLA APLIKACJI TELEFONOWEJ PWA) + OPCJONALNIE NTFY
# ==============================================================================
def dispatch_phone_notifications(new_items: list[dict], upcoming_events: list[dict], state: dict):
    now = int(time.time())
    sent_ev_push = state.setdefault("sent_ev_push", {})

    due_reminders = []
    for ev in upcoming_events:
        diff = ev["at"] - now
        if diff <= 0:
            continue
        for lead, label in ((86400, "JUTRO"), (3600, "ZA 1H")):
            key = f"{ev['id']}_{lead}"
            if diff <= lead and key not in sent_ev_push:
                sent_ev_push[key] = ev["at"]
                due_reminders.append((label, ev))

    state["sent_ev_push"] = {k: exp for k, exp in sent_ev_push.items() if exp > now}

    if not new_items and not due_reminders:
        return

    ntfy_topic = os.environ.get("NTFY_TOPIC", "").strip()
    if ntfy_topic:
        for label, ev in due_reminders:
            try:
                requests.post(
                    f"https://ntfy.sh/{ntfy_topic}",
                    data=f"{ev['t']} ({ev['d']})".encode("utf-8"),
                    headers={
                        "Title": f"{label}: {ev['s']}",
                        "Click": ev.get("u", ""),
                        "Tags": "calendar",
                    },
                    timeout=10,
                )
            except Exception as exc:
                print(f"[WARN] ntfy event error: {exc}")
        for it in new_items[:5]:
            try:
                requests.post(
                    f"https://ntfy.sh/{ntfy_topic}",
                    data=it["t"].encode("utf-8"),
                    headers={
                        "Title": f"Nowy wpis: {it['s']}",
                        "Click": it.get("u", ""),
                        "Tags": "bell",
                    },
                    timeout=10,
                )
            except Exception as exc:
                print(f"[WARN] ntfy item error: {exc}")

    worker_url = os.environ.get("PUSH_WORKER_URL", "").strip().rstrip("/")
    worker_secret = os.environ.get("PUSH_API_SECRET", "").strip()
    vapid_private = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    vapid_email = os.environ.get("VAPID_EMAIL", "mailto:admin@example.com").strip()

    if not (worker_url and worker_secret and vapid_private and webpush):
        return

    try:
        sub_resp = requests.get(
            f"{worker_url}/subscriptions",
            headers={"Authorization": f"Bearer {worker_secret}"},
            timeout=15,
        )
        sub_resp.raise_for_status()
        subscribers = sub_resp.json().get("subscribers", [])
    except Exception as exc:
        print(f"[WARN] Nie udało się pobrać listy subskrybentów Push: {exc}")
        return

    for sub_rec in subscribers:
        sub_id = sub_rec.get("id")
        subscription = sub_rec.get("subscription")
        prefs = sub_rec.get("prefs") or {}

        if prefs.get("mode", "phone") not in ("phone", "both"):
            continue

        allowed_sources = set(prefs.get("sources") or [])
        payloads = []

        for label, ev in due_reminders:
            if allowed_sources and ev["s"] not in allowed_sources:
                continue
            if ev["k"] == "S" and not prefs.get("alertSessions", True):
                continue
            if ev["k"] == "K" and not prefs.get("alertCommittees", True):
                continue
            ocr_note = " (~OCR)" if ev.get("ocr") else ""
            payloads.append({
                "title": f"{label} • {ev['s']} ({ev['d']}){ocr_note}",
                "body": ev["t"],
                "url": ev.get("u", "./"),
                "tag": f"ev-{ev['id']}",
            })

        if prefs.get("alertEntries", True):
            matching_items = [
                it for it in new_items if not allowed_sources or it["s"] in allowed_sources
            ]
            if len(matching_items) == 1:
                it = matching_items[0]
                payloads.append({
                    "title": f"Nowy wpis • {it['s']}",
                    "body": it["t"],
                    "url": it.get("u", "./"),
                    "tag": f"item-{it['id']}",
                })
            elif len(matching_items) > 1:
                first = matching_items[0]
                payloads.append({
                    "title": f"{len(matching_items)} nowe wpisy ({first['s']} i inne)",
                    "body": first["t"],
                    "url": first.get("u", "./"),
                    "tag": "items-batch",
                })

        for payload in payloads:
            try:
                webpush(
                    subscription_info=subscription,
                    data=json.dumps(payload, ensure_ascii=False),
                    vapid_private_key=vapid_private,
                    vapid_claims={"sub": vapid_email},
                    ttl=3600,
                )
            except WebPushException as ex:
                status = getattr(getattr(ex, "response", None), "status_code", None)
                if status in (404, 410) and sub_id:
                    try:
                        requests.delete(
                            f"{worker_url}/subscriptions/{sub_id}",
                            headers={"Authorization": f"Bearer {worker_secret}"},
                            timeout=10,
                        )
                    except Exception:
                        pass
                else:
                    print(f"[WARN] Błąd WebPush dla {sub_id}: {ex}")


def main():
    with open(SOURCES_FILE, "r", encoding="utf-8") as f:
        sources = json.load(f)

    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
    else:
        state = {"seen_items": [], "inspected_urls": [], "items": [], "events": [], "ts": 0}

    seen_items = set(state.get("seen_items", []))
    inspected_urls = set(state.get("inspected_urls", []))
    existing_events = {e["id"]: e for e in state.get("events", [])}

    new_items = []
    new_events_count = 0
    now_ts = int(time.time())

    for src in sources:
        if not src.get("enabled", True):
            continue
        print(f"Sprawdzam [{src['code']}] {src['url']}...")
        fetched, direct_events = fetch_source_entries(src)

        for ev in direct_events:
            if ev["id"] not in existing_events:
                existing_events[ev["id"]] = ev
                new_events_count += 1

        for entry in fetched:
            if entry["id"] not in seen_items:
                seen_items.add(entry["id"])
                new_items.append(entry)

            if is_meeting_related(entry["t"]) and entry["u"] not in inspected_urls:
                inspected_urls.add(entry["u"])
                extracted = inspect_entry_for_events(entry, src)
                for ev in extracted:
                    if ev["id"] not in existing_events:
                        existing_events[ev["id"]] = ev
                        new_events_count += 1

    upcoming_events = sorted(
        [e for e in existing_events.values() if e["at"] > now_ts],
        key=lambda x: x["at"],
    )

    merged_items = (new_items + state.get("items", []))[:MAX_PHONE_ITEMS]
    feed_ts = now_ts if (new_items or new_events_count > 0 or not state.get("ts")) else state["ts"]

    state["seen_items"] = list(seen_items)[-1500:]
    state["inspected_urls"] = list(inspected_urls)[-800:]
    state["items"] = merged_items
    state["events"] = upcoming_events[:MAX_PHONE_EVENTS]
    state["ts"] = feed_ts

    dispatch_phone_notifications(new_items, upcoming_events, state)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    os.makedirs("docs", exist_ok=True)

    garmin_payload = {
        "ts": feed_ts,
        "items": [
            {"s": i["s"], "d": i["d"], "t": clean_text(i["t"], 72)}
            for i in merged_items[:MAX_GARMIN_ITEMS]
        ],
        "events": [
            {
                "id": e["id"],
                "s": e["s"],
                "k": e["k"],
                "at": e["at"],
                "d": e["d"],
                "t": clean_text(e["t"], 64),
                "ocr": 1 if e.get("ocr") else 0,
            }
            for e in upcoming_events[:MAX_GARMIN_EVENTS]
        ],
    }
    with open(GARMIN_FEED_FILE, "w", encoding="utf-8") as f:
        json.dump(garmin_payload, f, ensure_ascii=False, separators=(",", ":"))

    phone_payload = {
        "ts": feed_ts,
        "updated_label": datetime.now(TZ).strftime("%d.%m.%Y %H:%M"),
        "sources": [
            {"code": s["code"], "name": s.get("name", s["code"]), "url": s["url"], "mode": s.get("mode", "auto")}
            for s in sources if s.get("enabled", True)
        ],
        "items": merged_items[:MAX_PHONE_ITEMS],
        "events": upcoming_events[:MAX_PHONE_EVENTS],
    }
    with open(PHONE_FEED_FILE, "w", encoding="utf-8") as f:
        json.dump(phone_payload, f, ensure_ascii=False, indent=2)

    write_ics(upcoming_events[:MAX_PHONE_EVENTS])

    print(f"Gotowe: +{len(new_items)} wpisów, +{new_events_count} terminów, łącznie {len(upcoming_events)} nadchodzących posiedzeń.")


if __name__ == "__main__":
    main()
