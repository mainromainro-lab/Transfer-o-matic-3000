"""TRANSFER-O-MATIC 3000 · moteur
© 2026 Romain (KRIV). Tous droits réservés. Reproduction et diffusion interdites sans accord écrit.

Règle d'or de la bêta : on COPIE seulement depuis les cartes. Rien n'est jamais déplacé ni effacé
sur une carte ou une source. Chaque copie est relue et comparée à l'original.
0.7 : chaque carte est d'abord DÉPOSÉE (copie vérifiée) dans un dossier tampon sur le disque des rushs,
puis le rangement DÉPLACE les fichiers du dépôt vers leurs dossiers (même disque : instantané).
"""
import os, sys, json, time, hashlib, shutil, subprocess, threading, re, base64, uuid
from datetime import datetime, timedelta, timezone
import appareil

MAC = sys.platform == "darwin"
if MAC:
    import macos

APP_NAME = "TransferOMatic"
VERSION = "0.7.10-beta"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".mts", ".insv", ".360"}
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".dng", ".heic", ".insp", ".raw"}
SIDE_EXT = {".lrf", ".lrv", ".thm", ".srt", ".osd", ".log", ".txt", ".bin"}
VTX = {
    "O3": ("DJI O3 Air Unit", "interne + carte SD"),
    "O4": ("DJI O4 Air Unit", "interne seulement"),
    "O4P": ("DJI O4 Air Unit Pro", "interne + carte SD"),
    "WS": ("Walksnail", "carte SD"),
    "HDZ": ("HDZero", "enregistreur à part"),
    "X": ("Autre", "à préciser"),
}
DEFAULT_CATS = [("Onboard", "ONBOARD"), ("Stick cam", "STICKCAM"), ("Face cam", "FACECAM"), ("B-roll", "BROLL")]
CHUNK = 8 * 1024 * 1024


# ---------------------------------------------------------------- chemins & outils
def app_dir():
    base = os.path.expanduser("~/Library/Application Support") if MAC else \
        os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def cache_dir():
    base = os.path.expanduser("~/Library/Caches") if MAC else \
        os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    d = os.path.join(base, APP_NAME, "vignettes")
    os.makedirs(d, exist_ok=True)
    return d


def resource(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def tool(name):
    """ffmpeg / ffprobe : d'abord ceux livrés avec l'appli, sinon ceux du système."""
    exe = name + (".exe" if os.name == "nt" else "")
    for p in (resource("bin", exe), resource(exe)):
        if os.path.isfile(p):
            return p
    return shutil.which(name)


NOWIN = 0x08000000 if os.name == "nt" else 0  # pas de fenêtre console


def run(cmd, timeout=60):
    return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NOWIN)


def clean(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(s or "")).strip()
    return re.sub(r"\s+", " ", s)


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- réglages
class Config:
    def __init__(self):
        self.path = os.path.join(app_dir(), "reglages.json")
        self.data = read_json(self.path, {})
        d = self.data
        d.setdefault("root", "")
        d.setdefault("frames", [])          # [{name, folder, vtx, serial, chassis, forme, cam, cam_serial}]
        d.setdefault("cams", {"action": True, "tel": True, "dvr": False, "autre": False})
        d.setdefault("spots", [])           # [{name, n}]
        d.setdefault("categories", [{"label": l, "tag": t} for l, t in DEFAULT_CATS])
        d.setdefault("time_mode", "auto")   # auto | meta | local | file
        d.setdefault("ui_scale", 1.2)        # taille de la fenêtre (1 = 1280×760)
        d.setdefault("beta_ok", "")         # version pour laquelle l'avertissement de test a été accepté
        d.setdefault("layout", "plat")       # plat : tout dans le dossier du jour ; categories : sous-dossiers
        d.setdefault("cam_mount", "")       # frame qui porte l'action cam (dernier choix)
        d.setdefault("volume_frames", {})   # numéro de volume -> frame
        d.setdefault("onboarded", False)
        d.setdefault("units", {})           # n° de série vus -> {device, label, last} (pour les proposer dans Matériel)

    def save(self):
        write_json(self.path, self.data)

    def use_spot(self, name):
        name = clean(name).upper()
        if not name:
            return
        for s in self.data["spots"]:
            if s["name"] == name:
                s["n"] = s.get("n", 0) + 1
                break
        else:
            self.data["spots"].append({"name": name, "n": 1})
        self.data["spots"].sort(key=lambda s: -s.get("n", 0))


# ---------------------------------------------------------------- index des fichiers déjà importés
class Index:
    def __init__(self):
        self.path = os.path.join(app_dir(), "deja_importes.json")
        self.data = read_json(self.path, {})
        self.lock = threading.Lock()

    @staticmethod
    def key(name, size, mtime):
        return f"{name.upper()}|{size}|{int(mtime)}"

    def find(self, key):
        e = self.data.get(key)
        if e and os.path.isfile(e.get("dest", "")):
            return e
        return None

    def add(self, key, entry):
        with self.lock:
            self.data[key] = entry
            write_json(self.path, self.data)

    def flights(self, days=None):
        """Vols FPV déjà importés (fichier encore présent sur le disque), avec leur heure, frame, n° de vol et dossier."""
        out = []
        for k, e in list(self.data.items()):
            if not (e.get("role") == "fpv" or e.get("flight")) or not e.get("vol") or not e.get("start"):
                continue
            if days is not None and e.get("day") not in days:
                continue
            if os.path.isfile(e.get("dest", "")):
                out.append(dict(e, key=k))
        return out


# ---------------------------------------------------------------- historique
class History:
    def __init__(self):
        self.path = os.path.join(app_dir(), "historique.json")
        self.items = read_json(self.path, [])

    def add(self, item):
        self.items.insert(0, item)
        write_json(self.path, self.items)


# ---------------------------------------------------------------- détection des sources
def list_drives():
    """Lecteurs amovibles + tout lecteur (hors système) qui contient un dossier DCIM."""
    out = []
    if os.name == "nt":
        import ctypes, string
        k = ctypes.windll.kernel32
        mask = k.GetLogicalDrives()
        sysdrive = (os.environ.get("SystemDrive") or "C:").upper()
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << i):
                continue
            root = f"{letter}:\\"
            if root[:2].upper() == sysdrive:
                continue
            dtype = k.GetDriveTypeW(ctypes.c_wchar_p(root))
            if dtype not in (2, 3):  # 2 amovible, 3 fixe
                continue
            label = ctypes.create_unicode_buffer(261)
            fs = ctypes.create_unicode_buffer(261)
            serial = ctypes.c_uint32()
            ok = k.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 261, ctypes.byref(serial), None, None, fs, 261)
            if not ok:
                continue
            has_dcim = os.path.isdir(os.path.join(root, "DCIM"))
            if dtype == 3 and not has_dcim:
                continue
            out.append({"root": root, "letter": letter + ":", "label": label.value or "Sans nom",
                        "serial": f"{serial.value:08X}", "removable": dtype == 2, "dcim": has_dcim})
    elif MAC:
        out = macos.list_volumes()
    else:  # Linux : volumes montés
        for base in ("/media", "/run/media"):
            if not os.path.isdir(base):
                continue
            for dirpath, dirs, _ in os.walk(base):
                depth = dirpath[len(base):].count(os.sep)
                if depth >= 2:
                    dirs[:] = []
                    continue
                if "DCIM" in dirs:
                    out.append({"root": dirpath, "letter": "", "label": os.path.basename(dirpath),
                                "serial": os.path.basename(dirpath), "removable": True, "dcim": True})
                    dirs[:] = []
    return out


def guess_kind(label):
    l = (label or "").lower()
    if "internalstorage" in l.replace(" ", "") or "internal" in l:
        return "interne"
    if "sd_card" in l or l.startswith("sd"):
        return "carte"
    return "carte"


# ---------------------------------------------------------------- lecture des fichiers
def probe(path):
    exe = tool("ffprobe")
    if not exe:
        return {}
    try:
        r = run([exe, "-v", "quiet", "-print_format", "json", "-show_entries",
                 "format=duration:format_tags=creation_time:stream_tags=creation_time", path], timeout=30)
        j = json.loads(r.stdout or b"{}")
    except Exception:
        return {}
    fmt = j.get("format", {})
    ct = (fmt.get("tags") or {}).get("creation_time")
    if not ct:
        for s in j.get("streams", []):
            ct = (s.get("tags") or {}).get("creation_time")
            if ct:
                break
    try:
        dur = float(fmt.get("duration") or 0)
    except ValueError:
        dur = 0.0
    return {"creation": ct, "duration": dur}


def parse_ct(ct):
    if not ct:
        return None
    try:
        s = ct.replace("Z", "+00:00")
        if "." in s:
            head, tail = s.split(".", 1)
            tz = ""
            for sign in "+-":
                if sign in tail:
                    tz = sign + tail.split(sign, 1)[1]
            s = head + tz
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


# appareils DJI : ils écrivent l'heure LOCALE dans les métadonnées MP4 en la marquant UTC
DJI_LOCAL_TIME = ("O3", "O4", "O4P")
# Osmo Action : heure UTC vraie (montre réglée sur le fuseau), convertie en heure locale
DJI_TRUE_UTC = ("OA6", "OA")


# heure de début écrite dans le nom par l'appareil (heure LOCALE) :
# DJI_20261212162607_0001_D (O4, O4 Pro, Osmo), VID20261024155512 / VID_20261024_155512 / PXL_… / IMG_… (téléphones)
_NAME_TIME = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?!\d)")


def name_time(name):
    """Heure locale de début lue dans le nom du fichier, ou None."""
    mt = _NAME_TIME.search(os.path.splitext(name or "")[0])
    if not mt:
        return None
    try:
        return datetime(*(int(x) for x in mt.groups()))
    except ValueError:
        return None


def start_time(meta, mtime, duration, mode, device="", name=""):
    """Heure locale de DÉBUT du clip, sans réglage, quel que soit l'appareil.
    Constaté sur de vrais rushs (O3, O4, O4 Pro, Osmo Action 6, téléphones, été et hiver) :
    - l'heure dans le nom (DJI_…, VID…) est l'heure locale de début, toujours juste ;
    - O3 / O4 / O4 Pro écrivent l'heure LOCALE marquée UTC dans la vidéo ; la date de leurs fichiers est
      souvent fausse d'1 à 2 h ;
    - Osmo Action et caméras « normales » écrivent la vraie heure UTC ;
    - certains téléphones écrivent l'heure de FIN dans la vidéo.
    auto : nom (s'il est cohérent avec la vidéo) > règle connue de l'appareil > l'interprétation de la vidéo
    qui colle à la date du fichier (début ou fin, UTC ou locale)."""
    dur = timedelta(seconds=duration or 0)
    file_start = datetime.fromtimestamp(mtime) - dur
    ct = parse_ct(meta)
    if mode == "file" or (mode != "auto" and not ct):
        return file_start, "fichier"
    as_local = ct.astimezone().replace(tzinfo=None) if ct else None   # vraie conversion UTC -> local
    as_naive = ct.replace(tzinfo=None) if ct else None                # heure écrite telle quelle
    if mode == "meta":
        return as_local, "métadonnées"
    if mode == "local":
        return as_naive, "métadonnées (heure locale)"
    nt = name_time(name)
    if nt:
        # le nom fait foi s'il ne contredit pas la vidéo (même instant, au début ou à la fin, UTC ou locale)
        cands = [x for x in (as_local, as_naive, as_local and as_local - dur, as_naive and as_naive - dur) if x]
        if not cands or any(abs(nt - x) <= timedelta(minutes=2) for x in cands):
            return nt, "nom du fichier"
    if not ct:
        return file_start, "fichier"
    if device in DJI_LOCAL_TIME:
        return as_naive, "métadonnées DJI (heure locale)"
    if device in DJI_TRUE_UTC:
        return as_local, "métadonnées (UTC)"
    # autre appareil : on garde l'interprétation qui colle le mieux à la date du fichier
    cands = [(as_local, "métadonnées"), (as_naive, "métadonnées (heure locale)"),
             (as_local - dur, "métadonnées (heure de fin)"), (as_naive - dur, "métadonnées (heure locale de fin)")]
    best = min(cands, key=lambda c: abs(c[0] - file_start))
    if abs(best[0] - file_start) <= timedelta(minutes=20):
        return best
    return as_local, "métadonnées"


def estimate_durations(media, mode):
    """Vidéo coupée (crash, batterie débranchée : la fin du fichier manque) : sa durée est illisible.
    On l'estime avec le débit des autres vidéos du même appareil (taille ÷ débit), pour qu'elle garde
    sa place et que la facecam ou la stick cam filmée pendant ce vol s'y associe quand même."""
    rates = {}
    for m in media:
        if m.get("video") and (m.get("duration") or 0) > 5 and m.get("size"):
            rates.setdefault(m.get("device") or m.get("ext"), []).append(m["size"] / m["duration"])
    for m in media:
        if not m.get("video") or (m.get("duration") or 0) > 0 or not m.get("size"):
            continue
        r = sorted(rates.get(m.get("device") or m.get("ext")) or [x for v in rates.values() for x in v])  # même carte
        if r:
            m["duration"] = round(m["size"] / r[len(r) // 2], 2)
            m["duration_est"] = True
            retime(m, mode)


def retime(m, mode):
    """Recalcule début, fin et jour d'un clip à partir de ses métadonnées brutes."""
    dur = m.get("duration") or 0.0
    start, how = start_time(m.get("creation"), m["mtime"], dur, mode, m.get("device", ""), m.get("name", ""))
    m.update(start=start.isoformat(timespec="seconds"),
             end=(start + timedelta(seconds=dur)).isoformat(timespec="seconds"),
             day=start.strftime("%Y-%m-%d"), time_source=how)
    return m


def scan_source(root, cfg, index, progress=None):
    if MAC:
        macos.check_access(root)
    files = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.upper() not in ("SYSTEM VOLUME INFORMATION", "$RECYCLE.BIN", "MISC", DEPOT_NAME.upper())]
        for n in names:
            if n.startswith("._"):   # double fantôme laissé par un Mac sur les cartes, pas une vidéo
                continue
            ext = os.path.splitext(n)[1].lower()
            if ext in VIDEO_EXT or ext in PHOTO_EXT:
                files.append(os.path.join(dirpath, n))
    files.sort()
    media = []
    for i, p in enumerate(files):
        try:
            st = os.stat(p)
        except OSError:
            continue
        ext = os.path.splitext(p)[1].lower()
        is_video = ext in VIDEO_EXT
        meta = probe(p) if is_video else {}
        dur = meta.get("duration", 0.0)
        dev = appareil.identify(p) if is_video else {"device": "", "label": "", "family": "autre", "serial": ""}
        start, how = start_time(meta.get("creation"), st.st_mtime, dur, cfg.data["time_mode"], dev["device"], os.path.basename(p))
        key = Index.key(os.path.basename(p), st.st_size, st.st_mtime)
        done = index.find(key)
        media.append({
            "id": uuid.uuid4().hex[:10], "path": p, "rel": os.path.relpath(p, root), "name": os.path.basename(p),
            "ext": ext, "size": st.st_size, "mtime": st.st_mtime, "video": is_video,
            "start": start.isoformat(timespec="seconds"), "duration": round(dur, 2),
            "end": (start + timedelta(seconds=dur)).isoformat(timespec="seconds"),
            "day": start.strftime("%Y-%m-%d"), "time_source": how, "creation": meta.get("creation") or "", "key": key,
            "imported": done["dest"] if done else None, "imported_on": done.get("date") if done else None,
            "device": dev["device"], "device_label": dev["label"], "family": dev["family"], "serial": dev["serial"],
        })
        if progress:
            progress(i + 1, len(files))
    estimate_durations(media, cfg.data["time_mode"])
    return media


# ---------------------------------------------------------------- appareil détecté -> frame proposée
def remember_units(cfg, media):
    """Garde la liste des unités (n° de série) déjà vues, pour les proposer dans Matériel."""
    units, changed = cfg.data.setdefault("units", {}), False
    for m in media:
        if m.get("serial") and m.get("device"):
            u = units.get(m["serial"])
            last = m["day"]
            if not u or u.get("last", "") < last or u.get("device") != m["device"]:
                units[m["serial"]] = {"device": m["device"], "label": m.get("device_label", ""),
                                      "last": max(last, (u or {}).get("last", ""))}
                changed = True
    return changed


def suggest(cfg, media):
    """Ce qu'on devine d'une source dès qu'elle est lue :
    appareils trouvés (avec n° de série), rôle (fpv | cam), frame proposée, frames possibles si doute."""
    frames = cfg.data["frames"]
    groups = {}
    for m in media:
        if not m.get("video"):
            continue
        k = (m.get("device", ""), m.get("serial", ""))
        g = groups.setdefault(k, {"device": k[0], "serial": k[1], "label": m.get("device_label") or "Inconnu",
                                  "family": m.get("family", "autre"), "count": 0, "new": 0})
        g["count"] += 1
        g["new"] += 0 if m.get("imported") else 1
    devs = sorted(groups.values(), key=lambda g: -g["count"])
    for g in devs:
        g["short"] = appareil.short_serial(g["serial"])
        if g["family"] == "fpv":
            # frames qui ont ce n° de série ; sinon celles du même VTX sans n° renseigné.
            # Une même unité sur plusieurs frames (O4 Pro déplacé) : plusieurs réponses, on demande laquelle.
            by_sn = [f["name"] for f in frames if g["serial"] and f.get("serial") == g["serial"]]
            g["frames"] = by_sn or [f["name"] for f in frames if f.get("vtx") == g["device"] and not f.get("serial")]
            g["how"] = "serial" if by_sn else "vtx"
        elif g["family"] == "action":
            g["frames"] = [f["name"] for f in frames if g["serial"] and f.get("cam_serial") == g["serial"]]
            g["how"] = "serial" if g["frames"] else ""
        else:
            g["frames"], g["how"] = [], ""
    known = [g for g in devs if g["device"] and g["device"] != "EDIT"]
    out = {"devices": devs, "role": None, "frame": "", "choices": [], "how": "", "device": "", "label": "",
           "serial": "", "short": "", "new_unit": False,
           "mixed": len({(g["device"], g["serial"]) for g in known}) > 1}
    if not known:
        return out
    main = known[0]
    out.update(device=main["device"], label=main["label"], serial=main["serial"], short=main["short"], how=main["how"])
    if main["family"] == "fpv":
        out["role"] = "fpv"
        out["choices"] = main["frames"]
        out["frame"] = main["frames"][0] if len(main["frames"]) == 1 else ""
        out["new_unit"] = bool(main["serial"]) and not any(f.get("serial") == main["serial"] for f in frames)
    else:
        out["role"] = "cam"
        out["frame"] = main["frames"][0] if len(main["frames"]) == 1 else ""
    return out


# ---------------------------------------------------------------- vignettes (survol)
THUMB_ERRORS = []  # dernières erreurs ffmpeg, pour le rapport de diagnostic


_CACHE_SALT = "5551cadf591c6519"   # version du format de cache des vignettes


def _thumb_dir(media):
    d = os.path.join(cache_dir(), hashlib.sha1((_CACHE_SALT + media["key"]).encode()).hexdigest()[:16])
    os.makedirs(d, exist_ok=True)
    return d


def _source_for_thumbs(media):
    """Les DJI (Osmo, Air Unit) écrivent souvent un .LRF à côté : même vidéo en petite définition, bien plus rapide à lire."""
    stem = os.path.splitext(media["path"])[0]
    for ext in (".LRF", ".lrf"):
        if os.path.isfile(stem + ext) and os.path.getsize(stem + ext) > 0:
            return stem + ext
    return media["path"]


def _frame(exe, media, d, i, count):
    """Une image du clip (i sur count). Renvoie le chemin du .jpg ou None."""
    f = os.path.join(d, f"{count}_{i}.jpg")
    if os.path.isfile(f) and os.path.getsize(f) > 0:
        return f
    dur = max(media.get("duration") or 0, 0.5)
    t = dur * (i + 0.5) / count
    src = _source_for_thumbs(media)
    # ffmpeg renvoie l'image sur sa sortie et c'est l'appli qui l'écrit : évite les soucis de dossiers
    # que ffmpeg ne voit pas (Python du Microsoft Store, qui redirige AppData).
    tail = ["-an", "-sn", "-dn", "-frames:v", "1", "-vf", "scale=360:-2,format=yuvj420p", "-q:v", "6",
            "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"]
    attempts = [
        [exe, "-hide_banner", "-v", "error", "-ss", f"{t:.2f}", "-i", src] + tail,
        [exe, "-hide_banner", "-v", "error", "-skip_frame", "nokey", "-ss", f"{t:.2f}", "-i", src] + tail,
    ]
    if src != media["path"]:
        attempts.append([exe, "-hide_banner", "-v", "error", "-ss", f"{t:.2f}", "-i", media["path"]] + tail)
    err = ""
    for cmd in attempts:
        try:
            r = run(cmd, timeout=90)
            data = r.stdout or b""
            if len(data) > 100 and data[:2] == b"\xff\xd8":
                try:
                    with open(f, "wb") as fh:  # cache de l'appli, jamais un fichier de la carte
                        fh.write(data)
                    return f
                except OSError:
                    return "data:" + base64.b64encode(data).decode()
            err = (r.stderr or b"").decode("utf-8", "replace").strip()[-300:] or f"aucune image produite (code {r.returncode})"
        except Exception as e:
            err = f"{type(e).__name__} {e}"[:300]
    THUMB_ERRORS.append(f"{media['name']} @{t:.1f}s : {err}")
    del THUMB_ERRORS[:-10]
    return None


def thumbs(media, count=6):
    """count=1 : une vignette rapide (milieu du clip). count=6 : les images pour le survol, calculées en parallèle."""
    if not media.get("video"):
        return [img_data(media["path"])] if media["ext"] in (".jpg", ".jpeg", ".png") else []
    exe = tool("ffmpeg")
    if not exe:
        return []
    d = _thumb_dir(media)
    if count == 1:
        f = _frame(exe, media, d, 0, 1)
        return [img_data(f)] if f else []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as ex:
        files = list(ex.map(lambda i: _frame(exe, media, d, i, count), range(count)))
    return [img_data(f) for f in files if f]


def img_data(path):
    if path.startswith("data:"):
        return "data:image/jpeg;base64," + path[5:]
    try:
        with open(path, "rb") as f:
            return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
    except Exception:
        return ""


# ---------------------------------------------------------------- vols & plan de rangement
def dt(s):
    return datetime.fromisoformat(s)


def number_flights(fpv):
    """Numérote les vols (un clip FPV = un vol) par jour et par frame, dans l'ordre de l'heure."""
    by = {}
    for m in sorted(fpv, key=lambda m: m["start"]):
        k = (m["day"], m["frame"])
        by[k] = by.get(k, 0) + 1
        m["vol"] = by[k]
    return fpv


def cam_source(c):
    """Une caméra = une horloge : n° de série de l'appareil, sinon le dépôt (la carte) d'où vient le clip."""
    return c.get("serial") or c.get("depot_id") or c.get("src") or ""


def clock_shift(cam, flights, fold=lambda x: x, near=600, far=2 * 3600):
    """Horloges qui ne sont pas d'accord entre l'action cam (ou le téléphone) et les lunettes / VTX :
    quelques minutes de dérive (vu sur de vrais rushs : 0 à 4 min selon les sessions) ou un fuseau mal
    réglé (heures pile). On cherche le décalage qui fait le mieux coïncider les vols avec les clips, et on
    s'en sert seulement pour l'association : les heures et les noms des fichiers ne changent pas.
    1) par jour, tous vols confondus : heure pile la plus probable (0, ± 1 h, ± 2 h), retenue hors 0 seulement
       si c'est net : au moins 3 vols et la moitié des vols du jour couverts, et 2 de plus qu'à 0 ;
    2) par jour et par frame : affinage à ± 10 min autour, gardé si au moins 2 vols tombent alors dans un clip.
    Chaque caméra a sa propre horloge : le calcul est fait caméra par caméra.
    Sinon aucun décalage : un clip qui ne recouvre aucun vol reste « hors vol » (B-roll, etc.).
    Renvoie {(caméra, jour, frame): décalage en secondes à ajouter aux heures des vols}."""
    out = {}
    by_src = {}
    for c in cam:
        by_src.setdefault(cam_source(c), []).append(c)
    for src, cl in by_src.items():
        for k, d in _clock_shift_one(cl, flights, fold, near, far).items():
            out[(src,) + k] = d
    return out


def _clock_shift_one(cam, flights, fold, near, far):
    res = {}
    days = {}
    for f in flights:
        days.setdefault(f["day"], []).append(f)
    for day, dfl in days.items():
        d0 = datetime.fromisoformat(day).date()
        clips = [(dt(c["start"]).timestamp(), dt(c["end"]).timestamp()) for c in cam
                 if c["end"] > c["start"] and abs((dt(c["start"]).date() - d0).days) <= 1]
        if len(clips) < 2 or len(dfl) < 2:
            continue

        def score(fl, d):
            tot, hits = 0.0, 0
            for a, b in fl:
                a, b = a + d, b + d
                best = max((min(ce, b) - max(cs, a) for cs, ce in clips), default=0)
                if best > 0:
                    tot += best
                    if b > a and best >= .8 * (b - a):
                        hits += 1
            return tot, hits

        def search(fl, centre, span, step=10):
            best = (centre, *score(fl, centre))
            for d in list(range(centre - span, centre + span + 1, step)):
                t, h = score(fl, d)
                if (h, t) > (best[2], best[1]) or ((h, t) == (best[2], best[1]) and abs(d) < abs(best[0])):
                    best = (d, t, h)
            c = best[0]
            for d in range(c - step, c + step + 1):          # affinage à la seconde
                t, h = score(fl, d)
                if (h, t) > (best[2], best[1]) or ((h, t) == (best[2], best[1]) and abs(d) < abs(best[0])):
                    best = (d, t, h)
            return best

        allfl = [(dt(f["start"]).timestamp(), dt(f["end"]).timestamp()) for f in dfl]
        base = search(allfl, 0, near)
        centre = 0
        for c in range(-far, far + 1, 3600):
            if c == 0:
                continue
            d2, t2, h2 = search(allfl, c, near)
            if h2 >= 3 and h2 >= len(allfl) / 2 and h2 >= base[2] + 2 and (h2, t2) > (base[2], base[1]):
                base, centre = (d2, t2, h2), c
        groups = {}
        for f in dfl:
            groups.setdefault(fold(f["frame"]), []).append(f)
        for fl in groups.values():
            ft = [(dt(f["start"]).timestamp(), dt(f["end"]).timestamp()) for f in fl]
            t0, h0 = score(ft, centre)
            d, t, h = search(ft, centre, near)
            if not (h >= 2 and (h, t) > (h0, t0 + 30)):
                d = centre
            if d:
                res[(day, fold(fl[0]["frame"]))] = d
    return res


def assign(items, index, overrides=None, cats=None, tol=45, face_min=10, folders=None, sess_of=None):
    """Numérote les vols et range chaque clip d'autre caméra, dans l'ordre chronologique.
    Chaque clip caméra a sa frame de montage (c["frame"], vide = tenue à la main) :
    - il recouvre un vol de SA frame (VTX + action cam en même temps) : onboard de ce vol ;
    - il recouvre (vraiment, >= face_min s) un vol d'une AUTRE frame : facecam de ce vol, rangé chez cette frame ;
    - il ne recouvre aucun vol : c'est lui-même un vol onboard de sa frame (sans rush FPV), numéroté dans la suite
      de cette frame, sauf si tu l'as classé autrement qu'Onboard (B-roll…) ;
    - caméra tenue à la main : frame du vol le plus proche, ou choix fait dans le tri (overrides {id: frame}).
    Les vols déjà importés (index) gardent leur numéro ; les nouveaux continuent la suite de la session.
    sess_of {jour: id de session} : une seule suite de numéros par frame et par session (plusieurs jours possibles).
    Sans sess_of, chaque jour est sa propre session (comme en 0.6)."""
    overrides, cats, folders = overrides or {}, cats or {}, folders or {}
    sess_of = sess_of or {}
    sk = lambda day: sess_of.get(day, day)   # clé de session d'un jour
    fold = lambda fr: folders.get(fr) or fr   # nom du dossier (plusieurs frames peuvent partager « APEX »)
    fpv = [m for m in items if m["role"] == "fpv"]
    cam = [m for m in items if m["role"] == "cam"]
    sel = {m["key"] for m in items}
    days = {m["day"] for m in items}
    known, top = [], {}
    for e in index.flights(days):
        if e["key"] in sel:
            continue
        k = (sk(e["day"]), e.get("folder") or fold(e.get("frame", "")))
        top[k] = max(top.get(k, 0), e["vol"])
        known.append({"start": e["start"], "end": e["end"], "day": e["day"], "frame": e.get("frame", ""),
                      "vol": e["vol"], "known": True, "session_dir": e.get("session_dir"),
                      "spot": e.get("spot", ""), "session": e.get("session", "")})
    fl_new = [{"start": m["start"], "end": m["end"], "day": m["day"], "frame": m["frame"], "known": False, "m": m} for m in fpv]

    def overlap(c, f, pad):
        sh = shifts.get((cam_source(c), f["day"], fold(f["frame"])), 0)
        fs, fe = dt(f["start"]) + timedelta(seconds=sh - pad), dt(f["end"]) + timedelta(seconds=sh + pad)
        return (min(dt(c["end"]), fe) - max(dt(c["start"]), fs)).total_seconds()

    shifts = clock_shift(cam, fl_new + known, fold)

    onboard_tags = {"ONBOARD"}
    tag_of = {x.get("label"): x.get("tag") for x in (cats.get("__defs__") or [])}
    real = fl_new + known
    for c in cam:
        mount = clean(c.get("frame", "")).upper()
        c["mount"] = mount
        own = [(overlap(c, f, tol), f) for f in real if mount and f["frame"] == mount]
        own = [x for x in own if x[0] > 0]
        other = [(overlap(c, f, 0), f) for f in real if f["frame"] != mount]
        other = [x for x in other if x[0] >= min(face_min, max(1.0, (dt(c["end"]) - dt(c["start"])).total_seconds() * .5))]
        c["_flight"], c["kind"] = None, None
        if own:
            c["_flight"], c["kind"] = max(own, key=lambda x: x[0])[1], "onboard"
        elif other:
            c["_flight"], c["kind"] = max(other, key=lambda x: x[0])[1], "facecam"
        elif mount:
            chosen = cats.get(c["id"])
            if not chosen or tag_of.get(chosen, "ONBOARD") in onboard_tags or chosen == "Onboard":
                c["kind"] = "solo"   # vol onboard sans rush FPV
    # numérotation : vols FPV + vols onboard sans FPV, par jour et par frame, dans l'ordre des heures
    solos = [{"start": c["start"], "end": c["end"], "day": c["day"], "frame": c["mount"], "known": False, "m": c}
             for c in cam if c["kind"] == "solo"]
    for f in sorted(fl_new + solos, key=lambda f: f["start"]):
        k = (sk(f["day"]), fold(f["frame"]))
        top[k] = top.get(k, 0) + 1
        f["vol"] = f["m"]["vol"] = top[k]
    flights = fl_new + known + solos
    for c in cam:
        f = c.pop("_flight")
        if c["kind"] == "solo":
            f = next(x for x in solos if x["m"] is c)
        c["vol"] = f["vol"] if f else None
        c["vol_frame"] = f["frame"] if f else None
        c["vol_folder"] = fold(f["frame"]) if f else None
        c["late"] = bool(c["kind"] == "solo" and any(x["known"] and sk(x["day"]) == sk(c["day"]) and fold(x["frame"]) == fold(c["mount"])
                                                   and x["start"] > c["start"] for x in known))
        c["vol_known"] = bool(f and f["known"])
        c["suggest"] = {"onboard": "ONBOARD", "solo": "ONBOARD"}.get(c["kind"])
        flight = f
        if not f:
            same = [x for x in flights if x["day"] == c["day"]]
            if same:
                mid = dt(c["start"]) + (dt(c["end"]) - dt(c["start"])) / 2
                flight = min(same, key=lambda x: abs((dt(x["start"]) + (dt(x["end"]) - dt(x["start"])) / 2 - mid).total_seconds()))
        c["day_has_flights"] = any(x["day"] == c["day"] for x in flights)
        frame = overrides.get(c["id"]) if not f else None
        frame = clean(frame or (flight["frame"] if flight else c["mount"])).upper()
        c["frame"] = frame
        ref = flight if flight and flight["known"] and fold(flight["frame"]) == fold(frame) else \
            next((x for x in flights if x["known"] and sk(x["day"]) == sk(c["day"]) and fold(x["frame"]) == fold(frame)), None)
        c["known_session"] = {"session_dir": ref["session_dir"], "spot": ref["spot"], "session": ref["session"]} if ref else None
    return fpv, cam


def session_folder(day, spot, frame, session):
    d = day.replace("-", "_")
    return clean(" ".join(x for x in (d, spot, frame, session) if x))


def spot_label(spots):
    """1 spot : SPOT ; 2 spots : SPOT1-SPOT2 ; 3 et plus : rien (le mot-clé suffit)."""
    sp = []
    for x in spots or []:
        x = clean(x).upper().replace("-", " ")
        if x and x not in sp:
            sp.append(x)
    return "-".join(sp) if len(sp) <= 2 else ""


def sessions_to_days(sessions):
    """sessions [{days, spots, session}] -> ({jour: {spot, session, last, sid}}, {jour: sid}).
    Le dossier d'une session porte la date de son DERNIER jour."""
    days, sess_of = {}, {}
    for i, s in enumerate(sessions or []):
        ds = sorted(d for d in s.get("days", []) if d)
        if not ds:
            continue
        sid = f"s{i}"
        info = {"spot": spot_label(s.get("spots") or ([s["spot"]] if s.get("spot") else [])),
                "session": clean(s.get("session", "")), "last": ds[-1], "sid": sid}
        for d in ds:
            days[d], sess_of[d] = info, sid
    return days, sess_of


def build_plan(cfg, items, days, index, overrides=None, sessions=None):
    cats_in = {m["id"]: m.get("cat") for m in items if m.get("cat")}
    cats_in["__defs__"] = cfg.data["categories"]
    """items : clips choisis, chacun avec role ('fpv'|'cam'), frame, et pour 'cam' sa catégorie.
    days : {jour: {spot, session}}. Renvoie la liste des copies à faire."""
    root = cfg.data["root"]
    cats = {c["label"]: c["tag"] for c in cfg.data["categories"]}
    folders = {f["name"]: (f.get("folder") or f["name"]) for f in cfg.data["frames"]}
    flat = cfg.data.get("layout", "plat") != "categories"
    sess_of = {}
    if sessions:
        days, sess_of = sessions_to_days(sessions)
    fpv, cam = assign(items, index, overrides, cats_in, folders=folders, sess_of=sess_of)
    # dossiers déjà créés pour une session (import précédent de la même session) : on les reprend
    known_dirs = {}
    for e in index.flights(set(days)):
        if e.get("session_dir") and os.path.isdir(e["session_dir"]):
            known_dirs.setdefault((sess_of.get(e["day"], e["day"]), e.get("folder") or e.get("frame", "")), e)
    plan, taken = [], set()
    for m in fpv + cam:
        info = days.get(m["day"], {})
        spot, sess = clean(info.get("spot", "")).upper(), clean(info.get("session", ""))
        last = info.get("last") or m["day"]
        frame = clean(m["frame"]).upper()
        fname = clean(folders.get(frame) or frame).upper()   # nom utilisé sur le disque
        d = m["day"].replace("-", "_")
        ks = m.get("known_session")
        kd = known_dirs.get((sess_of.get(m["day"], m["day"]), fname))
        if ks and ks.get("session_dir"):  # rangé dans le dossier de session déjà créé pour ce vol
            spot, sess, base_dir = ks["spot"], ks["session"], ks["session_dir"]
        elif kd:                          # même session, même frame, déjà commencée sur le disque
            spot, sess, base_dir = kd.get("spot", spot), kd.get("session", sess), kd["session_dir"]
        else:
            base_dir = os.path.join(root, f"RUSH {fname}", session_folder(last, spot, fname, sess))
        hhmm = dt(m["start"]).strftime("%H%M")
        vol = f"VOL{m['vol']:02d}" if m.get("vol") else ""
        if m["role"] == "fpv":
            folder = base_dir if flat else os.path.join(base_dir, f"{d} RUSH FPV")
            tag = "FPV"
        else:
            cat = m.get("cat") or ""
            if cat in cats:
                folder = base_dir if flat else os.path.join(base_dir, f"{d} {cat.upper()}")
                tag = cats[cat]
            else:
                folder = base_dir if flat else os.path.join(base_dir, f"{d} NON TRIÉ")
                tag = "NONTRIE"
        stem = clean(" ".join(x for x in (f"{d}_{hhmm}", spot, fname, sess, vol, tag) if x))
        plan.append({"id": m["id"], "src": m["path"], "dest": None, "stem": stem, "ext": m["ext"].lower(),
                     "depot": m.get("depot_id"), "sha": m.get("sha256"),
                     "start": m["start"], "size": m["size"], "key": m["key"],
                     "mtime": m["mtime"], "skip": "déjà importé" if m.get("imported") else None,
                     "folder": folder, "session_dir": base_dir, "orig": m["name"], "role": m["role"],
                     "meta": {"role": m["role"], "frame": frame, "folder": fname, "day": m["day"], "start": m["start"], "end": m["end"],
                              "vol": m.get("vol"), "session_dir": base_dir, "spot": spot, "session": sess,
                              "flight": m["role"] == "fpv" or m.get("kind") == "solo"}})
    # noms : plusieurs fichiers avec le même nom dans la même minute -> _1, _2… dans l'ordre des heures
    taken, groups = set(), {}
    for p in plan:
        groups.setdefault((p["folder"].lower(), p["stem"], p["ext"]), []).append(p)
    for (_, stem, ext), ps in groups.items():
        ps.sort(key=lambda p: p["start"])
        new = [p for p in ps if not p["skip"]]
        for p in ps:
            if p["skip"]:
                p["dest"] = os.path.join(p["folder"], stem + ext)
        plain = os.path.join(new[0]["folder"], stem + ext) if new else None
        if len(new) == 1 and len(ps) == 1 and not os.path.exists(plain):
            new[0]["dest"] = plain
            taken.add(plain.lower())
            continue
        n = 1
        for p in new:
            while True:
                dest = os.path.join(p["folder"], f"{stem}_{n}{ext}")
                n += 1
                if dest.lower() not in taken and not os.path.exists(dest):
                    break
            p["dest"] = dest
            taken.add(dest.lower())
    plan.sort(key=lambda p: p["dest"].lower())  # copie dans l'ordre des dossiers et des heures
    return plan


def plan_summary(cfg, plan):
    todo = [p for p in plan if not p["skip"]]
    need = sum(p["size"] for p in todo if not p.get("depot"))   # depuis le dépôt : déplacement, aucune place en plus
    longest = max((len(p["dest"]) for p in plan), default=0)
    root = cfg.data["root"] or "."
    try:
        du = shutil.disk_usage(root if os.path.exists(root) else os.path.splitdrive(os.path.abspath(root))[0] + os.sep)
        free, total = du.free, du.total
    except Exception:
        free = total = 0
    tree = {}
    for p in plan:
        rel = os.path.relpath(p["dest"], root) if root else p["dest"]
        parts = rel.split(os.sep)
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node.setdefault("__files__", []).append({"name": parts[-1], "size": p["size"], "skip": p["skip"], "orig": p["orig"]})
    return {"count": len(todo), "skipped": len(plan) - len(todo), "bytes": sum(p["size"] for p in todo), "need": need, "free": free, "total": total,
            "enough": free == 0 or free > need * 1.02, "longest": longest, "path_ok": longest < 250, "tree": tree}


# ---------------------------------------------------------------- copie vérifiée
class Copier:
    """Copie chaque fichier, le relit depuis le disque et compare l'empreinte SHA-256.
    Ne supprime JAMAIS rien sur la source."""

    def __init__(self, plan, index):
        self.plan, self.index = plan, index
        self.state = {"running": False, "paused": False, "phase": "copie", "done": 0, "total": len(plan),
                      "bytes": 0, "bytes_total": sum(p["size"] for p in plan if not p["skip"]),
                      "current": "", "speed": 0, "results": [], "stopped": False, "finished": False}
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def start(self):
        threading.Thread(target=macos.awake(self._run) if MAC else self._run, daemon=True).start()

    def _hash_copy(self, src, part):
        h = hashlib.sha256()
        t0, last = time.time(), 0
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while True:
                if self._stop.is_set():
                    raise InterruptedError("arrêt demandé")
                b = fi.read(CHUNK)
                if not b:
                    break
                fo.write(b)
                h.update(b)
                self.state["bytes"] += len(b)
                last += len(b)
                el = time.time() - t0
                if el > 0.5:
                    self.state["speed"] = last / el
            fo.flush()
            os.fsync(fo.fileno())
        return h.hexdigest()

    @staticmethod
    def _hash_file(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(CHUNK), b""):
                h.update(b)
        return h.hexdigest()

    def _run(self):
        st = self.state
        st["running"] = True
        for p in self.plan:
            if self._stop.is_set():
                st["stopped"] = True
                break
            st["current"] = os.path.basename(p["dest"])
            res = {"id": p["id"], "dest": p["dest"], "orig": p["orig"], "status": "", "msg": ""}
            if p["skip"]:
                res["status"], res["msg"] = "ignoré", p["skip"]
                st["results"].append(res); st["done"] += 1
                continue
            if not os.path.isfile(p["src"]):
                res["status"], res["msg"] = "erreur", "source introuvable (carte retirée ?)"
                st["results"].append(res); st["done"] += 1
                continue
            if p.get("depot"):
                self._move(p, res)
                st["results"].append(res)
                st["done"] += 1
                continue
            ok = False
            for attempt in (1, 2):
                part = p["dest"] + ".copie_en_cours"
                try:
                    os.makedirs(os.path.dirname(p["dest"]), exist_ok=True)
                    st["phase"] = "copie"
                    src_hash = self._hash_copy(p["src"], part)
                    if os.path.getsize(part) != p["size"]:
                        raise IOError("taille différente après copie")
                    os.replace(part, p["dest"])
                    try:
                        os.utime(p["dest"], (p["mtime"], p["mtime"]))
                    except OSError:
                        pass
                    st["phase"] = "vérification"
                    if self._hash_file(p["dest"]) != src_hash:
                        raise IOError("empreinte différente à la relecture")
                    self.index.add(p["key"], {**p.get("meta", {}), "dest": p["dest"], "sha256": src_hash,
                                              "date": datetime.now().isoformat(timespec="seconds")})
                    res["status"], res["msg"] = "vérifié", ""
                    ok = True
                    break
                except InterruptedError:
                    res["status"], res["msg"] = "arrêté", "copie arrêtée, ce fichier sera recopié en entier"
                    self._discard(part)
                    break
                except Exception as e:
                    res["status"], res["msg"] = "erreur", str(e)[:200]
                    self._discard(part)
                    if attempt == 1 and os.path.isfile(p["src"]):
                        continue
                    break
            if not ok and os.path.isfile(p["dest"]) and res["status"] == "erreur":
                # fichier écrit par nous mais non conforme : on le met de côté, on ne l'efface pas
                try:
                    os.replace(p["dest"], p["dest"] + ".verif_echec")
                except OSError:
                    pass
            st["results"].append(res)
            st["done"] += 1
        st["running"] = False
        st["finished"] = True
        st["current"] = ""

    def _move(self, p, res):
        """Rangement depuis le dépôt : le fichier a déjà été copié et vérifié depuis la carte.
        Même disque : simple déplacement (instantané). Autre disque : copie vérifiée puis retrait du dépôt.
        En cas d'erreur, le fichier reste dans le dépôt : rien n'est perdu."""
        st = self.state
        dest, src = p["dest"], p["src"]
        try:
            if not os.path.isfile(src):
                raise IOError("fichier absent du dépôt")
            if os.path.exists(dest):
                raise IOError("un fichier porte déjà ce nom à l'arrivée")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            st["phase"] = "rangement"
            if os.stat(src).st_dev == os.stat(os.path.dirname(dest)).st_dev:
                os.rename(src, dest)
                if os.path.getsize(dest) != p["size"]:
                    raise IOError("taille différente après rangement")
                sha = p.get("sha") or ""
                st["bytes"] += p["size"]
            else:
                part = dest + ".copie_en_cours"
                try:
                    sha = self._hash_copy(src, part)
                    if p.get("sha") and sha != p["sha"]:
                        raise IOError("le fichier du dépôt ne correspond plus à la carte")
                    os.replace(part, dest)
                except Exception:
                    self._discard(part)
                    raise
                try:
                    os.utime(dest, (p["mtime"], p["mtime"]))
                except OSError:
                    pass
                st["phase"] = "vérification"
                if self._hash_file(dest) != sha:
                    os.replace(dest, dest + ".verif_echec")
                    raise IOError("empreinte différente à la relecture")
                os.remove(src)   # copie du dépôt (faite par l'appli), jamais un fichier de la carte
            self.index.add(p["key"], {**p.get("meta", {}), "dest": dest, "sha256": sha,
                                      "date": datetime.now().isoformat(timespec="seconds")})
            res["status"], res["msg"] = "vérifié", ""
        except InterruptedError:
            res["status"], res["msg"] = "arrêté", "rangement arrêté, le fichier est resté dans le dépôt"
        except Exception as e:
            res["status"], res["msg"] = "erreur", (str(e)[:180] + " · le fichier est resté dans le dépôt")

    @staticmethod
    def _discard(part):
        # fichier temporaire créé par l'appli elle-même, jamais un fichier de la carte
        try:
            if os.path.isfile(part):
                os.remove(part)
        except OSError:
            pass


# ---------------------------------------------------------------- dépôt
DEPOT_NAME = "_DEPOT TRANSFER-O-MATIC"
MANIFEST = "depot.json"


class Depot:
    """Dossier tampon sur le disque des rushs. Chaque carte déposée = un sous-dossier avec ses fichiers
    (copiés et vérifiés) et un depot.json qui les décrit. Survit à une fermeture de l'appli."""

    def __init__(self, cfg, index):
        self.cfg, self.index = cfg, index
        self.lock = threading.Lock()

    def base(self):
        d = self.cfg.data.get("depot") or ""
        if d and os.path.isdir(d):
            return d
        root = self.cfg.data.get("root") or ""
        return os.path.join(root, DEPOT_NAME) if root else ""

    def manifests(self):
        """Tous les depot.json du dépôt, même ceux dont les fichiers sont déjà rangés."""
        base = self.base()
        out = []
        if not base or not os.path.isdir(base):
            return out
        for n in sorted(os.listdir(base)):
            d = os.path.join(base, n)
            man = read_json(os.path.join(d, MANIFEST), None)
            if isinstance(man, dict) and man.get("id"):
                man["dir"] = d
                out.append(man)
        return out

    def deposits(self):
        out = []
        mode = self.cfg.data.get("time_mode", "auto")
        for man in self.manifests():
            d = man["dir"]
            media = []
            relu = False
            for m in man.get("media", []):
                if m.get("range"):
                    continue
                if m.get("video") and "creation" not in m:   # dépôt d'avant la 0.7.2 : heure brute relue une fois
                    fp = os.path.join(d, m["file"])
                    if os.path.isfile(fp):
                        m["creation"] = probe(fp).get("creation") or ""
                        relu = True
                if m.get("video") or name_time(m.get("name")):
                    retime(m, mode)   # l'heure suit toujours la règle actuelle (réglage « heure des vidéos » compris)
                m = dict(m, path=os.path.join(d, m["file"]), rel=m["file"], depot_id=man["id"],
                         id=hashlib.sha1((man["id"] + m["file"]).encode()).hexdigest()[:10])
                if not os.path.isfile(m["path"]):
                    continue
                done = None if m.get("force") else self.index.find(m["key"])
                m["imported"] = done["dest"] if done else None
                media.append(m)
            estimate_durations(media, mode)
            man["live"] = media
            if relu and man.get("status") != "en cours":
                self.save(man)
            if media or man.get("status") == "en cours":
                out.append(man)
        return out

    def get(self, did):
        return next((d for d in self.deposits() if d["id"] == did), None)

    def pending_keys(self):
        return {m["key"] for d in self.deposits() for m in d["live"]}

    def save(self, man):
        data = {k: v for k, v in man.items() if k not in ("dir", "live")}
        with self.lock:
            write_json(os.path.join(man["dir"], MANIFEST), data)

    def create(self, src, role, frame):
        base = self.base()
        if not base:
            raise IOError("choisis d'abord le dossier des rushs")
        os.makedirs(base, exist_ok=True)
        if not self.cfg.data.get("depot"):
            self.cfg.data["depot"] = base
            self.cfg.save()
        did = datetime.now().strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:4]
        name = clean(f"{datetime.now():%Y-%m-%d_%H%M%S} {src.get('label') or 'source'}")[:50] + " " + did[-4:]
        d = os.path.join(base, name)
        os.makedirs(d, exist_ok=False)
        man = {"id": did, "dir": d, "created": datetime.now().isoformat(timespec="seconds"),
               "label": src.get("label", ""), "letter": src.get("letter", ""), "kind": src.get("kind", ""),
               "volume": src.get("serial", ""), "source_root": src.get("root", ""),
               "role": role, "frame": frame, "status": "en cours", "errors": 0, "media": [], "sides": []}
        self.save(man)
        return man

    def set_role(self, did, role, frame):
        d = self.get(did)
        if d:
            d["role"], d["frame"] = role, frame
            self.save(d)
        return bool(d)

    def mark_ranged(self, plan, results):
        """Après le rangement : note où chaque fichier est parti ; vide les dépôts terminés."""
        ok = {r["id"]: r["dest"] for r in results if r["status"] == "vérifié"}
        by_dep = {}
        for p in plan:
            if p.get("depot") and p["id"] in ok:
                by_dep.setdefault(p["depot"], {})[p["key"]] = ok[p["id"]]
        for d in self.manifests():
            moved = by_dep.get(d["id"])
            if not moved:
                continue
            for m in d["media"]:
                if m["key"] in moved:
                    m["range"] = moved[m["key"]]
            self.save(d)
            self._tidy(d)
        for d in self.manifests():   # dépôts sans plus rien à ranger (ex. vidés à la main)
            if not any(os.path.isfile(os.path.join(d["dir"], m["file"])) for m in d.get("media", []) if not m.get("range")) and d.get("status") != "en cours":
                self._tidy(d)
        if not self.manifests():
            base = self.base()
            self.cfg.data["depot"] = ""   # dépôt vide : il suivra le dossier des rushs s'il change
            self.cfg.save()
            if MAC and base and os.path.basename(base) == DEPOT_NAME:
                macos.clean_junk(base)
            try:
                os.rmdir(base)          # seulement s'il est vide
            except OSError:
                pass

    @staticmethod
    def _tidy(d):
        """Dépôt entièrement rangé : on retire ce que l'appli y a mis elle-même (petits .LRF, depot.json)
        puis les dossiers vides. Un fichier inconnu reste où il est."""
        if any(not m.get("range") and os.path.isfile(os.path.join(d["dir"], m["file"])) for m in d["media"]):
            return
        for f in d.get("sides", []):
            p = os.path.join(d["dir"], f)
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass
        if MAC:
            macos.clean_junk(d["dir"])
        for dirpath, dirs, files in os.walk(d["dir"], topdown=False):
            if dirpath == d["dir"]:
                continue
            try:
                os.rmdir(dirpath)
            except OSError:
                pass
        try:
            names = os.listdir(d["dir"])
            if names == [MANIFEST]:
                os.remove(os.path.join(d["dir"], MANIFEST))
                os.rmdir(d["dir"])
        except OSError:
            pass


class Depositor(Copier):
    """Dépose une source : copie chaque nouveau fichier dans le dépôt, le relit et compare l'empreinte.
    Ne touche jamais la carte. Reprise possible : ce qui est déjà dans le dépôt n'est pas recopié."""

    def __init__(self, depot, man, media):
        self.depot, self.man, self.media = depot, man, media
        self.state = {"running": False, "phase": "dépôt", "done": 0, "total": len(media),
                      "bytes": 0, "bytes_total": sum(m["size"] for m in media), "current": "", "speed": 0,
                      "errors": 0, "stopped": False, "finished": False, "deposit": man["id"], "msgs": []}
        self._stop = threading.Event()

    def _run(self):
        st, man = self.state, self.man
        st["running"] = True
        for m in self.media:
            if self._stop.is_set():
                st["stopped"] = True
                break
            st["current"] = m["name"]
            rel = m["rel"]
            dest = os.path.join(man["dir"], rel)
            part = dest + ".copie_en_cours"
            try:
                if not os.path.isfile(m["path"]):
                    raise IOError("introuvable (carte retirée ?)")
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                sha = self._hash_copy(m["path"], part)
                if os.path.getsize(part) != m["size"]:
                    raise IOError("taille différente après copie")
                os.replace(part, dest)
                try:
                    os.utime(dest, (m["mtime"], m["mtime"]))
                except OSError:
                    pass
                st["phase"] = "vérification"
                if self._hash_file(dest) != sha:
                    os.replace(dest, dest + ".verif_echec")
                    raise IOError("empreinte différente à la relecture")
                st["phase"] = "dépôt"
                keep = {k: m[k] for k in ("name", "ext", "size", "mtime", "video", "start", "duration", "end", "day",
                                          "time_source", "creation", "key", "device", "device_label", "family", "serial") if k in m}
                man["media"].append(dict(keep, file=rel, sha256=sha, force=bool(m.get("force"))))
                self._side(m, rel)
                self.depot.save(man)
            except InterruptedError:
                self._discard(part)
                st["stopped"] = True
                break
            except Exception as e:
                self._discard(part)
                st["errors"] += 1
                st["msgs"].append(f"{m['name']} : {str(e)[:120]}")
            st["done"] += 1
        man["status"] = "incomplet" if (st["errors"] or st["stopped"]) else "complet"
        man["errors"] = st["errors"]
        self.depot.save(man)
        if man["status"] == "complet":   # la même source redéposée jusqu'au bout : les dépôts interrompus sont complétés
            for other in self.depot.manifests():
                if other["id"] != man["id"] and other.get("status") in ("incomplet", "en cours") \
                        and other.get("source_root") == man.get("source_root") and other.get("volume") == man.get("volume"):
                    other["status"], other["errors"] = "complet", 0
                    self.depot.save(other)
        st["running"], st["finished"], st["current"] = False, True, ""

    def _side(self, m, rel):
        """Le petit .LRF des DJI (même vidéo en basse définition) : copié à côté pour des vignettes rapides.
        Jamais rangé dans tes dossiers ; retiré du dépôt une fois tout rangé."""
        stem = os.path.splitext(m["path"])[0]
        for ext in (".LRF", ".lrf"):
            src = stem + ext
            if os.path.isfile(src):
                to = os.path.splitext(os.path.join(self.man["dir"], rel))[0] + ext
                try:
                    shutil.copyfile(src, to)
                    self.man["sides"].append(os.path.relpath(to, self.man["dir"]))
                except OSError:
                    pass
                return


def disk_free(path):
    try:
        p = path
        while p and not os.path.exists(p):
            p = os.path.dirname(p)
        return shutil.disk_usage(p or ".").free
    except Exception:
        return 0


def open_folder(path):
    path = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(path):
        return False
    if os.name == "nt":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
    return True
