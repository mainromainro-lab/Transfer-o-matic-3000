"""TRANSFER-O-MATIC 3000 · ce qui est propre au Mac (volumes, éjection, veille, taille d'écran)
© 2026 Romain (KRIV). Tous droits réservés. Reproduction et diffusion interdites sans accord écrit.

Chargé seulement sous macOS : la version Windows n'utilise rien d'ici."""
import os, plistlib, socket, subprocess

VOLUMES = "/Volumes"
REFUS = "accès refusé · Réglages Système › Confidentialité et sécurité › Fichiers et dossiers, puis Actualiser"
_infos = {}   # volume monté -> réponse de diskutil (lue une seule fois par branchement)


def _diskutil(path):
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", path], capture_output=True, timeout=20)
        return plistlib.loads(r.stdout) if r.returncode == 0 else {}
    except Exception:
        return {}


def list_volumes():
    """Volumes amovibles (cartes, unités DJI, caméras) + tout volume qui contient un dossier DCIM.
    Même règle que sous Windows. Les disques réseau sont ignorés."""
    out, vus = [], set()
    try:
        noms = sorted(os.listdir(VOLUMES))
    except OSError:
        return out
    for nom in noms:
        root = os.path.join(VOLUMES, nom)
        if nom.startswith(".") or os.path.islink(root) or not os.path.ismount(root):   # lien = disque système
            continue
        cle = (root, os.stat(root).st_dev)
        vus.add(cle)
        info = _infos.get(cle)
        if not info:
            info = _infos[cle] = _diskutil(root)
        if not info:
            continue
        dcim = os.path.isdir(os.path.join(root, "DCIM"))
        amovible = bool(info.get("RemovableMedia")) and info.get("BusProtocol") != "Disk Image"
        if not dcim and not amovible:
            continue
        # Deux unités DJI montent des volumes de même nom : c'est l'identifiant du volume qui les distingue.
        label = info.get("VolumeName") or nom
        serial = info.get("VolumeUUID") or f"{label}-{info.get('TotalSize', 0)}"
        n = sum(1 for d in out if d["serial"].split("#")[0] == serial)
        out.append({"root": root, "letter": "", "label": label, "serial": serial + (f"#{n + 1}" if n else ""),
                    "removable": amovible, "dcim": dcim})
    for cle in [k for k in _infos if k not in vus]:
        _infos.pop(cle)
    return out


def check_access(root):
    """macOS demande l'autorisation de lire un disque amovible. Refusée, la carte aurait l'air vide : on le dit."""
    try:
        os.listdir(root)
    except PermissionError:
        raise PermissionError(REFUS)


def eject(root):
    """Éjecte proprement un volume monté, comme le Finder. Renvoie (ok, message)."""
    root = os.path.normpath(root)
    if os.path.dirname(root) != VOLUMES or not os.path.ismount(root):
        return False, "ce n'est pas une carte branchée"
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "eject", root], capture_output=True, timeout=60)
    except Exception as e:
        return False, str(e)[:120]
    return r.returncode == 0, (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip()[:120]


def awake(fn):
    """Pendant une copie : pas de mise en veille du Mac, ni de ralentissement si la fenêtre est cachée (App Nap)."""
    def go():
        info = act = None
        try:
            from Foundation import NSProcessInfo
            info = NSProcessInfo.processInfo()
            act = info.beginActivityWithOptions_reason_(0x00FFFFFF, "Copie des rushs")   # NSActivityUserInitiated
        except Exception:
            pass
        try:
            fn()
        finally:
            if act is not None:
                info.endActivity_(act)
    return go


def clean_junk(folder):
    """Retire du dépôt les fichiers que macOS y sème tout seul (.DS_Store, ._xxx), pour qu'il puisse se vider."""
    for dirpath, _, names in os.walk(folder):
        for n in names:
            if n == ".DS_Store" or n.startswith("._"):
                try:
                    os.remove(os.path.join(dirpath, n))
                except OSError:
                    pass


def screen_room():
    """Place réellement libre à l'écran (sans la barre des menus ni le Dock), en points."""
    from AppKit import NSScreen
    f = NSScreen.mainScreen().visibleFrame()
    return f.size.width, f.size.height


def title_height():
    """Hauteur de la barre de titre, comprise dans la taille de fenêtre sous macOS (elle change selon la version)."""
    from AppKit import NSWindow, NSMakeRect
    r = NSWindow.frameRectForContentRect_styleMask_(NSMakeRect(0, 0, 100, 100), 1 | 2 | 4)   # titre, fermer, réduire
    return int(r.size.height - 100)


def no_lan_lookup():
    """L'interface est servie en interne (127.0.0.1). Au démarrage, Python cherche le nom de cette adresse sur le
    réseau : macOS affiche alors une demande d'accès au réseau local et la fenêtre reste vide. On évite la recherche."""
    d_origine = socket.getfqdn
    socket.getfqdn = lambda name="": "localhost" if name in ("127.0.0.1", "::1", "localhost") else d_origine(name)
