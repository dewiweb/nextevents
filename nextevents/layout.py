"""Topologie du dossier de sortie : où vivent les PNG, le HTML source
et les manifestes d'intégrité — partagée par la génération, l'API
(ajout/retrait de diapos) et les synchros."""

from pathlib import Path

from .settings import atomic_write


def render_sets(cfg, out):
    """Jeux de diapos à produire : [(orientation, dossier PNG)].

    Paysage dans events/, portrait dans portrait/ ; today/ (diapos du
    jour) n'en fait pas partie — write_today la gère à part. Chaque
    dossier de jeu a la même architecture : PNG à sa base,
    manifest.txt, et les sources HTML dans son sous-dossier html/."""
    out = Path(out)
    sets = []
    if cfg is None or cfg.get("gen_landscape", 1):
        sets.append(("landscape", out / "events"))
    if cfg and cfg.get("gen_portrait"):
        sets.append(("portrait", out / "portrait"))
    return sets


def migrate_out(out):
    """Rebascule un dossier généré à l'ancienne topologie (diaporama
    paysage à la racine, HTML de today/ à plat) vers la structure
    cloisonnée : le diaporama d'événements rejoint events/ (html/ et
    manifest.txt suivent), les HTML de today/ rejoignent today/html/.
    Idempotente — no-op sur une arborescence déjà nouvelle."""
    out = Path(out)
    if not out.is_dir():
        return
    ev = out / "events"
    for p in out.glob("*.png"):
        ev.mkdir(exist_ok=True)
        p.replace(ev / p.name)
    h = out / "html"
    if h.is_dir():
        (ev / "html").mkdir(parents=True, exist_ok=True)
        for p in h.glob("*.html"):
            p.replace(ev / "html" / p.name)
        try:
            h.rmdir()
        except OSError:
            pass   # d'autres fichiers y traînent : le dossier reste
    m = out / "manifest.txt"
    if m.is_file():
        ev.mkdir(exist_ok=True)
        m.replace(ev / m.name)
    t = out / "today"
    if t.is_dir():
        for p in t.glob("*.html"):
            (t / "html").mkdir(exist_ok=True)
            p.replace(t / "html" / p.name)


def write_manifest(dest):
    """manifest.txt = noms des PNG du jeu, un par ligne (vide si aucun).

    Écrit en dernier à la génération et poussé en dernier par les
    synchros : sa présence à distance marque un jeu intègre — les
    fichiers manquants ou en trop sont signalés à la vérification.
    Un manifeste vide propage un retrait (diapo du jour supprimée)."""
    dest = Path(dest)
    pngs = sorted(dest.glob("*.png"))
    atomic_write(
        dest / "manifest.txt",
        "\n".join(p.name for p in pngs) + ("\n" if pngs else ""),
    )
