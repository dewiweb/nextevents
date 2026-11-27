"""Scraping de leschampslibres.fr : listes catégories et pages de détail."""

import datetime
import html
import re
from urllib.parse import urljoin

import threading

import requests
from bs4 import BeautifulSoup

from .series import norm_series, series_match, slugify

BASE = "https://www.leschampslibres.fr"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 nextevents/1.0"

# (libellé de secours, slug de la page catégorie)
CATEGORIES = [
    ("Rencontre", "rencontres-aux-champs-libres"),
    ("Concert", "concerts-aux-champs-libres"),
    ("Projection", "projections-aux-champs-libres"),
    ("Spectacle", "spectacles-aux-champs-libres"),
    ("Temps fort", "evenements-aux-champs-libres"),
    ("Animation", "animations-aux-champs-libres"),
    ("Atelier", "ateliers-aux-champs-libres"),
    ("Exposition", "expositions-aux-champs-libres"),
    ("RDV4C", "rdv4c-aux-champs-libres"),
    ("Visite", "visites-aux-champs-libres"),
]
# les 5 catégories « vitrine » historiques : défaut du réglage
# gen_categories (le reste — ateliers, visites, rdv4c… — produit un
# volume très supérieur de séances récurrentes)
DEFAULT_CATEGORIES = [
    slug for _, slug in CATEGORIES[:5]]

# Couleurs de card du site : nom du modifieur CSS -> (fond, variante foncée).
# Reflète les classes .v-event--{couleur} / .v-banner--{couleur} du site
# (cf. app-shop-entry.*.css : --color-pale-*). None = fond neutre par défaut.
CARD_COLORS = {
    None:      ("#efeae6", "#bfbbb8"),  # pale-grey / grey-600 (défaut)
    "yellow":  ("#f6e3bb", "#d5bb85"),  # pale-yellow / pale-yellow-600
    "beige":   ("#f6e3bb", "#d5bb85"),  # pale-beige (= pale-yellow)
    "green":   ("#c6d2c9", "#9daa9f"),  # pale-green / pale-green-600
    "red":     ("#e3c2b7", "#c99483"),  # pale-red / pale-red-600
    "blue":    ("#e2dff0", "#beb7e1"),  # pale-blue / pale-blue-600
}

# Séries éditoriales du site : slug de la page série -> libellé.
# La page série (/au-programme/<slug>) liste les événements membres ;
# les pages détail portent parfois un bloc « En savoir plus » vers la
# série — double canal, la page série est la source exhaustive.
SERIES = {"les-grands-temoins": "Les grands témoins"}

SPEC_ICONS = {"Date": "calendar", "Séances": "calendar", "Durée": "timer",
              "Lieu": "pin", "Tarif": "ticket", "Public": "group",
              "Accessibilité": "accessibility"}
SPRITE_LABELS = {v: k for k, v in SPEC_ICONS.items()}
# collision : « Date » et « Séances » partagent le sprite calendar —
# l'inversion garde la dernière clé (« Séances »), donc le spec date
# de la bannière détail s'ajoutait en doublon de « Date » sur la carte.
# Sur la bannière ce sprite désigne toujours la date : « Date » gagne.
SPRITE_LABELS["calendar"] = "Date"
SPEC_ORDER = ["Date", "Séances", "Durée", "Lieu", "Tarif", "Public",
              "Accessibilité"]

# une Session par thread — requests.Session n'est pas sûre en
# partage entre workers (parse_detail / download_image tournent en
# ThreadPoolExecutor) : état et redirections pourraient se mélanger
_tls = threading.local()


def get(url, **kw):
    s = getattr(_tls, "session", None)
    if s is None:
        s = _tls.session = requests.Session()
        s.headers["User-Agent"] = UA
    r = s.get(url, timeout=30, **kw)
    r.raise_for_status()
    return r


def _color_from_classes(classes, prefix):
    """Extrait 'yellow' de classes comme 'v-event--yellow'."""
    for c in classes or []:
        if c.startswith(prefix + "--"):
            name = c.split("--", 1)[1]
            if name in CARD_COLORS:
                return name
    return None


def _plain(s):
    """Texte brut d'une extraction : get_text ne retire que les
    balises réelles ; certaines valeurs du CMS sont du HTML
    doublement échappé («&lt;em&gt;Payant&lt;/em&gt;» rendu en texte
    littéral) — on décode les entités une fois puis on élimine le
    balisage restant, sinon les balises s'afficheraient sur la diapo."""
    if not s:
        return s
    s = html.unescape(s)
    s = re.sub(r"<[a-zA-Z/!][^>]*>", " ", s)
    return " ".join(s.split())


def parse_card(card):
    """Extrait les infos d'une carte .v-event de la liste."""
    link = card.select_one("a.v-event__link")
    if not link or not link.get("href"):
        return None
    img = card.select_one("img.v-event__picture")
    tag = card.select_one(".c-tag__label")
    specs = {}
    for spec in card.select("p.v-event__spec"):
        icon = spec.select_one("svg[aria-label]")
        text = spec.select_one(".v-event__text")
        if icon and text:
            specs[icon["aria-label"]] = _plain(text.get_text())
    return {
        "title": _plain(link.get_text()),
        "url": urljoin(BASE, link["href"]),
        "card_img": urljoin(BASE, img["src"]) if img else None,
        "tag": _plain(tag.get_text()) if tag else None,
        "color": _color_from_classes(card.get("class"), "v-event"),
        "specs": specs,
    }


def event_dates(ev):
    """Extrait (début, fin) du spec Date :
    'Du JJ/MM/AA au JJ/MM/AA' (événement multi-jours, ex. temps fort)
    ou 'JJ/MM/AA à HHhMM'. Renvoie des tuples (a, m, j, h, min)."""
    d = ev["specs"].get("Date", "")
    m = re.search(r"(\d{2})/(\d{2})/(\d{2})\s*au\s*(\d{2})/(\d{2})/(\d{2})", d)
    if m:
        return ((2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)), 0, 0),
                (2000 + int(m.group(6)), int(m.group(5)), int(m.group(4)), 23, 59))
    m = re.search(r"(\d{2})/(\d{2})/(\d{2})\D*(\d{1,2})h(\d{2})?", d)
    if m:
        t = (2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)),
             int(m.group(4)), int(m.group(5) or 0))
        return t, t
    return None, None


def _norm_title(t):
    """Normalisation partagée group_sessions / site_card_index."""
    return re.sub(r"[^a-z0-9à-ÿ]+", "", (t or "").lower())


def site_card_index(categories=None):
    """{titre normalisé → url de la page détail du site} construit
    depuis les cartes des pages catégories. En source OpenAgenda, les
    URLs OA ≠ URLs du site : cette table permet de retrouver la page
    détail (couleur de bannière) par le titre."""
    wanted = (set(categories) if categories is not None
              else set(DEFAULT_CATEGORIES))
    index = {}
    for _, slug in CATEGORIES:
        if slug not in wanted:
            continue
        list_url = f"{BASE}/au-programme/categorie/{slug}"
        page = 1
        while page <= 4:
            url = list_url if page == 1 else f"{list_url}?page={page}"
            try:
                soup = BeautifulSoup(get(url).text, "lxml")
            except Exception:
                break
            cards = soup.select("div.v-event")
            if not cards:
                break
            for card in cards:
                ev = parse_card(card)
                if ev:
                    index.setdefault(_norm_title(ev["title"]), ev["url"])
            page += 1
    return index


def site_detail_enrich(url, title=None, series_tbl=None):
    """Compléments de la page détail du site absents d'OpenAgenda :
    couleur de bannière, intervenants (<strong> de l'introduction
    longue), animateur, note, série éventuelle. Un seul fetch, toutes
    les infos."""
    try:
        soup = BeautifulSoup(get(url).text, "lxml")
    except Exception:
        return {}
    out = {}
    series = series_from_soup(soup, series_tbl or SERIES, url=url)
    if series:
        out["series"] = series
    banner = soup.select_one(".v-banner")
    color = _color_from_classes(
        banner.get("class") if banner else [], "v-banner")
    if color:
        out["color"] = color
    intro_long = soup.select_one(".s-introduction--long")
    if intro_long:
        for junk in intro_long.select("nav, .c-breadcrumb"):
            junk.decompose()
        text = "\n".join(
            ln for ln in (
                _plain(p.get_text(" "))
                for p in intro_long.select("p")
            ) if ln
        ) or _plain(intro_long.get_text(" "))
        # espaces invisibles du CMS (aussi pour _extract_note)
        text = re.sub(r"[​­]", "", text)
        text = re.sub(r"[  ]", " ", text)
        # le titre du site porte parfois « avec X » absent du titre OA
        h1 = soup.select_one("h1")
        site_title = _plain(h1.get_text()) if h1 else title
        speakers, moderator = _extract_people(
            intro_long, site_title, text)
        if not speakers:
            # repli ultime : le slug de l'URL porte parfois « avec-x-y »
            # quand même le titre de la page l'omet
            m = re.search(r"avec-([a-zà-ÿ-]+?)(?=/|$)", url)
            for part in re.split(r"-et-", m.group(1)) if m else []:
                nm = " ".join(w.capitalize() for w in part.split("-"))
                if _is_name(nm):
                    speakers.append({"name": nm, "quality": ""})
        if speakers:
            out["speakers"] = speakers
        if moderator:
            out["moderator"] = moderator
        note = _extract_note(text)
        if note:
            out["note"] = note
    return out


def group_sessions(events, next_label=None):
    """Fusionne les séances multiples d'un même événement : le site
    éclate chaque date en carte séparée (animations, ateliers, visites
    et rdv4c récurrents → des dizaines de cartes par événement). Une
    diapo = un événement : on garde la prochaine séance.
    `next_label` préfixe la date des récurrents (vide = date seule)."""
    if next_label is None:
        from .settings import DEFAULT_NEXT_LABEL
        next_label = DEFAULT_NEXT_LABEL
    groups = {}
    for ev in events:
        groups.setdefault(_norm_title(ev.get("title")), []).append(ev)
    out = []
    for g in groups.values():
        # la carte de la prochaine séance porte image/tag/couleur ;
        # son « Date » est la prochaine occurrence — c'est elle qui
        # compte pour l'affichage et le tri
        g.sort(key=lambda e: e.get("_dt") or (9999, 12, 31, 23, 59))
        ev = g[0]
        if len(g) > 1:
            ev["n_sessions"] = len(g)
            d = ev["specs"].get("Date", "")
            if d and next_label \
                    and not d.startswith(next_label.strip()):
                ev["specs"]["Date"] = f"{next_label}{d}"
        out.append(ev)
    out.sort(key=lambda e: (
        0 if e.get("pinned") else 1, e.get("_dt") or (9999, 12, 31, 23, 59)))
    return out


def list_events(max_pages=99, categories=None):
    """Itère les pages de chaque catégorie et retourne les événements
    dédupliqués, triés chronologiquement. `categories` restreint aux
    slugs donnés ; None = les 5 catégories vitrine historiques."""
    wanted = (set(categories) if categories is not None
              else set(DEFAULT_CATEGORIES))
    events, seen = [], set()
    for cat_label, slug in CATEGORIES:
        if slug not in wanted:
            continue
        list_url = f"{BASE}/au-programme/categorie/{slug}"
        page = 1
        while page <= max_pages:
            url = list_url if page == 1 else f"{list_url}?page={page}"
            try:
                soup = BeautifulSoup(get(url).text, "lxml")
            except Exception as e:
                # une catégorie KO (404, timeout) ne doit pas emporter
                # les autres — on passe à la suivante
                print(f"  ! {cat_label} p{page} KO : {e}")
                break
            cards = soup.select("div.v-event")
            if not cards:
                break
            new = 0
            for card in cards:
                ev = parse_card(card)
                if ev and ev["url"] not in seen:
                    seen.add(ev["url"])
                    if not ev.get("tag"):
                        ev["tag"] = cat_label
                    events.append(ev)
                    new += 1
            if new == 0:
                break
            print(f"  {cat_label} p{page} : {new} événements")
            page += 1
    today = datetime.date.today()
    today = (today.year, today.month, today.day)
    for ev in events:
        start, end = event_dates(ev)
        ev["_dt"] = start
        # événement multi-jours en cours (début passé ou aujourd'hui) :
        # épinglé en tête du diaporama jusqu'à sa date de fin
        ev["pinned"] = bool(
            start and end and start[:3] != end[:3]
            and start[:3] <= today <= end[:3]
        )
    events.sort(key=lambda e: (
        0 if e["pinned"] else 1, e["_dt"] or (9999, 12, 31, 23, 59)))
    return events


def parse_detail(ev, series_tbl=None):
    """Complète un événement avec sa page détail : description, image HD,
    crédit, durée, couleur de bannière, série éventuelle.
    `series_tbl` = table de détection (series_map ou SERIES)."""
    try:
        soup = BeautifulSoup(get(ev["url"]).text, "lxml")
    except Exception as e:
        print(f"  ! détail KO {ev['url']} : {e}")
        return ev

    # vraie image de l'événement : bannière, sinon og:image / carte
    # UNIQUEMENT si elles pointent vers /media/ (le site renvoie sinon son
    # logo générique /build/.../share.png)
    img = soup.select_one("img.v-banner__picture")
    og = soup.select_one('meta[property="og:image"]')
    if img and img.get("src"):
        ev["image"] = urljoin(BASE, img["src"])
    elif og and "/media/" in og.get("content", ""):
        ev["image"] = og["content"]
    elif ev.get("card_img") and "/media/" in ev["card_img"]:
        ev["image"] = ev["card_img"]
    else:
        ev["image"] = None

    # la couleur de bannière l'emporte sur celle de la card si définie
    banner = soup.select_one(".v-banner")
    color = _color_from_classes(banner.get("class") if banner else [], "v-banner")
    if color:
        ev["color"] = color

    cap = soup.select_one(".v-banner__caption")
    ev["credit"] = _plain(cap.get_text()) if cap else ""

    intro = soup.select_one(".s-introduction:not(.s-introduction--long)") or soup.select_one(".s-introduction")
    if intro:
        for junk in intro.select("nav, .c-breadcrumb"):
            junk.decompose()
        ev["desc"] = _plain(intro.get_text(" "))

    # description détaillée : intervenants (noms en <strong>) et animateur
    intro_long = soup.select_one(".s-introduction--long")
    if intro_long:
        for junk in intro_long.select("nav, .c-breadcrumb"):
            junk.decompose()
        ev["desc_long"] = "\n".join(
            ln for ln in (
                _plain(p.get_text(" "))
                for p in intro_long.select("p")
            ) if ln
        ) or _plain(intro_long.get_text(" "))
        ev["speakers"], ev["moderator"] = _extract_people(
            intro_long, ev["title"], ev["desc_long"])
        ev["note"] = _extract_note(ev["desc_long"])
    else:
        ev["desc_long"] = ev.get("desc", "")
        ev["speakers"], ev["moderator"] = _extract_people(
            intro_long, ev["title"], ev["desc_long"])
        ev["note"] = _extract_note(ev["desc_long"])

    for spec in soup.select("p.v-banner__spec"):
        use = spec.select_one("use[href]")
        text = spec.select_one(".v-banner__text")
        if use and text:
            m = re.search(r"sprite-([a-z-]+)", use["href"])
            label = SPRITE_LABELS.get(m.group(1)) if m else None
            if label and label not in ev["specs"]:
                ev["specs"][label] = _plain(text.get_text())

    # appartenance à une série : lien « En savoir plus » ou <h2> au nom
    # d'une série suivie (series_map ou SERIES) — présent sur une
    # partie seulement des pages, mark_series complète via la page
    # série pour les autres
    series = series_from_soup(soup, series_tbl or SERIES,
                              url=ev.get("url"))
    if series:
        ev["series"] = series

    # bloc « Destiné à … / Accessibilité » : le site reflète les champs
    # OpenAgenda (publics / accessibility) — extraction directe, sans
    # requête supplémentaire
    aud = soup.select_one(".v-audience__intending .v-audience__tag")
    ev["audience"] = _plain(aud.get_text(" ")) if aud else ""
    if ev["audience"]:
        ev["specs"]["Public"] = ev["audience"]
    ev["access_venue"] = [
        _plain(li.get_text(" "))
        for li in soup.select(".v-audience__accessibility .v-audience__item")
        if li.get_text(strip=True)
    ]
    # mentions « actionnables » (LSF, audiodescription…) dans la
    # description : seules celles-ci montent en spec sur la diapo — le
    # reste reste éditable dans la webui
    ev["access"] = _extract_access(ev.get("desc_long") or "")
    if ev["access"]:
        ev["specs"]["Accessibilité"] = ev["access"].replace("\n", " · ")
    return ev


# mentions d'accessibilité « actionnables » repérables dans la
# description (pas de champ dédié côté OpenAgenda : texte libre des
# programmateurs). Chaque motif produit un libellé normalisé affichable
# sur une diapo ; les handicaps pris en compte sur place restent dans
# access_venue (référence webui, pas de spec diapo).
_ACCESS_PATTERNS = [
    (re.compile(r"interpr[ée]t\w*\s+en\s+LSF|langue des signes", re.I),
     "Interprétation en LSF"),
    (re.compile(r"audiodescri\w*|audio-description", re.I),
     "Audiodescription"),
    (re.compile(r"surtitr", re.I), "Surtitrage"),
    (re.compile(r"boucle magn[ée]tique|collier magn[ée]tique"
               r"|casque d'amplification", re.I),
     "Dispositifs d'écoute amplifiée"),
]


def _extract_access(text):
    """Mentions d'accessibilité trouvées dans la description détaillée,
    une par ligne, dédupliquées."""
    out = []
    for pat, label in _ACCESS_PATTERNS:
        if pat.search(text) and label not in out:
            out.append(label)
    return "\n".join(out)


def parse_series(text):
    """« slug = Libellé [| fichier-logo] » par ligne → [(slug, libellé,
    logo)]. Lignes vides, « # » ou sans « = » ignorées."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, rest = line.split("=", 1)
        label, _, logo = rest.partition("|")
        k, label, logo = k.strip(), label.strip(), logo.strip()
        if k and label:
            out.append((k, label, logo or None))
    return out


def parse_series_map(text):
    """« slug = Libellé » par ligne → dict (réglage series_map).
    La partie « | logo.png » éventuelle est ignorée — elle ne sert
    qu'au rendu du badge (cf. series_brand/today)."""
    return {k: l for k, l, _ in parse_series(text)}


def series_tables(text):
    """Tables de résolution d'une série par ordre de priorité —
    chacune une liste de (identifiant, libellé, logo) :

    1. réglage series_map (« slug = Libellé | logo ») — l'utilisateur
       peut y surcharger un libellé par défaut ou ajouter les siennes
    2. SERIES : slugs de pages série du site
    3. SERIES_KEYWORDS : keywords OA (identifiants ≠ slugs de page)

    La résolution d'une série *détectée* (libellé canonique, logo, URL
    de la page série) est additive sur les trois tables — events.json
    peut porter une série issue d'une config passée. La *détection*,
    elle, reste en « series_map ou table par défaut » (mark_series,
    oa._base_map) : configurer le champ remplace les séries suivies."""
    from .oa import SERIES_KEYWORDS
    return [
        parse_series(text),
        [(k, l, None) for k, l in SERIES.items()],
        [(k, l, None) for k, l in SERIES_KEYWORDS.items()],
    ]


def series_brand(text, series):
    """Résout (libellé canonique, logo) pour une série détectée —
    events.json peut contenir un libellé d'une ancienne config ou le
    keyword brut (« Grandstemoins ») : on matche clé et libellé de
    series_map (normalisés, même règle que series_match), puis les
    tableaux par défaut site/OA.
    Renvoie (None, None) si la série n'est dans aucun tableau —
    l'appelant garde alors la valeur brute."""
    if not norm_series(series):
        return "", None
    for rows in series_tables(text):
        for k, l, g in rows:
            if series_match(series, (k, l)):
                return l, g
    return None, None


def _series_key_for(ident, table):
    """Clé de la table correspondant à un identifiant — mêmes règles
    que series_match, sur les clés uniquement."""
    return series_match(ident, table.keys())


def _series_label_for(ident, table):
    """Libellé de la table correspondant à un identifiant de série —
    clés et libellés sont tous deux candidats (un identifiant brut peut
    être l'un ou l'autre)."""
    m = series_match(ident, list(table.keys()) + list(table.values()))
    # clé → libellé de sa ligne ; libellé → lui-même
    return table.get(m, m) if m is not None else None


def series_from_soup(soup, table, url=None):
    """Libellé de série détecté sur une page détail.

    Signaux par ordre de fiabilité :
    1. lien « En savoir plus » (bouton c-button) vers la page série —
       les liens v-event__link des blocs « Les autres … » pointent des
       séries/événements voisins et ne doivent pas être captés ;
    2. le slug de la page elle-même — une expo comme « Jardins
       d'hiver » vit directement sur la page série ;
    3. <h2> du contenu propre de la page (.s-richtext) portant le nom
       d'une série suivie — les h2 des sections voisines (« Dans le
       Mag », « Les autres … ») vivent dans v-events__content."""
    scope = soup.select_one("main") or soup
    for a in scope.select('a[href*="/au-programme/"]'):
        h = a.get("href") or ""
        if "/categorie/" in h or re.search(r"/\d+", h):
            continue
        txt = " ".join(a.get_text().split()).lower()
        if "c-button" not in (a.get("class") or []) \
                and "en savoir plus" not in txt:
            continue
        lbl = _series_label_for(
            h.rstrip("/").rsplit("/", 1)[-1], table)
        if lbl:
            return lbl
    if url:
        slug = re.sub(r"/\d+/?$", "", url.rstrip("/")).rsplit("/", 1)[-1]
        lbl = _series_label_for(slug, table)
        if lbl:
            return lbl
    for h2 in scope.select(".s-richtext h2"):
        lbl = _series_label_for(" ".join(h2.get_text().split()), table)
        if lbl:
            return lbl
    return None


def series_event_ids(slug):
    """IDs numériques des événements liés depuis la page série du site
    (/au-programme/<slug> liste des cartes dont l'URL finit par /NNNNN)."""
    try:
        return set(re.findall(
            r"/au-programme/[^\"'<>]+/(\d+)",
            get(f"{BASE}/au-programme/{slug}").text))
    except Exception as e:
        print(f"  ! page série {slug} KO : {e}")
        return set()


def series_event_ids_for(slug, label, cache=None):
    """IDs des événements d'une série — sondes successives de pages
    /au-programme/<slug> plausibles :

    1. la clé telle quelle (« les-grands-temoins »)
    2. la clé slugifiée (« Chouettes_Conf » → « chouettes-conf »)
    3. le slug dérivé du libellé (« fetedelascience » + « Fête de la
       science » → « fete-de-la-science »)
    4. les clés et slug de libellé des tables par défaut résolues par
       l'identifiant (« grandstemoins » → « les-grands-temoins »)"""
    from .oa import SERIES_KEYWORDS
    cands = [slug, slugify(slug), slugify(label)]
    for tbl in (SERIES, SERIES_KEYWORDS):
        for ident in (slug, label):
            k = _series_key_for(ident, tbl)
            if k:
                cands += [k, slugify(tbl[k])]
    seen = set()
    for c in cands:
        if c and c not in seen:
            seen.add(c)
            if cache is not None and c in cache:
                ids = cache[c]
            else:
                ids = series_event_ids(c)
                if cache is not None:
                    cache[c] = ids
            if ids:
                return ids
    return set()


def _unique_series_rows(table):
    """Déduplique les lignes d'une table pointant la même série (même
    clé ou même libellé normalisé) — évite de sonder deux fois la même
    page série quand series_map contient des alias."""
    seen, out = set(), []
    for slug, label in table.items():
        sig = (norm_series(slug), norm_series(label))
        if sig[0] in seen or sig[1] in seen:
            continue
        seen.update(sig)
        out.append((slug, label))
    return out


def mark_series(events, series_map=None):
    """Marque ev['series'] d'après les pages séries du site — source
    exhaustive (toutes les pages détail ne portent pas le bloc série).
    `series_map` surcharge les séries à suivre (réglage series_map)."""
    cache = {}   # une page série n'est sondée qu'une fois par passe
    for slug, label in _unique_series_rows(series_map or SERIES):
        ids = series_event_ids_for(slug, label, cache)
        for ev in events:
            m = re.search(r"/(\d+)/?$", ev.get("url") or "")
            if m and m.group(1) in ids:
                ev["series"] = label


# ——— extraction best-effort des intervenants / animateurs ———
# Les rédacteurs ont une certaine liberté ; les noms sont *souvent* en
# <strong> suivis de leur qualité, l'animateur signalé par « animé par ».
# Des replis existent (« X est qualité » dans le texte, « avec X » dans le
# titre). La webui permet de corriger avant génération de la diapo du jour.

_NAME = r"[A-ZÀ-Ý][\wÀ-ÿ'’\-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’\-]+){1,4}"

# coupe une qualité aux frontières narratives / mentions annexes
_QUALITY_CUT = re.compile(
    r"(?:\.(?=\s|$)"
    r"|\s+et\s+anim[ée]e?|\s+anim[ée]e?\s+par|\s+En lien|\s+En partenariat"
    r"|\s+Rencontre|\s+Suivie|\s+Dans le cadre|\s+Production\b"
    r"|\s+Auteurs?\b|\s+mise en scène|\s+dont\b"
    # « , <mot-outil> » : ce qui suit n'est plus la qualité
    r"|,\s+(?:de|du|des|d['’]|la|le|les|à|auprès|pour|qui|que|dont|afin"
    r"|nous|vous|on|en|et|ou)\s"
    r"|,\s+(?:raconte|retrace|revient|explique|présente|analyse|interroge"
    r"|détaille|propose|débat|explore|explorent|décrypte|décryptent|imprime"
    r"|impriment|emmène|plonge|interprète|présentent|expose|exposent|"
    r"racontent|introduit|intervient|nous|ils|il)\b"
    # « , Nom Propre, » : un nouvel intervenant commence — la qualité
    # du précédent s'arrête là (ex : « chercheuse kosovare, Régine
    # Waintrater, psychanalyste »)
    rf"|,\s+{_NAME}(?=\s*,)).*", re.S)

# la qualité commence directement par un verbe narratif → pas une qualité
_LEADING_VERB = re.compile(
    r"^(?:imprime|impriment|explore|explorent|retrace|retracent|décrypte"
    r"|décryptent|revient|reviennent|ensemble|nous|ils|il)\b")


def _clean_quality(t):
    t = " ".join(t.split())
    t = re.sub(r"^(?:est\s+|,\s*|:\s*)", "", t)
    t = _QUALITY_CUT.sub("", t)
    t = t.strip(" ,.;:")
    t = re.sub(r"\s+et$", "", t).strip()
    return "" if _LEADING_VERB.match(t) else t


def _is_name(s):
    return (
        3 <= len(s) <= 60 and ":" not in s and s[0].isupper()
        and len(s.split()) >= 2
    )


# mots qui trahissent une qualité/fonction — leur présence est requise
# pour le repli « Nom, qualité » en texte libre (intros sans <strong>)
_QUAL_WORDS = (
    r"artiste|auteur|autrice|romanci|po[èe]te|essayiste|dramaturge|"
    r"scénographe|metteur|choréograph|danseu|comédien|circassien|"
    r"jongleur|musicien|compositeur|compositrice|interprète|performeu|"
    r"vidéaste|plasticien|photographe|illustrat|réalisat|producteur|"
    r"chercheur|chercheure|historien|sociologue|philosophe|journaliste|"
    r"médecin|architecte|designer|libraire|éditeur|éditrice|traduct|"
    r"curateur|conservateur|médiateur|vulgarisat|ingénieur|biologiste|"
    r"neuroscien|géographe|économiste|diplomate|magistrat|avocat|"
    r"juriste|ethno|anthropolog|archéolog|paléo|géolog|astrophys|"
    r"physicien|mathématici|informatici|professeur|directeur|directrice"
)

# « Nom, qualité » et « Nom et Nom, qualité commune » en plein texte.
# La qualité peut commencer directement par le mot de fonction
# (« , libraire de… ») et s'arrête à la prochaine suite « , Nom
# Propre », à la ponctuation forte ou en fin de chaîne — le nettoyage
# narratif revient ensuite à _clean_quality.
_PERS_LIST_RE = re.compile(
    rf"(?<![\wÀ-ÿ])({_NAME}(?:\s*(?:,| et )\s*{_NAME})*)"
    rf"\s*,\s*([^.;!?\n]{{0,140}}?(?:{_QUAL_WORDS})[^.;!?\n]{{0,220}})"
    rf"(?=\s*,\s*{_NAME}|\s*[.;!?]|\s*$)")

# faux positifs : collectifs, lieux, médias capturés comme noms propres
_DENY_NAME = re.compile(
    r"champs\s+libres|bibliothèque|médiathèque|auditorium|musée|"
    r"université|laboratoire|association|collectif|compagnie|"
    r"fondation|institut|librairie|éditions|grand\s+continent|"
    r"sciences\s+ouest", re.I)

# un nom propre ne commence jamais par un article/préposition
_NAME_LEAD_BAD = re.compile(
    r"^(?:du|de|des|la|le|les|l['’]|un|une|en|sur|sous|au|aux|"
    r"dans|par|pour|avec)\b", re.I)


def _extract_people(intro_long, title, text):
    speakers, seen = [], set()
    # espaces invisibles du CMS : zero-width et soft hyphen fusionnent
    # les matches, les insécables cassent les frontières de mots
    # (ex : « Mirabelle Fr&#8203;éville » → animateur tronqué)
    text = re.sub(r"[​­]", "", text or "")
    text = re.sub(r"[  ]", " ", text)

    def add(name, quality=""):
        name = re.sub(r"^avec\s+(?:l['’]\s*)?", "", name, flags=re.I)
        name = name.strip(" ,.;:")
        if _is_name(name) and not _DENY_NAME.search(name) \
                and not _NAME_LEAD_BAD.match(name) and name not in seen:
            seen.add(name)
            speakers.append({"name": name, "quality": quality[:220]})

    # noms en <strong>/<b> : la qualité est le texte jusqu'au suivant
    strongs = []
    for st in (intro_long.select("strong, b") if intro_long else []):
        name = _plain(st.get_text())
        bits = []
        for sib in st.next_siblings:
            if getattr(sib, "name", None) in ("strong", "b", "br", "p"):
                break
            bits.append(sib.get_text() if hasattr(sib, "get_text") else str(sib))
        strongs.append((name, _plain("".join(bits))))
    quals = [_clean_quality(q) for _, q in strongs]
    for i, q in enumerate(quals):
        if q in ("et", "&") and i + 1 < len(quals):
            quals[i] = quals[i + 1]  # « A et B, qualité commune »
        elif q.startswith("et "):
            # « A et l'historien B » : la qualité est partagée par la paire
            shared = re.sub(
                r"^(?:l['’]|le |la |les |un |une |des )", "",
                q[3:].strip())
            quals[i] = shared
            if i + 1 < len(quals):
                quals[i + 1] = shared
    for (name, _), q in zip(strongs, quals):
        add(name, q)

    # repli : « X est qualité » directement dans le texte
    if not speakers:
        for m in re.finditer(rf"({_NAME})\s+est\s+([^.;\n]{{4,180}})", text):
            add(m.group(1), _clean_quality(m.group(2)))

    # repli : « Nom, qualité » / « Nom et Nom, qualité commune » en
    # pleine prose (intros sans <strong> : « Carlo Cerato, artiste
    # circassien jongleur, Jean-Michel Courty et Édouard Kierlik,
    # professeurs de physique à Sorbonne Université »)
    if not speakers:
        for m in _PERS_LIST_RE.finditer(text):
            qual = _clean_quality(m.group(2))
            for nm in re.split(r"\s*,\s*|\s+et\s+", m.group(1)):
                add(nm, qual)

    # repli : « … avec X » dans le titre
    if not speakers:
        m = re.search(r"avec\s+(.{3,50})$", title or "", re.I)
        if m:
            for nm in re.split(r"\s+et\s+|,", m.group(1)):
                add(nm)

    moderator = ""
    for pat in (r"anim[ée]e?\s+par\s+(" + _NAME + ")",
                r"présentée?\s+par\s+(" + _NAME + ")"):
        m = re.search(pat, text)
        if m:
            moderator = m.group(1)
            break
    # l'animateur n'est pas un intervenant ; le texte aplati peut avoir
    # tronqué son nom (balise éclatée) → rapprocher du nom connu
    if moderator:
        for s in speakers:
            if s["name"].startswith(moderator):
                moderator = s["name"]
                break
        speakers = [s for s in speakers if s["name"] != moderator]
    return speakers, moderator


# phrases de la description détaillée qui relèvent d'une mention de pied
# de diapo (partenaires, dédicace…) — elles doivent *commencer* le
# segment pour éviter les faux positifs du récit (« suivi », « cadre »
# sont fréquents en pleine phrase). Proposition préremplie du champ
# « notes » de la diapo du jour.
_NOTE_RE = re.compile(
    r"^(?:en partenariat|en lien avec|dans le cadre|suivi[ée]e?\b"
    r"|rencontre suivie|entrée libre|sur réservation|séance de dédicace"
    r"|une séance de dédicace|gratuit\b)", re.I)


def _extract_note(text):
    notes = []
    for ln in (text or "").split("\n"):
        ln = " ".join(ln.split()).strip(" ​")
        if not ln:
            continue
        # retire le bout « animée par … » déjà affiché à part
        ln = re.sub(r"^.*?anim[ée]e?\s+par\s+" + _NAME, "", ln)
        for seg in re.split(r"(?<=[.!?])\s+", ln):
            seg = re.sub(r"^et\s+", "", seg.strip(" ,.;:"))
            if seg and _NOTE_RE.match(seg) and seg not in notes:
                notes.append(seg[0].upper() + seg[1:])
    return "\n".join(notes)
