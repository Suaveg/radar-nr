// =============================================================================
// KONFIGURACJA APLIKACJI
// =============================================================================
const APP_VERSION = "0.19 beta";
const FEEDBACK_URL = "";   // opcjonalnie link do formularza Google lub strony FB (ma pierwszeństwo)
const FEEDBACK_EMAIL = ""; // opcjonalnie e-mail do zgłoszeń (użyty, gdy FEEDBACK_URL jest puste)

const PUSH_WORKER_URL = "https://radar-nr-test.suaveg12.workers.dev";
const VAPID_PUBLIC_KEY = ""; // klucz publiczny z python generate_vapid.py

const STORAGE_KEY = "radar_nr_prefs_v2";
const THEME_KEY = "radar_nr_theme_v1";
const SEEN_IDS_KEY = "radar_nr_seen_ids_v1";
const INSTALL_DISMISS_KEY = "radar_nr_install_dismissed_v1";

const MONTHS_SHORT = ["STY", "LUT", "MAR", "KWI", "MAJ", "CZE", "LIP", "SIE", "WRZ", "PAŹ", "LIS", "GRU"];

const JST_GROUPS = [
  { id: "ALL", label: "Wszystkie", codes: null, badgeClass: "c-amber" },
  { id: "MNR", label: "Miasto Nowa Ruda", codes: ["ES-MNR", "BIP-MNR"], badgeClass: "c-crimson" },
  { id: "GNR", label: "Gm. Nowa Ruda", codes: ["ES-GNR", "BIP-GNR"], badgeClass: "c-emerald" },
  { id: "RAD", label: "Radków", codes: ["BIP-RAD"], badgeClass: "c-violet" },
  { id: "PKL", label: "Pow. Kłodzki", codes: ["BIP-PKL"], badgeClass: "c-sky" },
];

let feedData = { ts: 0, updated_label: "", sources: [], items: [], events: [] };
let activeJstFilter = "ALL";
let currentTab = "entries";
let lastMainTab = "entries";
let deferredInstallPrompt = null;
let toastTimer = null;

const defaultPrefs = {
  mode: "phone", // "phone" | "watch_only" | "both" | "off"
  sources: [],   // puste = wszystkie jednostki
  alertEntries: true,
  alertSessions: true,
  alertCommittees: true,
  subId: null
};

function loadPrefs() {
  try {
    return Object.assign({}, defaultPrefs, JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}"));
  } catch {
    return Object.assign({}, defaultPrefs);
  }
}

function savePrefs(p) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(p));
}

function loadSeenIds() {
  try {
    return new Set(JSON.parse(localStorage.getItem(SEEN_IDS_KEY) || "[]"));
  } catch {
    return new Set();
  }
}

function saveSeenIds(setObj) {
  localStorage.setItem(SEEN_IDS_KEY, JSON.stringify(Array.from(setObj).slice(-300)));
}

let prefs = loadPrefs();
let prevSeenIds = loadSeenIds();

// =============================================================================
// WYKRYWANIE ŚRODOWISKA I BANER INSTALACYJNY
// =============================================================================
function isInstallDismissed() {
  try {
    return sessionStorage.getItem(INSTALL_DISMISS_KEY) === "1";
  } catch {
    return false;
  }
}

function getInstallContext() {
  const ua = navigator.userAgent || "";
  const isInApp = /FBAN|FBAV|FB_IAB|Messenger|Instagram|WhatsApp|Line\/|MicroMessenger|wv\)/i.test(ua);
  const isIOS = /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  return { isInApp, isIOS };
}

function updateInstallBanner() {
  const banner = document.getElementById("installBanner");
  const titleEl = document.getElementById("installTitle");
  const subEl = document.getElementById("installSub");
  const btnEl = document.getElementById("btnInstall");
  const helpEl = document.getElementById("installHelp");
  if (!banner) return;

  const surface = document.documentElement.getAttribute("data-surface") || "desktop-browser";
  const infoInstallBtn = document.getElementById("btnInfoInstall");

  if (infoInstallBtn) {
    infoInstallBtn.classList.toggle("hidden", surface === "mobile-app");
  }

  if (surface === "mobile-app" || isInstallDismissed()) {
    banner.classList.add("hidden");
    return;
  }

  if (!titleEl || !subEl || !btnEl || !helpEl) {
    banner.classList.toggle("hidden", !deferredInstallPrompt);
    return;
  }

  const { isInApp, isIOS } = getInstallContext();

  if (surface === "desktop-browser") {
    if (!deferredInstallPrompt) {
      banner.classList.add("hidden");
      return;
    }
    titleEl.textContent = "Zainstaluj Radar na komputerze";
    subEl.textContent = "Osobne okno i szybki dostęp z pulpitu.";
    btnEl.textContent = "Instaluj";
    helpEl.classList.add("hidden");
    banner.classList.remove("hidden");
    return;
  }

  if (isInApp) {
    titleEl.textContent = "Otwórz w przeglądarce, aby zainstalować";
    subEl.textContent = "Okno komunikatora zwykle blokuje instalację aplikacji.";
    btnEl.textContent = "Instrukcja";
    helpEl.textContent = "Kliknij menu ⋮ (lub ikonę kompasu / Udostępnij) i wybierz „Otwórz w Chrome” albo „Otwórz w Safari”.";
    helpEl.classList.remove("hidden");
  } else if (deferredInstallPrompt) {
    titleEl.textContent = "Zainstaluj Radar na telefonie";
    subEl.textContent = "Ikona na ekranie głównym — działa jak zwykła aplikacja.";
    btnEl.textContent = "Instaluj";
    helpEl.classList.add("hidden");
  } else if (isIOS) {
    titleEl.textContent = "Dodaj Radar na ekran główny";
    subEl.textContent = "W Safari zrobisz to w dwóch kliknięciach.";
    btnEl.textContent = "Instrukcja";
    helpEl.textContent = "Kliknij ikonę Udostępnij (kwadrat ze strzałką w górę) → „Do ekranu początkowego” → „Dodaj”.";
  } else {
    titleEl.textContent = "Zainstaluj Radar na telefonie";
    subEl.textContent = "Ikona na ekranie głównym — wygodny dostęp bez wpisywania adresu.";
    btnEl.textContent = "Instrukcja";
    helpEl.textContent = "Otwórz menu ⋮ w przeglądarce → „Zainstaluj aplikację” lub „Dodaj do ekranu głównego”.";
  }

  banner.classList.remove("hidden");
}

function detectSurface() {
  const isStandalone =
    (window.matchMedia &&
      (window.matchMedia("(display-mode: standalone)").matches ||
        window.matchMedia("(display-mode: fullscreen)").matches ||
        window.matchMedia("(display-mode: minimal-ui)").matches)) ||
    window.navigator.standalone === true ||
    document.referrer.startsWith("android-app://");

  const isMobileViewport =
    (window.matchMedia &&
      (window.matchMedia("(pointer: coarse)").matches ||
        window.matchMedia("(max-width: 768px)").matches)) ||
    Boolean(navigator.userAgentData && navigator.userAgentData.mobile);

  let surface = "desktop-browser";
  if (isStandalone) {
    surface = "mobile-app";
  } else if (isMobileViewport) {
    surface = "mobile-browser";
  }

  document.documentElement.setAttribute("data-surface", surface);
  updateInstallBanner();
  return surface;
}

// =============================================================================
// MOTYW JASNY / CIEMNY
// =============================================================================
function applyTheme(theme) {
  const isLight = theme === "light";
  document.documentElement.setAttribute("data-theme", isLight ? "light" : "dark");
  const sun = document.getElementById("iconSun");
  const moon = document.getElementById("iconMoon");
  if (sun) sun.style.display = isLight ? "none" : "block";
  if (moon) moon.style.display = isLight ? "block" : "none";
  const meta = document.getElementById("metaThemeColor");
  if (meta) meta.setAttribute("content", isLight ? "#0e243d" : "#07111c");
  localStorage.setItem(THEME_KEY, isLight ? "light" : "dark");
}

function initTheme() {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved) {
    applyTheme(saved);
  } else {
    const prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
    applyTheme(prefersLight ? "light" : "dark");
  }
}

document.getElementById("btnTheme")?.addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(current === "dark" ? "light" : "dark");
});

// =============================================================================
// POMOCNIKI UI
// =============================================================================
function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getJstForCode(code) {
  const c = (code || "").toUpperCase();
  const found = JST_GROUPS.find((g) => g.codes && g.codes.includes(c));
  if (found) return found;
  if (c.includes("MNR")) return JST_GROUPS[1];
  if (c.includes("GNR")) return JST_GROUPS[2];
  if (c.includes("RAD")) return JST_GROUPS[3];
  if (c.includes("PKL")) return JST_GROUPS[4];
  return { id: c || "OTHER", label: c || "Jednostka", codes: [c], badgeClass: "c-amber" };
}

function getSourceColorClass(code) {
  return getJstForCode(code).badgeClass;
}

function getChannelTag(code) {
  const c = (code || "").toUpperCase();
  if (c.startsWith("ES-")) return "eSesja";
  if (c.startsWith("BIP-")) return "BIP";
  return c;
}

function getSourceFullName(code) {
  const jst = getJstForCode(code);
  const ch = getChannelTag(code);
  return ch ? `${jst.label} • ${ch}` : jst.label;
}

function itemMatchesJst(code, jstId) {
  if (!jstId || jstId === "ALL") return true;
  const group = JST_GROUPS.find((g) => g.id === jstId);
  if (!group || !group.codes) return true;
  return group.codes.includes((code || "").toUpperCase());
}

function formatCountdown(unixTs) {
  const diff = unixTs - Math.floor(Date.now() / 1000);
  if (diff <= 0) return "Trwa teraz";
  const days = Math.floor(diff / 86400);
  const hours = Math.floor((diff % 86400) / 3600);
  const mins = Math.floor((diff % 3600) / 60);
  if (days > 0) return `Za ${days}d ${hours}h`;
  if (hours > 0) return `Za ${hours}h ${mins}m`;
  return `Za ${Math.max(1, mins)} min`;
}

function parseEventDateParts(ev) {
  const dt = new Date(ev.at * 1000);
  const day = String(dt.getDate()).padStart(2, "0");
  const month = MONTHS_SHORT[dt.getMonth()] || "---";
  const time = `${String(dt.getHours()).padStart(2, "0")}:${String(dt.getMinutes()).padStart(2, "0")}`;
  return { day, month, time };
}

function parseEventDateFromText(text) {
  const m = String(text || "").match(/\b(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)/);
  if (!m) return null;
  const day = Number(m[1]);
  const monthIdx = Number(m[2]) - 1;
  const year = Number(m[3]);
  const dt = new Date(year, monthIdx, day, 8, 0, 0);
  if (dt.getFullYear() !== year || dt.getMonth() !== monthIdx || dt.getDate() !== day) {
    return null;
  }
  const ts = Math.floor(dt.getTime() / 1000);
  if (!Number.isFinite(ts)) return null;
  const dateLabel = `${String(day).padStart(2, "0")}.${String(monthIdx + 1).padStart(2, "0")}.${year}`;
  return { ts, dateLabel };
}

function getUpcomingEvents() {
  const now = Math.floor(Date.now() / 1000) - 3600;
  const rawEvents = (feedData.events || []).filter((e) => e.at > now && isSourceSelected(e.s));
  const seenKeys = new Set(rawEvents.map((e) => `${(e.s || "").toUpperCase()}|${e.at}|${e.t}`));
  const rawUrls = new Set(rawEvents.map((e) => e.u).filter(Boolean));

  const fallbackEvents = (feedData.items || [])
    .filter((it) => isSourceSelected(it.s) && /sesj|komisj/i.test(it.t || ""))
    .map((it) => {
      const parsed = parseEventDateFromText(it.t);
      if (!parsed || parsed.ts <= now) return null;
      if (it.u && rawUrls.has(it.u)) return null;
      const isSession = /\bsesj/i.test(it.t || "");
      return {
        id: `item-${it.id}`,
        s: it.s,
        k: isSession ? "S" : "K",
        t: it.t,
        d: `${parsed.dateLabel} (termin z wpisu)`,
        u: it.u || "",
        at: parsed.ts,
        fromFeedItem: true
      };
    })
    .filter((ev) => {
      if (!ev) return false;
      const key = `${(ev.s || "").toUpperCase()}|${ev.at}|${ev.t}`;
      if (seenKeys.has(key)) return false;
      seenKeys.add(key);
      return true;
    });

  return [...rawEvents, ...fallbackEvents].sort((a, b) => a.at - b.at);
}

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = atob(base64);
  const out = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) out[i] = rawData.charCodeAt(i);
  return out;
}

function isSourceSelected(code) {
  return prefs.sources.length === 0 || prefs.sources.includes(code);
}

function switchTab(tabName) {
  if (tabName !== "info") {
    lastMainTab = tabName;
  }
  currentTab = tabName;

  document.querySelectorAll("nav.bottom-nav button").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });

  const infoBtn = document.getElementById("btnInfo");
  if (infoBtn) {
    const isInfo = tabName === "info";
    infoBtn.classList.toggle("active", isInfo);
    infoBtn.setAttribute("aria-pressed", String(isInfo));
  }

  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });

  window.scrollTo({ top: 0, behavior: "smooth" });
}

function getDiagnosticsText() {
  const surface = document.documentElement.getAttribute("data-surface") || "unknown";
  return [
    `Wersja: ${APP_VERSION}`,
    `Tryb: ${surface}`,
    `Ekran: ${window.innerWidth}x${window.innerHeight}`,
    `Aktualizacja danych: ${feedData.updated_label || "brak"}`,
    `Przeglądarka: ${navigator.userAgent}`
  ].join("\n");
}

async function shareItem(title, url) {
  if (navigator.share) {
    try {
      await navigator.share({ title, text: title, url });
      return;
    } catch {
      return;
    }
  }
  try {
    await navigator.clipboard.writeText(`${title} — ${url}`);
    showToast("Skopiowano link do schowka");
  } catch {
    showToast("Nie udało się skopiować linku");
  }
}

function downloadSingleIcs(ev) {
  const toIcsUtc = (ts) => {
    const d = new Date(ts * 1000);
    return d.toISOString().replace(/[-:]/g, "").split(".")[0] + "Z";
  };
  const prefix = ev.k === "S" ? "SESJA" : "KOMISJA";
  const jstLabel = getJstForCode(ev.s).label;
  const timeNote = ev.fromFeedItem ? "\nUwaga: godzina orientacyjna — sprawdź w źródle." : "";
  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Radar Samorzadowy NR//PL",
    "BEGIN:VEVENT",
    `UID:${ev.id}@radar-nr.local`,
    `DTSTAMP:${toIcsUtc(Math.floor(Date.now() / 1000))}`,
    `DTSTART:${toIcsUtc(ev.at)}`,
    `DTEND:${toIcsUtc(ev.at + 7200)}`,
    `SUMMARY:[${jstLabel}] ${prefix}: ${ev.t.replace(/,/g, " ")}`,
    `DESCRIPTION:Jednostka: ${getSourceFullName(ev.s)}${timeNote}\nLink: ${ev.u || ""}`,
    "END:VEVENT",
    "END:VCALENDAR"
  ].join("\r\n");

  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${(ev.s || "radar").toLowerCase()}-${ev.id}.ics`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  showToast("Pobrano zaproszenie do kalendarza (.ics)");
}

// =============================================================================
// POBIERANIE DANYCH
// =============================================================================
async function fetchFeed(manual = false) {
  const lbl = document.getElementById("lastUpdated");
  const dot = document.getElementById("liveDot");
  const btn = document.getElementById("btnRefresh");
  btn?.classList.add("spinning");
  if (lbl) lbl.textContent = "Sprawdzanie aktualizacji...";

  try {
    const res = await fetch(`./feed-full.json?t=${Date.now()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    feedData = await res.json();
    dot?.classList.remove("offline");
    if (lbl) lbl.textContent = `Aktualizacja: ${feedData.updated_label || "teraz"}`;
    renderAll();

    const nextSeen = new Set(prevSeenIds);
    (feedData.items || []).forEach((it) => nextSeen.add(it.id));
    saveSeenIds(nextSeen);

    if (manual) showToast("Dane zostały zaktualizowane");
  } catch (err) {
    dot?.classList.add("offline");
    if (lbl) lbl.textContent = "Tryb offline (dane z pamięci)";
    console.error(err);
    if (manual) showToast("Brak połączenia z siecią");
  } finally {
    setTimeout(() => btn?.classList.remove("spinning"), 350);
  }
}

// =============================================================================
// RENDEROWANIE INTERFEJSU
// =============================================================================
function renderHeroMeeting() {
  const hero = document.getElementById("heroNextMeeting");
  const badge = document.getElementById("eventsNavBadge");
  if (!hero || !badge) return;
  const upcoming = getUpcomingEvents();

  badge.textContent = String(upcoming.length);
  badge.classList.toggle("visible", upcoming.length > 0);

  if (!upcoming.length) {
    hero.classList.add("hidden");
    return;
  }

  const nextEv = upcoming[0];
  const isSes = nextEv.k === "S";
  const jstLabel = getJstForCode(nextEv.s).label;
  document.getElementById("heroKicker").textContent = `${isSes ? "NAJBLIŻSZA SESJA" : "NAJBLIŻSZA KOMISJA"} • ${jstLabel}`;
  document.getElementById("heroTitle").textContent = nextEv.t;
  document.getElementById("heroSub").textContent = `${nextEv.d} • ${getSourceFullName(nextEv.s)}`;
  document.getElementById("heroCountdown").textContent = formatCountdown(nextEv.at);
  hero.classList.remove("hidden");
}

function renderJstChips() {
  const wrap = document.getElementById("jstChips");
  if (!wrap) return;
  const visibleItems = (feedData.items || []).filter((it) => isSourceSelected(it.s));

  wrap.innerHTML = JST_GROUPS.map((g) => {
    const count = g.codes
      ? visibleItems.filter((it) => g.codes.includes((it.s || "").toUpperCase())).length
      : visibleItems.length;
    const isActive = activeJstFilter === g.id;
    return `
      <button type="button" class="chip ${isActive ? "active" : ""}" data-jst="${escapeHtml(g.id)}" role="tab" aria-selected="${isActive}">
        ${escapeHtml(g.label)} <span class="chip-count">${count}</span>
      </button>
    `;
  }).join("");

  wrap.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeJstFilter = btn.dataset.jst;
      renderJstChips();
      renderEntries();
    });
  });
}

function renderEntries() {
  const input = document.getElementById("searchInput");
  const q = ((input && input.value) || "").trim().toLowerCase();
  document.getElementById("btnClearSearch")?.classList.toggle("visible", q.length > 0);

  const list = document.getElementById("entriesList");
  if (!list) return;

  const items = (feedData.items || []).filter((it) => {
    if (!isSourceSelected(it.s)) return false;
    if (!itemMatchesJst(it.s, activeJstFilter)) return false;
    if (q && !`${it.t} ${it.s} ${getSourceFullName(it.s)}`.toLowerCase().includes(q)) return false;
    return true;
  });

  if (!items.length) {
    list.innerHTML = `
      <div class="empty-state">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <p>Brak wpisów spełniających wybrane kryteria wyszukiwania.</p>
      </div>
    `;
    return;
  }

  list.innerHTML = items.map((it, idx) => {
    const isNew = prevSeenIds.size > 0 && !prevSeenIds.has(it.id);
    const jst = getJstForCode(it.s);
    const ch = getChannelTag(it.s);
    return `
      <article class="card entry-card ${isNew ? "is-new" : ""}">
        <div class="entry-top">
          <div class="pill-group">
            <span class="badge ${jst.badgeClass}">${escapeHtml(jst.label)}</span>
            ${ch ? `<span class="badge channel-tag">${escapeHtml(ch)}</span>` : ""}
            ${isNew ? `<span class="badge new-tag">NOWE</span>` : ""}
          </div>
          <span class="date-text">${escapeHtml(it.d)}</span>
        </div>
        <a class="entry-link" href="${escapeHtml(it.u || "#")}" target="_blank" rel="noopener">
          ${escapeHtml(it.t)}
        </a>
        <div class="entry-footer">
          <span class="inst-fullname">${escapeHtml(jst.label)}</span>
          <div class="card-actions">
            <button type="button" class="mini-btn btn-share-item" data-idx="${idx}" title="Udostępnij">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>
              Udostępnij
            </button>
            <a class="mini-btn" href="${escapeHtml(it.u || "#")}" target="_blank" rel="noopener" title="Otwórz źródło">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
            </a>
          </div>
        </div>
      </article>
    `;
  }).join("");

  list.querySelectorAll(".btn-share-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const it = items[Number(btn.dataset.idx)];
      if (it) shareItem(`[${getJstForCode(it.s).label}] ${it.t}`, it.u || window.location.href);
    });
  });
}

function renderEvents() {
  const list = document.getElementById("eventsList");
  if (!list) return;
  const events = getUpcomingEvents();

  if (!events.length) {
    list.innerHTML = `
      <div class="empty-state">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
        <p>Brak wykrytych nadchodzących sesji i posiedzeń komisji dla wybranych jednostek.</p>
      </div>
    `;
    return;
  }

  list.innerHTML = events.map((ev, idx) => {
    const isSession = ev.k === "S";
    const dp = parseEventDateParts(ev);
    const jst = getJstForCode(ev.s);
    const kindBadge = isSession
      ? `<span class="badge c-amber">SESJA • ${escapeHtml(jst.label)}</span>`
      : `<span class="badge c-sky">KOMISJA • ${escapeHtml(jst.label)}</span>`;
    const ocrBadge = ev.ocr
      ? `<span class="badge c-crimson" title="Data odczytana ze skanu PDF (OCR)">~OCR</span>`
      : ev.fromFeedItem
      ? `<span class="badge channel-tag" title="Termin wykryty w treści wpisu">z wpisu</span>`
      : "";

    return `
      <article class="card event-card">
        <div class="cal-tile ${isSession ? "session" : "committee"}">
          <span class="cal-month">${dp.month}</span>
          <span class="cal-day">${dp.day}</span>
          <span class="cal-time">${ev.fromFeedItem ? "—" : dp.time}</span>
        </div>
        <div class="event-body">
          <div class="pill-group">${kindBadge}${ocrBadge}</div>
          <a class="entry-link" href="${escapeHtml(ev.u || "#")}" target="_blank" rel="noopener">${escapeHtml(ev.t)}</a>
          <div class="countdown-pill">⏱ ${formatCountdown(ev.at)}</div>
          <div class="entry-footer mt-auto">
            <span class="inst-fullname">${escapeHtml(getSourceFullName(ev.s))}</span>
            <div class="card-actions">
              <button type="button" class="mini-btn btn-dl-ics" data-idx="${idx}" title="Dodaj do kalendarza">+ Kalendarz</button>
              <button type="button" class="mini-btn btn-share-ev" data-idx="${idx}" title="Udostępnij">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>
              </button>
            </div>
          </div>
        </div>
      </article>
    `;
  }).join("");

  list.querySelectorAll(".btn-dl-ics").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ev = events[Number(btn.dataset.idx)];
      if (ev) downloadSingleIcs(ev);
    });
  });

  list.querySelectorAll(".btn-share-ev").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ev = events[Number(btn.dataset.idx)];
      if (ev) shareItem(`${ev.d} — [${getJstForCode(ev.s).label}] ${ev.t}`, ev.u || window.location.href);
    });
  });
}

function renderSourcesSettings() {
  const box = document.getElementById("sourcesCheckboxes");
  if (!box) return;
  const srcs = feedData.sources || [];
  if (!srcs.length) {
    box.innerHTML = `<p class="section-sub">Brak załadowanych jednostek.</p>`;
    return;
  }

  const grouped = JST_GROUPS.filter((g) => g.codes).map((g) => {
    const matching = srcs.filter((s) => g.codes.includes((s.code || "").toUpperCase()));
    return { group: g, sources: matching };
  }).filter((entry) => entry.sources.length > 0);

  box.innerHTML = grouped.map(({ group, sources }) => {
    const codes = sources.map((s) => s.code);
    const allChecked = codes.every((c) => isSourceSelected(c));
    return `
      <div class="toggle-row">
        <div class="toggle-label">
          <span class="badge ${group.badgeClass} mb-1">${escapeHtml(group.label)}</span>
          <strong>${escapeHtml(group.label)}</strong>
          <small>${escapeHtml(sources.map((s) => getChannelTag(s.code)).join(" + "))}</small>
        </div>
        <label class="switch">
          <input type="checkbox" class="jst-check" data-codes="${escapeHtml(codes.join(","))}" ${allChecked ? "checked" : ""} />
          <span class="slider"></span>
        </label>
      </div>
    `;
  }).join("");

  box.querySelectorAll(".jst-check").forEach((chk) => {
    chk.addEventListener("change", () => {
      const allCodes = srcs.map((s) => s.code);
      const selected = new Set(prefs.sources.length === 0 ? allCodes : prefs.sources);
      const groupCodes = (chk.dataset.codes || "").split(",").filter(Boolean);
      groupCodes.forEach((c) => {
        if (chk.checked) selected.add(c);
        else selected.delete(c);
      });
      prefs.sources = selected.size === allCodes.length ? [] : Array.from(selected);
      savePrefs(prefs);
      activeJstFilter = "ALL";
      renderHeroMeeting();
      renderJstChips();
      renderEntries();
      renderEvents();
    });
  });
}

function renderInfoTab() {
  const versionEl = document.getElementById("infoVersion");
  if (versionEl) versionEl.textContent = `v${APP_VERSION}`;

  const updatedEl = document.getElementById("infoDataUpdated");
  if (updatedEl) updatedEl.textContent = feedData.updated_label || "brak danych";

  const feedbackNote = document.getElementById("feedbackNote");
  if (feedbackNote) {
    if (FEEDBACK_URL) {
      feedbackNote.textContent = "Przycisk otworzy zewnętrzny formularz lub profil do zgłaszania uwag.";
    } else if (FEEDBACK_EMAIL) {
      feedbackNote.textContent = "Przycisk przygotuje wiadomość e-mail z automatycznymi danymi o wersji i ekranie.";
    } else {
      feedbackNote.textContent = "Kanał kontaktu nie jest jeszcze skonfigurowany — kliknięcie skopiuje dane techniczne do schowka.";
    }
  }

  const listEl = document.getElementById("infoSourcesList");
  if (!listEl) return;
  const srcs = feedData.sources || [];
  if (!srcs.length) {
    listEl.innerHTML = `<p class="section-sub">Lista źródeł pojawi się po pobraniu danych.</p>`;
    return;
  }

  listEl.innerHTML = srcs.map((s) => {
    const jst = getJstForCode(s.code);
    const ch = getChannelTag(s.code);
    const url = typeof s.url === "string" && /^https?:\/\//i.test(s.url) ? s.url : "";
    return `
      <div class="info-source-row">
        <div class="info-source-meta">
          <span class="badge ${jst.badgeClass}">${escapeHtml(jst.label)}</span>
          ${ch ? `<span class="badge channel-tag">${escapeHtml(ch)}</span>` : ""}
        </div>
        ${url ? `<a class="info-source-link" href="${escapeHtml(url)}" target="_blank" rel="noopener">Otwórz ↗</a>` : ""}
      </div>
    `;
  }).join("");
}

function updateModeUI() {
  document.querySelectorAll(".mode-card").forEach((card) => {
    card.classList.toggle("selected", card.dataset.mode === prefs.mode);
  });
  const optEntries = document.getElementById("optEntries");
  const optSessions = document.getElementById("optSessions");
  const optCommittees = document.getElementById("optCommittees");
  if (optEntries) optEntries.checked = prefs.alertEntries;
  if (optSessions) optSessions.checked = prefs.alertSessions;
  if (optCommittees) optCommittees.checked = prefs.alertCommittees;

  const hint = document.getElementById("modeHint");
  if (!hint) return;
  const hints = {
    phone: "<b>Tylko telefon:</b> Powiadomienia Web Push będą przychodzić bezpośrednio na ten telefon.",
    watch_only: "<b>Tylko zegarek Garmin:</b> Telefon zostanie wyciszony (subskrypcja Push usunięta). Powiadomienia obsłuży widżet na zegarku.",
    both: "<b>Telefon + zegarek:</b> Telefon dostaje powiadomienia Push (zegarek odbierze je lustrzanie). Szczegóły konfiguracji znajdziesz w ikonie <i>i → Instrukcje</i>.",
    off: "<b>Wyłączone:</b> Zero powiadomień Push na tym telefonie. Przeglądasz aplikację wtedy, kiedy chcesz."
  };
  hint.innerHTML = hints[prefs.mode] || "";
}

// =============================================================================
// WEB PUSH
// =============================================================================
async function syncPushSubscription() {
  const statusEl = document.getElementById("pushStatus");
  prefs.alertEntries = Boolean(document.getElementById("optEntries")?.checked);
  prefs.alertSessions = Boolean(document.getElementById("optSessions")?.checked);
  prefs.alertCommittees = Boolean(document.getElementById("optCommittees")?.checked);
  savePrefs(prefs);

  const wantsPhonePush = prefs.mode === "phone" || prefs.mode === "both";

  if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
    if (statusEl) statusEl.textContent = "Ta przeglądarka nie obsługuje Web Push. Na iPhonie dodaj najpierw aplikację do ekranu głównego (Safari → Udostępnij → Do ekranu początkowego).";
    showToast("Zapisano preferencje lokalnie");
    return;
  }

  const reg = await navigator.serviceWorker.ready;
  const existingSub = await reg.pushManager.getSubscription();

  if (!wantsPhonePush) {
    if (existingSub) await existingSub.unsubscribe();
    if (PUSH_WORKER_URL && prefs.subId) {
      try {
        await fetch(`${PUSH_WORKER_URL}/unsubscribe`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: prefs.subId })
        });
      } catch (e) { console.warn(e); }
    }
    if (statusEl) {
      statusEl.textContent = prefs.mode === "watch_only"
        ? "Gotowe: telefon został wyciszony. Powiadomienia obsłuży widżet na zegarku Garmin."
        : "Gotowe: powiadomienia Push na tym telefonie są wyłączone.";
    }
    showToast("Ustawienia zapisane");
    return;
  }

  const perm = await Notification.requestPermission();
  if (perm !== "granted") {
    if (statusEl) statusEl.textContent = "Odmówiono zgody na powiadomienia w ustawieniach telefonu.";
    showToast("Brak zgody na powiadomienia");
    return;
  }

  if (!PUSH_WORKER_URL || !VAPID_PUBLIC_KEY) {
    if (statusEl) statusEl.textContent = "Zapisano lokalnie. Powiadomienia Push w tle nie są jeszcze aktywne w tej wersji testowej.";
    showToast("Zapisano lokalnie");
    return;
  }

  try {
    let sub = existingSub;
    if (!sub) {
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(VAPID_PUBLIC_KEY)
      });
    }
    const resp = await fetch(`${PUSH_WORKER_URL}/subscribe`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: prefs.subId,
        subscription: sub.toJSON(),
        prefs: {
          mode: prefs.mode,
          sources: prefs.sources,
          alertEntries: prefs.alertEntries,
          alertSessions: prefs.alertSessions,
          alertCommittees: prefs.alertCommittees
        }
      })
    });
    const resJson = await resp.json();
    if (resJson.id) {
      prefs.subId = resJson.id;
      savePrefs(prefs);
    }
    if (statusEl) statusEl.textContent = "Gotowe! Powiadomienia Push są aktywne i zsynchronizowane z Twoimi filtrami.";
    showToast("Powiadomienia Push aktywne!");
  } catch (err) {
    console.error(err);
    if (statusEl) statusEl.textContent = "Nie udało się połączyć z serwerem powiadomień.";
    showToast("Błąd synchronizacji Push");
  }
}

async function sendLocalTestNotification() {
  if (!("Notification" in window) || !("serviceWorker" in navigator)) {
    showToast("Brak wsparcia powiadomień w przeglądarce");
    return;
  }
  const perm = await Notification.requestPermission();
  if (perm !== "granted") {
    showToast("Włącz zgodę na powiadomienia");
    return;
  }
  const reg = await navigator.serviceWorker.ready;
  await reg.showNotification("Radar Samorządowy • Test", {
    body: "Powiadomienia na tym telefonie działają bez zarzutu!",
    icon: "./icon-192.png",
    badge: "./badge-72.png",
    data: { url: "./index.html" }
  });
  showToast("Wysłano testowe powiadomienie");
}

function renderAll() {
  detectSurface();
  renderHeroMeeting();
  renderJstChips();
  renderEntries();
  renderEvents();
  renderSourcesSettings();
  renderInfoTab();
  updateModeUI();
}

// =============================================================================
// ZDARZENIA INTERFEJSU
// =============================================================================
document.querySelectorAll("nav.bottom-nav button").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

document.getElementById("btnInfo")?.addEventListener("click", () => {
  switchTab(currentTab === "info" ? lastMainTab : "info");
});

document.getElementById("heroNextMeeting")?.addEventListener("click", () => switchTab("events"));

document.querySelectorAll(".mode-card").forEach((card) => {
  card.addEventListener("click", () => {
    prefs.mode = card.dataset.mode;
    updateModeUI();
  });
});

document.getElementById("btnSavePush")?.addEventListener("click", syncPushSubscription);
document.getElementById("btnTestPush")?.addEventListener("click", sendLocalTestNotification);
document.getElementById("btnRefresh")?.addEventListener("click", () => fetchFeed(true));

document.getElementById("searchInput")?.addEventListener("input", renderEntries);
document.getElementById("btnClearSearch")?.addEventListener("click", () => {
  const input = document.getElementById("searchInput");
  if (input) input.value = "";
  renderEntries();
});

document.getElementById("btnCopyIcs")?.addEventListener("click", async () => {
  const icsUrl = new URL("./kalendarz.ics", window.location.href).href;
  try {
    await navigator.clipboard.writeText(icsUrl);
    showToast("Skopiowano link do kalendarza .ics");
  } catch {
    showToast(icsUrl);
  }
});

document.getElementById("btnToggleAllSources")?.addEventListener("click", () => {
  prefs.sources = [];
  savePrefs(prefs);
  activeJstFilter = "ALL";
  renderAll();
  showToast("Zaznaczono wszystkie jednostki");
});

document.getElementById("btnShareApp")?.addEventListener("click", () => {
  const appUrl = window.location.origin + window.location.pathname;
  shareItem("Radar Samorządowy — Nowa Ruda i okolice", appUrl);
});

document.getElementById("btnFeedback")?.addEventListener("click", async () => {
  if (FEEDBACK_URL) {
    window.open(FEEDBACK_URL, "_blank", "noopener");
    return;
  }
  const diag = getDiagnosticsText();
  if (FEEDBACK_EMAIL) {
    const subject = encodeURIComponent(`Radar Samorządowy (${APP_VERSION}) — uwaga / błąd`);
    const body = encodeURIComponent(`Opis uwagi / błędu:\n\n\n---\n${diag}`);
    window.location.href = `mailto:${FEEDBACK_EMAIL}?subject=${subject}&body=${body}`;
    return;
  }
  try {
    await navigator.clipboard.writeText(diag);
    showToast("Skopiowano dane techniczne do schowka");
  } catch {
    showToast("Uzupełnij FEEDBACK_URL lub FEEDBACK_EMAIL w app.js");
  }
});

document.getElementById("btnInfoInstall")?.addEventListener("click", async () => {
  if (deferredInstallPrompt) {
    deferredInstallPrompt.prompt();
    const choice = await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    if (choice && choice.outcome === "accepted") {
      document.getElementById("installBanner")?.classList.add("hidden");
    }
    updateInstallBanner();
    return;
  }
  const details = document.getElementById("infoInstallDetails");
  if (details) {
    details.open = true;
    details.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } else {
    showToast("Użyj menu przeglądarki → Dodaj do ekranu głównego");
  }
});

document.getElementById("btnResetCache")?.addEventListener("click", async () => {
  showToast("Czyszczenie pamięci aplikacji...");
  try {
    if ("serviceWorker" in navigator) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map((r) => r.unregister()));
    }
    if ("caches" in window) {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    }
  } catch (err) {
    console.warn(err);
  }
  const nextUrl = new URL(window.location.href);
  nextUrl.searchParams.set("refresh", String(Date.now()));
  window.location.replace(nextUrl.href);
});

document.getElementById("btnGenSource")?.addEventListener("click", () => {
  const code = (document.getElementById("newCode")?.value || "BIP-NOWE").trim().toUpperCase();
  const name = (document.getElementById("newName")?.value || code).trim();
  const url = (document.getElementById("newUrl")?.value || "").trim();
  const mode = document.getElementById("newMode")?.value || "bip";
  const commRaw = (document.getElementById("newCommittees")?.value || "*").trim();
  const committees = commRaw.split(",").map((x) => x.trim()).filter(Boolean);

  if (!url.startsWith("http")) {
    showToast("Podaj pełny adres URL (https://...)");
    return;
  }

  const obj = {
    code,
    name,
    url,
    mode,
    enabled: true,
    calendar: { sessions: true, committees: committees.length ? committees : ["*"] },
    extract_pdf_dates: true,
    keywords: [],
    ignore: []
  };
  const pre = document.getElementById("generatedSourceJson");
  if (pre) {
    pre.textContent = JSON.stringify(obj, null, 2);
    pre.style.display = "block";
  }
  const copyBtn = document.getElementById("btnCopySource");
  if (copyBtn) copyBtn.style.display = "inline-flex";
  showToast("Wygenerowano konfigurację JSON");
});

document.getElementById("btnCopySource")?.addEventListener("click", async () => {
  const txt = document.getElementById("generatedSourceJson")?.textContent || "";
  try {
    await navigator.clipboard.writeText(txt);
    showToast("Skopiowano blok JSON do schowka");
  } catch {
    showToast("Zaznacz i skopiuj tekst ręcznie");
  }
});

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  updateInstallBanner();
});

window.addEventListener("appinstalled", () => {
  deferredInstallPrompt = null;
  document.getElementById("installBanner")?.classList.add("hidden");
  showToast("Aplikacja została zainstalowana!");
});

document.getElementById("btnInstall")?.addEventListener("click", async () => {
  if (deferredInstallPrompt) {
    deferredInstallPrompt.prompt();
    const choice = await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    if (choice && choice.outcome === "accepted") {
      document.getElementById("installBanner")?.classList.add("hidden");
    } else {
      updateInstallBanner();
    }
    return;
  }
  document.getElementById("installHelp")?.classList.toggle("hidden");
});

document.getElementById("btnDismissInstall")?.addEventListener("click", () => {
  try {
    sessionStorage.setItem(INSTALL_DISMISS_KEY, "1");
  } catch {}
  document.getElementById("installBanner")?.classList.add("hidden");
});

window.addEventListener("resize", detectSurface, { passive: true });
if (window.matchMedia) {
  const displayModeQuery = window.matchMedia("(display-mode: standalone)");
  if (displayModeQuery.addEventListener) {
    displayModeQuery.addEventListener("change", detectSurface);
  }
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("./sw.js", { scope: "./" }).catch(console.error);
  });
}

detectSurface();
initTheme();
renderInfoTab();
fetchFeed(false);
