"""Diapos du jour : slides fixes sans visuel pour la diffusion pendant
une rencontre à l'auditorium (titre + intervenants + animateur).
Générées à la demande depuis la webui dans today/html/<stem>.html,
rendues en today/<stem>.png, puis poussées vers le partage SMB / FTP
configuré."""

import base64
import html
import io
import re
from pathlib import Path
from string import Template

from .media import ensure_fonts
from .paths import ASSET_DIR
from .layout import write_manifest
from .settings import OUT_DIR, atomic_write
from .scrape import BASE, CARD_COLORS

_TEMPLATE = None
_TEMPLATE_QR = None


def _template():
    global _TEMPLATE
    if _TEMPLATE is None:
        _TEMPLATE = Template(
            (ASSET_DIR / "today_template.html").read_text(encoding="utf-8")
        )
    return _TEMPLATE


def _template_qr():
    global _TEMPLATE_QR
    if _TEMPLATE_QR is None:
        _TEMPLATE_QR = Template(
            (ASSET_DIR / "today_qr_template.html").read_text("utf-8")
        )
    return _TEMPLATE_QR


# seuil de bascule clair→sombre : au-delà de cette luminance le texte
# encre #141414 offre un meilleur contraste que le texte écru (point
# d'équilibre calculé ≈ 0,18 — tous les fonds de la palette charte
# restent en dessous, seul le colorpicker libre peut la dépasser)
_LIGHT_BG_MIN = 0.18


def _lum(bg):
    """Luminance relative (WCAG) d'un hex #rrggbb : 0 = noir, 1 = blanc."""
    r, g, b = (int(bg[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [(c / 12.92 if c <= 0.03928
            else ((c + 0.055) / 1.055) ** 2.4) for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


# recouvrement pour fond clair (colorpicker libre) : les couleurs figées
# en dur dans les templates (filigrane, filets, variantes série/QR)
# restent calées « texte clair sur fond sombre » sans ces règles —
# $light/$muted/$faint sont permutées à part dans today_html
_LIGHT_CSS = (
    ".watermark{color:rgba(20,20,20,.06)}"
    ".mod{border-top-color:rgba(20,20,20,.15)}"
    ".card.gt h1{color:#16203f}.card.gt .rule{background:#3357a3}"
    ".card.gt .speaker .name{color:#3357a3}"
    ".card.gt .spk-label,.card.gt .speaker .qual{color:#5a6f96}"
    ".card.gt .subtitle,.card.gt .mod{color:#5a6f96}"
    ".card.gt .mod{border-top-color:rgba(51,87,163,.3)}"
    ".card.gt .mod-line b{color:#16203f}"
)
_LIGHT_CSS_QR = (
    ".watermark{color:rgba(20,20,20,.06)}"
    ".qr-text{color:#3357a3}.qr-text b{color:#16203f}"
)


def today_html(data, fonts):
    """data : {title, tag, color, bg, speakers[{name, quality}],
    moderator, series}. Renvoie le HTML autonome (fontes embarquées),
    version sombre de la charte : fond sombre, texte clair, pastel en
    accent. Si `series` est renseigné (ex. « Les grands témoins »), le
    modèle com de la série est transposé en sombre : rond marine,
    titre majuscule, composition à gauche."""
    accent = CARD_COLORS.get(data.get("color"), CARD_COLORS[None])[0]
    series = (data.get("series") or "").strip()
    # série (ex. Les grands témoins) : modèle com transposé en sombre —
    # fond bleu nuit, rond marine, titre clair majuscule
    bg = data.get("bg") or ("#16203f" if series else "#141414")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", bg):
        bg = "#16203f" if series else "#141414"
    # fond clair choisi au colorpicker → jeu de texte sombre
    dark_txt = _lum(bg) > _LIGHT_BG_MIN
    speakers_html = "".join(
        f'<div class="speaker"><span class="name" data-ed>'
        f'{html.escape(s["name"])}</span>'
        + (f'<span class="qual" data-ed>{html.escape(s["quality"])}</span>'
           if s.get("quality") else "")
        + "</div>"
        for s in data.get("speakers", [])
        if s.get("name")
    )
    moderator = (data.get("moderator") or "").strip()
    # accord avec le nom de la catégorie : rencontre/projection animée,
    # concert/spectacle/temps fort animé
    fem = (data.get("tag") or "").lower() in (
        "rencontre", "projection", "conférence", "lecture", "visite")
    footer_bits = []
    if moderator:
        footer_bits.append(
            f'<div class="mod-line" data-ed>'
            f'{"Animée" if fem else "Animé"} par '
            f"<b>{html.escape(moderator)}</b></div>")
    # lignes libres (partenaires, séance de dédicace…) — aucun espace
    # occupé si le champ est vide
    for ln in (data.get("note") or "").splitlines():
        ln = ln.strip()
        if ln:
            footer_bits.append(
                f'<div class="note-line" data-ed>{html.escape(ln)}</div>')
    # mentions d'accessibilité (LSF, audiodescription…) — idem : aucun
    # espace occupé si le champ est vide
    for ln in (data.get("access") or "").splitlines():
        ln = ln.strip()
        if ln:
            footer_bits.append(
                f'<div class="access-line" data-ed>{html.escape(ln)}</div>')
    footer_html = (
        f'<div class="mod">{"".join(footer_bits)}</div>'
        if footer_bits else ""
    )
    logo = ASSET_DIR / "logo-mark.svg"
    logo_full = ASSET_DIR / "logo-full.svg"
    series_logo_uri = None
    if series and data.get("series_logo"):
        series_logo_uri = _img_uri(data["series_logo"])
    if series_logo_uri:
        # identité propre de la série : le logo remplace le rond GT
        badge_html = (f'<div class="gt-badge gt-badge--img">'
                      f'<img src="{series_logo_uri}"></div>')
    elif series:
        badge_html = (
            f'<div class="gt-badge"><span class="gt-name">'
            f'{html.escape(series)}</span><span class="gt-logo">'
            f'{logo_full.read_text("utf-8") if logo_full.exists() else ""}'
            "</span></div>"
        )
    else:
        badge_html = (
            f'<span class="tag">'
            f'{html.escape(data.get("tag") or "Événement")}</span>'
        )
    title = data.get("title", "")
    # espace insécable avant la ponctuation double : évite un « ? »
    # orphelin en fin de ligne et respecte la typographie française
    title_esc = re.sub(r"\s+([?!:;»])", "&nbsp;\\1", html.escape(title))
    # ligne(s) libres sous le titre — réalisateur, année, production…
    # pour les projections ; vide = rien d'affiché
    sub_html = "".join(
        f'<div class="subtitle" data-ed>{html.escape(ln)}</div>'
        for ln in (data.get("subtitle") or "").splitlines()
        if ln.strip())
    n = len(title)
    # intervenants : la zone .middle est bornée — sans taille
    # dégressive, des noms en surnombre sont tronqués par
    # l'overflow caché ; on réduit plutôt que couper
    nspk = sum(1 for s in data.get("speakers", []) if s.get("name"))
    # nom de série : le mot le plus long doit tenir dans les ~206px
    # utiles du rond (un glyphe majuscule ≈ 0,62× la taille de fonte)
    # — un keyword d'un seul tenant (« FETEDELASCIENCE ») débordait
    words = (series or "").split()
    longest = max([len(w) for w in words] or [0])
    fit = int(206 / (0.62 * max(longest, 1)))
    return _template().substitute(
        font_regular=fonts["regular"],
        font_medium=fonts["medium"],
        accent=accent,
        bg=bg,
        light="#141414" if dark_txt else "#efeae6",
        muted="#57534f" if dark_txt else "#8f8c8a",
        faint="#7a7572" if dark_txt else "#bfbbb8",
        theme_css=_LIGHT_CSS if dark_txt else "",
        variant=" gt" if series else "",
        badge_html=badge_html,
        h1_size=80 if n < 42 else 64 if n < 80 else 52,
        # taille dégressive : gabarit « Les grands témoins » à 36px,
        # bornée par le mot le plus long
        gt_size=min(
            (36 if len(series or "") <= 20
             else 30 if len(series or "") <= 30
             else 22 if len(series or "") <= 44
             else 18 if len(series or "") <= 60 else 15),
            fit),
        spk_name=54 if nspk <= 2 else 44 if nspk == 3
                 else 36 if nspk == 4 else 30,
        spk_gap=32 if nspk <= 2 else 22 if nspk == 3
                else 14 if nspk == 4 else 10,
        spk_qual=32 if nspk <= 2 else 28 if nspk == 3
                 else 24 if nspk == 4 else 20,
        # qualité bornée à 2 lignes jusqu'à 3 intervenants, 1 au-delà —
        # sinon le bloc peut toujours dépasser la hauteur de carte
        spk_clamp=2 if nspk <= 3 else 1,
        title=title_esc,
        subtitle_html=sub_html,
        speakers_label="Avec" if speakers_html else "",
        speakers_html=speakers_html,
        footer_html=footer_html,
        logo_mark=logo.read_text("utf-8") if logo.exists() else "",
    )


_IMG_EXTS = {".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif"}


def _img_uri(path_str):
    """Fichier image → data URI. Les chemins relatifs sont résolus
    depuis le dossier de sortie configuré, son parent, puis les assets
    et la racine du projet — et le fichier doit rester dans l'une de
    ces racines : le chemin vient du réglage series_map, rien ne
    justifie de lire un fichier arbitraire (| /etc/…)."""
    from .paths import ROOT
    from .settings import resolve_out_dir
    out = resolve_out_dir()
    roots = tuple(b.resolve()
                  for b in (out, out.parent, ASSET_DIR, ROOT))
    p = Path(path_str).expanduser()
    cands = [p] if p.is_absolute() else [b / p for b in roots]
    for cand in cands:
        if cand.suffix.lower() not in _IMG_EXTS or not cand.is_file():
            continue
        cand = cand.resolve()
        if any(cand.is_relative_to(b) for b in roots):
            import mimetypes
            mime = mimetypes.guess_type(cand.name)[0] or "image/png"
            return ("data:" + mime + ";base64,"
                    + base64.b64encode(cand.read_bytes()).decode())
    return None


_SERIES_URL_CACHE = {}


def _series_url(series, series_map_text=""):
    """URL de la page série sur le site. Les identifiants sont des
    slugs de page série *ou* des keywords OA : on essaie chaque clé
    dont le libellé correspond (series_map d'abord, puis les tables
    par défaut — résolution additive comme series_brand), la première
    qui répond gagne. Retombe sur la page programme générique.
    Le résultat est mis en cache pour la durée du process : le sondage
    HTTP ne se paie qu'une fois par série."""
    from .scrape import get, series_tables
    key = (series, series_map_text or "")
    if key in _SERIES_URL_CACHE:
        return _SERIES_URL_CACHE[key]
    seen, cands = set(), []
    for rows in series_tables(series_map_text):
        for k, l, _ in rows:
            if l == series and k not in seen:
                seen.add(k)
                cands.append(k)
    url = f"{BASE}/au-programme"
    for slug in cands:
        try:
            get(f"{BASE}/au-programme/{slug}")
            url = f"{BASE}/au-programme/{slug}"
            break
        except Exception:
            continue  # keyword OA sans page série équivalente
    _SERIES_URL_CACHE[key] = url
    return url


def qr_html(series, bg, fonts, series_map=""):
    """Slide QR d'une série (modèle com : « Retrouvez … en scannant le
    QR code ») — même fond sombre que la diapo du jour."""
    url = _series_url(series, series_map)
    import qrcode
    qr = qrcode.QRCode(border=0, box_size=18)
    qr.add_data(url)
    qr.make()
    img = qr.make_image(fill_color="#16203f", back_color="#ffffff")
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    logo = ASSET_DIR / "logo-mark.svg"
    name = series[0].lower() + series[1:]
    i = name.find(" ") + 1
    name = name[:i] + name[i].upper() + name[i + 1:]
    return _template_qr().substitute(
        font_regular=fonts["regular"],
        font_medium=fonts["medium"],
        bg=bg,
        theme_css=_LIGHT_CSS_QR if _lum(bg) > _LIGHT_BG_MIN else "",
        sentence=html.escape(
            f"Retrouvez {name} à venir "
            "et le Mag des Champs Libres en scannant le QR code"),
        qr_data="data:image/png;base64," + base64.b64encode(
            buf.getvalue()).decode(),
        arrow_data="data:image/png;base64," + base64.b64encode(
            (ASSET_DIR / "qr_arrow.png").read_bytes()).decode(),
        logo_mark=logo.read_text("utf-8") if logo.exists() else "",
    )


def today_stem(data):
    """Nom de fichier de la diapo du jour — même convention que le
    diaporama (slide-AAAA-MM-JJ-HHhMM-slug) : l'ordre alphabétique
    suit la chronologie, régénérer le même événement écrase le même
    fichier. Sans date connue (saisie hors liste) : préfixe zz."""
    from .slide import slide_name
    ev = {"title": data.get("title") or "",
          "specs": {"Date": data.get("date") or ""}}
    return slide_name(ev, 1)


def write_today(data, out_dir=None):
    """Écrit today/html/<stem>.html (+ <stem>-qr.html si l'événement
    appartient à une série) et renvoie le stem. Plusieurs diapos du
    jour coexistent dans today/ — le dossier poussé vers les partages
    sert de source « dossier d'images » à OBS."""
    out = Path(out_dir) if out_dir else OUT_DIR
    d = out / "today"
    hd = d / "html"
    hd.mkdir(parents=True, exist_ok=True)
    stem = today_stem(data)
    series = (data.get("series") or "").strip()
    bg = data.get("bg") or ("#16203f" if series else "#141414")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", bg):
        # le fond vient du POST et atterrit dans le CSS des deux
        # templates — hex strict ou repli (même règle que today_html)
        bg = "#16203f" if series else "#141414"
    fonts = ensure_fonts()
    atomic_write(hd / f"{stem}.html", today_html(data, fonts))
    if series:
        from .settings import load_settings
        smap = (load_settings() or {}).get("series_map", "")
        atomic_write(hd / f"{stem}-qr.html",
                     qr_html(series, bg, fonts, smap))
    else:
        # pas de série : pas de slide QR pour cette diapo — on supprime
        # un éventuel compagnon laissé par une génération précédente
        for p in (hd / f"{stem}-qr.html", d / f"{stem}-qr.png"):
            if p.exists():
                p.unlink()
    return stem


def list_today(out_dir=None):
    """Diapos du jour présentes : stems des *.png hors compagnons -qr
    (le QR se rejoint via le sélecteur de l'éditeur) + has_qr + mtime
    (la galerie cache-buste les vignettes)."""
    out = Path(out_dir) if out_dir else OUT_DIR
    d = out / "today"
    if not d.is_dir():
        return []
    return [
        {"stem": p.stem, "mtime": int(p.stat().st_mtime),
         "has_qr": (d / "html" / f"{p.stem}-qr.html").is_file()}
        for p in sorted(d.glob("*.png"))
        if not p.stem.endswith("-qr")
    ]


def delete_today(stem, out_dir=None):
    """Supprime la diapo du jour <stem> (html/<stem>.html + <stem>.png)
    et son compagnon -qr (ou sa diapo si le stem est un -qr) ; le
    manifeste réécrit propage le retrait. Les emplacements plats
    d'avant migration sont couverts aussi. Renvoie le nombre de
    fichiers supprimés."""
    out = Path(out_dir) if out_dir else OUT_DIR
    d = out / "today"
    # compagnon -qr moderne ; le couple index/qr historique garde
    # son nommage court
    stems = {stem, stem.removesuffix("-qr"), stem + "-qr"}
    if stem == "index":
        stems.add("qr")
    removed = 0
    for s in stems:
        for p in (d / "html" / f"{s}.html", d / f"{s}.html",
                  d / f"{s}.png"):
            if p.exists():
                p.unlink()
                removed += 1
    if removed:
        write_manifest(d)
    return removed


def render_today_png(size, out_dir=None, stems=None):
    """Rend today/html/<stem>.html → today/<stem>.png, compagnon -qr
    inclus. stems=None → tous les .html du dossier. Le PNG existant
    est conservé si le screenshot échoue : mieux vaut une image
    périmée sur les écrans qu'aucune image. Le manifeste est réécrit
    après le rendu."""
    from .slide import render_all

    out = Path(out_dir) if out_dir else OUT_DIR
    d = out / "today"
    hd = d / "html"
    if stems is None:
        stems = [p.stem for p in hd.glob("*.html")]
    jobs, wanted, seen = [], [], set()
    for s in stems:
        s = s.removesuffix("-qr")  # un compagnon seul rend la paire
        for st in (s, s + "-qr"):
            if st in seen:
                continue
            seen.add(st)
            src, png = hd / f"{st}.html", d / f"{st}.png"
            if src.exists():
                jobs.append((src, png))
                wanted.append(png)
    done = set(render_all(jobs, size=size)) if jobs else set()
    write_manifest(d)
    missing = [p.name for p in wanted
               if p not in done or not p.exists()]
    if missing:
        raise RuntimeError(
            "rendu de la diapo du jour impossible : " + ", ".join(missing))
    # manifeste du jeu — les synchros le poussent en dernier comme
    # marqueur d'intégrité, comme pour le diaporama principal
    write_manifest(out / "today")
    return wanted[0] if wanted else None
