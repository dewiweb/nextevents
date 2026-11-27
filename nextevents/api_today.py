"""Blueprint « diapo du jour » : API /api/today/* et serving /today/*.

today/ contient des diapos nommées par événement (slide-*.html/.png,
comme le diaporama) qui coexistent — le dossier, poussé tel quel vers
les partages, sert de source « dossier d'images » à OBS (l'ordre
alphabétique des noms suit la chronologie)."""

import html
import re
from html.parser import HTMLParser
from pathlib import Path

from flask import Blueprint, jsonify, request, send_from_directory

from . import slide as _slide
from .layout import write_manifest
from .settings import atomic_write, load_settings, resolve_out_dir
from .webutil import events_meta

bp = Blueprint("today", __name__)


def _today_data(body):
    """Champs du formulaire webui → données de la diapo du jour."""
    data = {
        "title": str(body.get("title") or "").strip(),
        "subtitle": str(body.get("subtitle") or "").strip(),
        "tag": str(body.get("tag") or "").strip(),
        "color": body.get("color") or None,
        "bg": str(body.get("bg") or "").strip(),
        "speakers": [
            {
                "name": str(s.get("name") or "").strip(),
                "quality": str(s.get("quality") or "").strip(),
            }
            for s in body.get("speakers") or []
            if isinstance(s, dict) and s.get("name")
        ],
        "moderator": str(body.get("moderator") or "").strip(),
        "note": str(body.get("note") or "").strip(),
        "access": str(body.get("access") or "").strip(),
        "series": str(body.get("series") or "").strip(),
        # spec Date de l'événement (ex. « 05/12/26 · 19h30 ») —
        # base du nommage slide-* ; vide pour une saisie hors liste
        "date": str(body.get("date") or "").strip(),
    }
    # libellé canonique + logo éventuel de la série (réglage
    # « slug = Libellé | logo.png ») — le logo remplace le rond de
    # série sur la diapo
    series = data["series"]
    if series:
        from .scrape import series_brand
        smap = (load_settings() or {}).get("series_map", "")
        label, logo = series_brand(smap, series)
        data["series"] = label or series
        if logo:
            data["series_logo"] = logo
    return data


_STEM_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,120}")


def _stem_ok(stem):
    """Nom de fichier de diapo du jour : minuscules/chiffres/tirets —
    jamais de chemin (ni « index »/« qr » historiques exclus)."""
    return bool(stem) and bool(_STEM_RE.fullmatch(stem))


def _today_file():
    """<stem>.html demandé par ?f= (« index »/« qr » historiques ou
    slide-*) — None si le nom n'est pas un simple stem."""
    f = request.args.get("f") or "index"
    return f + ".html" if _stem_ok(f) else None


# ——— assainissement du HTML soumis par l'éditeur WYSIWYG ———
# Le fichier retouché est rendu par Playwright (JS actif) puis servi
# aux players/OBS sans sandbox : un collage depuis le web ne doit pas
# y injecter scripts, embarqués ni références distantes.
# éléments supprimés avec leur contenu — rien de légitime dans une
# diapo n'en a besoin
_DROP_TAGS = {
    "script", "iframe", "object", "embed", "form", "input", "button",
    "textarea", "select", "option", "optgroup", "audio", "video",
    "canvas", "link", "base", "frame", "frameset", "applet",
    "marquee", "noscript", "template", "portal", "dialog",
}
# conservés uniquement dans <head> — un <style> collé en fin de body
# recouvrirait la charte par la cascade
_HEAD_ONLY_TAGS = {"style", "meta", "title"}
# attributs désignant une ressource : seuls data: (fontes/images
# embarquées) et # (ancres, <use>) sont acceptés — le reste devient
# une requête sortante depuis le player, voire javascript:
_URI_ATTRS = {
    "src", "href", "xlink:href", "srcset", "poster", "background",
    "action", "formaction",
}
# éléments vides : sérialisés sans balise fermante
_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img",
              "input", "link", "meta", "source", "track", "wbr"}
_URL_CSS_RE = re.compile(r"url\s*\(\s*['\"]?([^)'\"]*)")
_CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
_CSS_IMPORT_RE = re.compile(r"@import\b[^;}]*;?", re.I)
_BAD_CSS_RE = re.compile(
    r"expression\s*\(|javascript\s*:|-moz-binding|behavior\s*:|@import",
    re.I)
_SVG_RE = re.compile(r"<svg\b.*?</svg\s*>", re.I | re.S)
_SVG_BAD_RE = re.compile(
    r"<(script|a|foreignobject)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_SVG_ON_RE = re.compile(r"\s+on\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)",
                        re.I)
_SVG_HREF_RE = re.compile(r"\s+(?:xlink:)?href\s*=\s*(['\"])(.*?)\1",
                          re.I | re.S)
_SVG_SLOT_RE = re.compile("\x00svg(\\d+)\x00")


def _css_clean(css):
    """Contenu d'un <style> conservé : les fontes/images sont en
    data: — tout autre url() devient une data URI vide, @import et
    les tokens actifs (expression, javascript:, -moz-binding,
    behavior) sont retirés."""
    css = _CSS_IMPORT_RE.sub("", css)
    css = _CSS_URL_RE.sub(
        lambda m: m.group(0)
        if m.group(2).strip().lower().startswith("data:")
        else "url(data:,)", css)
    return _BAD_CSS_RE.sub("", css)


def _svg_clean(svg):
    """SVG inline (logos) extrait avant parsing — html.parser
    casse les attributs camelCase (viewBox). Nettoyage minimal :
    handlers on*, éléments actifs (script/a/foreignObject), href
    non-#/data:."""
    s = _SVG_ON_RE.sub("", svg)
    s = _SVG_BAD_RE.sub("", s)
    return _SVG_HREF_RE.sub(
        lambda m: m.group(0)
        if m.group(2).lstrip().lower().startswith(("#", "data:"))
        else "", s)


class _SlideSanitizer(HTMLParser):
    """Resérialise le HTML en ne gardant que la structure attendue
    d'une diapo : les balises non listées passent (sans leurs
    attributs dangereux), les dangereuses partent avec leur contenu."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self._drop = None   # balise supprimée en cours (imbrication)
        self._depth = 0
        self._head = 0
        self._style = 0

    @staticmethod
    def _attr(name, val):
        n = name.lower()
        if n.startswith("on"):
            return None
        if val is None:
            return name
        v = val.strip()
        if n in _URI_ATTRS and not v.lower().startswith(("data:", "#")):
            return None
        if n == "style" and (
                _BAD_CSS_RE.search(v)
                or any(not u.strip().lower().startswith("data:")
                       for u in _URL_CSS_RE.findall(v))):
            return None
        return f'{name}="{html.escape(v, quote=True)}"'

    def handle_decl(self, decl):
        self.out.append("<!" + decl + ">")

    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._tag(tag, attrs, True)

    def _tag(self, tag, attrs, selfclose):
        if self._drop:
            if tag == self._drop and not selfclose:
                self._depth += 1
            return
        if tag in _DROP_TAGS or (tag in _HEAD_ONLY_TAGS and not self._head):
            if not selfclose:
                self._drop, self._depth = tag, 1
            return
        if tag == "head":
            self._head += 1
        if tag == "style":
            self._style += 1
        self.out.append("<" + tag)
        for name, val in attrs:
            a = self._attr(name, val)
            if a:
                self.out.append(" " + a)
        self.out.append(">")
        if selfclose and tag not in _VOID_TAGS:
            self.out.append("</" + tag + ">")

    def handle_endtag(self, tag):
        if self._drop:
            if tag == self._drop:
                self._depth -= 1
                if not self._depth:
                    self._drop = None
            return
        if tag == "head":
            self._head -= 1
        if tag == "style":
            self._style -= 1
        if tag not in _VOID_TAGS:
            self.out.append("</" + tag + ">")

    def handle_data(self, data):
        if not self._drop:
            # contenu des <style> conservés : même règle que les
            # attributs — pas de référence distante ni de css actif
            if self._style:
                data = _css_clean(data)
            self.out.append(html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self._drop:
            self.out.append("&" + name + ";")

    def handle_charref(self, name):
        if not self._drop:
            self.out.append("&#" + name + ";")


def sanitize_slide_html(h):
    """HTML retouché → HTML sûr d'être écrit/rendu/poussé.
    Lève ValueError si la charpente de la diapo n'y est plus."""
    svgs = []

    def _stash(m):
        svgs.append(_svg_clean(m.group(0)))
        return f"\x00svg{len(svgs) - 1}\x00"

    p = _SlideSanitizer()
    p.feed(_SVG_RE.sub(_stash, h))
    p.close()
    out = _SVG_SLOT_RE.sub(
        lambda m: svgs[int(m.group(1))], "".join(p.out))
    # la carte et au moins une zone éditable doivent avoir survécu —
    # sinon la diapo affichée serait vide
    if 'class="card' not in out or "data-ed" not in out:
        raise ValueError("structure de la diapo absente")
    return out


@bp.get("/api/today/events")
def api_today_events():
    return jsonify([
        {
            "i": i, "title": e["title"], "tag": e.get("tag"),
            "date": e.get("specs", {}).get("Date", ""),
            "lieu": e.get("specs", {}).get("Lieu", ""),
            "color": e.get("color"),
            "series": e.get("series", ""),
        }
        for i, e in enumerate(events_meta())
    ])


@bp.get("/api/today/event/<int:i>")
def api_today_event(i):
    evs = events_meta()
    if not 0 <= i < len(evs):
        return jsonify(ok=False, error="index invalide"), 404
    e = evs[i]
    return jsonify(
        title=e["title"], tag=e.get("tag"), color=e.get("color"),
        specs=e.get("specs", {}), desc=e.get("desc", ""),
        desc_long=e.get("desc_long", ""),
        speakers=e.get("speakers", []), moderator=e.get("moderator", ""),
        note=e.get("note", ""),
        audience=e.get("audience", ""), access=e.get("access", ""),
        access_venue=e.get("access_venue", []),
        series=e.get("series", ""),
    )


@bp.get("/api/today/files")
def api_today_files():
    """Diapos du jour présentes dans today/ — galerie de la webui."""
    from .today import list_today
    return jsonify(files=list_today())


@bp.post("/api/today")
def api_today():
    """Génère la diapo du jour nommée d'après l'événement
    (today/<stem>.html|.png, + compagnon -qr pour une série) puis
    pousse vers les destinations configurées — sans écraser les
    autres diapos du jour déjà préparées."""
    from .sync import push_all
    from .today import render_today_png, write_today

    body = request.get_json(force=True, silent=True) or {}
    data = _today_data(body)
    if not data["title"]:
        return jsonify(ok=False, errors=["titre vide"]), 400
    cfg = load_settings()
    out = resolve_out_dir(cfg)
    stem = write_today(data, out)
    errors = []
    try:  # PNG à la même résolution que les autres diapos
        render_today_png(_slide.SIZES.get(
            cfg.get("resolution"), _slide.DEFAULT_SIZE), out, [stem])
    except Exception as e:
        errors.append(f"PNG : {e}")
    errors += push_all(out, cfg)
    return jsonify(ok=not errors, errors=errors, stem=stem,
                   file=f"today/html/{stem}.html")


@bp.post("/api/today/preview")
def api_today_preview():
    """HTML prévisualisé de la diapo du jour — n'écrit rien, ne rend
    pas de PNG, ne pousse rien. Live-preview de la webui."""
    from .media import ensure_fonts
    from .today import today_html

    body = request.get_json(force=True, silent=True) or {}
    data = _today_data(body)
    try:
        return jsonify(ok=True, html=today_html(data, ensure_fonts()))
    except Exception as e:
        return jsonify(ok=False, errors=[str(e)])


def _resync(s):
    """Reproduit la suppression/modification sur les destinations
    actives — les synchros suppriment les extras distants."""
    from .sync import push_all
    for e in push_all(resolve_out_dir(s), s):
        print(f"  ! resynchro : {e}")


def _bg_resync(s):
    import threading
    threading.Thread(target=_resync, args=(s,), daemon=True).start()


@bp.delete("/api/today/<stem>")
def api_today_delete_stem(stem):
    """Supprime une diapo du jour nommée (son compagnon -qr aussi) —
    local puis partages à la synchro."""
    from .today import delete_today
    if not _stem_ok(stem):
        return jsonify(ok=False, error="nom invalide"), 400
    if not delete_today(stem, resolve_out_dir()):
        return jsonify(ok=False, error="diapo introuvable"), 404
    _bg_resync(load_settings())
    return jsonify(ok=True)


@bp.post("/api/today/<stem>/regen")
def api_today_regen(stem):
    """Re-rend le PNG d'une diapo du jour depuis son HTML existant
    (compagnon -qr inclus si présent), puis resynchronise."""
    from .today import render_today_png
    if not _stem_ok(stem):
        return jsonify(ok=False, error="nom invalide"), 400
    out = resolve_out_dir()
    if not (out / "today" / "html" / f"{stem}.html").exists():
        return jsonify(ok=False, error="html introuvable"), 404
    s = load_settings()
    try:
        render_today_png(_slide.SIZES.get(
            s.get("resolution"), _slide.DEFAULT_SIZE), out, [stem])
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500
    _bg_resync(s)
    return jsonify(ok=True)


@bp.delete("/api/today")
def api_today_delete():
    """Retire toutes les diapos du jour : today/ vidé en local puis
    resynchro — les synchros suppriment les extras distants (le
    dossier vide et le manifeste vide restent, pour que le retrait
    se propage)."""
    out = resolve_out_dir()
    d = out / "today"
    if not d.is_dir():
        return jsonify(ok=False, error="rien à retirer"), 404
    for p in d.rglob("*"):
        if p.is_file():
            p.unlink()
    write_manifest(d)   # manifeste vide : le retrait se propage
    _bg_resync(load_settings())
    return jsonify(ok=True)


@bp.get("/api/today/html")
def api_today_html():
    """HTML actuel de la diapo du jour demandée (?f=<stem>) — chargé
    par l'éditeur de la webui (mode source)."""
    fname = _today_file()
    if fname is None:
        return jsonify(ok=False, error="fichier invalide"), 400
    p = resolve_out_dir() / "today" / "html" / fname
    if not p.exists():
        return jsonify(ok=False, error="diapo pas encore générée"), 404
    return jsonify(ok=True, html=p.read_text("utf-8"))


@bp.post("/api/today/html")
def api_today_html_save():
    """Écrit un HTML retouché dans l'éditeur WYSIWYG (après
    assainissement allowlist : pas de script/embarqué ni de référence
    distante, structure de diapo requise), re-rend le PNG et pousse
    vers les destinations configurées — mêmes effets que POST
    /api/today, sans passer par les champs du formulaire."""
    from .sync import push_all
    from .today import render_today_png

    body = request.get_json(force=True, silent=True) or {}
    h = body.get("html") or ""
    if "<html" not in h or "</html>" not in h:
        return jsonify(ok=False, errors=["HTML invalide"]), 400
    # les fontes base64 embarquées font ~500 ko — cap large au-delà
    if len(h) > 8 * 1024 * 1024:
        return jsonify(ok=False, errors=["HTML trop volumineux"]), 413
    try:
        h = sanitize_slide_html(h)
    except ValueError as e:
        return jsonify(ok=False, errors=[str(e)]), 400
    cfg = load_settings()
    out = resolve_out_dir(cfg)
    d = out / "today" / "html"
    fname = _today_file()
    if fname is None:
        return jsonify(ok=False, errors=["fichier invalide"]), 400
    if not (d / fname).exists():
        return jsonify(
            ok=False,
            errors=["générer d'abord la diapo depuis les champs"]), 400
    atomic_write(d / fname, h)
    errors = []
    try:
        render_today_png(_slide.SIZES.get(
            cfg.get("resolution"), _slide.DEFAULT_SIZE), out,
            [fname.removesuffix(".html")])
    except Exception as e:
        errors.append(f"PNG : {e}")
    errors += push_all(out, cfg)
    return jsonify(ok=not errors, errors=errors,
                   file="today/html/" + fname)


@bp.get("/today/")
@bp.get("/today/index.html")
def today_page():
    return send_from_directory(
        resolve_out_dir() / "today" / "html", "index.html")


@bp.get("/today/<path:f>")
def today_file(f):
    """Diapos du jour nommées (today/html/slide-*.html, compagnons
    -qr) — les aperçus de l'éditeur et de la galerie y accèdent."""
    if Path(f).name != f or not f.endswith(".html"):
        return "introuvable", 404
    return send_from_directory(resolve_out_dir() / "today" / "html", f)
