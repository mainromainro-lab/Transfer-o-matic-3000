"""TRANSFER-O-MATIC 3000 · reconnaissance de l'appareil qui a filmé
© 2026 Romain (KRIV). Tous droits réservés. Reproduction et diffusion interdites sans accord écrit.

Lecture maison des métadonnées MP4/MOV, sans ExifTool ni ffprobe : marche pareil sous Windows et Mac.
On ne lit que les petites boîtes utiles (quelques Ko), jamais la vidéo ni les vignettes intégrées.
- champ « Encoder » (©too) : DJI DEFAULT ENCODING = O3, DJI O4 = O4 Air Unit, DJI O4P = O4 Pro,
  DJI OsmoAction6 = Osmo Action 6 ;
- piste de données DJI (djmd) : modèle et numéro de série de l'unité ;
- téléphones : modèle dans les clés QuickTime (com.apple.quicktime.model, com.oplus.product.model…).
Lecture seule : le fichier est ouvert en « rb » et jamais modifié.
"""
import os, re, struct

# code -> (nom affiché, famille). famille : fpv | action | tel | autre
DEVICES = {
    "O3": ("DJI O3 Air Unit", "fpv"),
    "O4": ("DJI O4 Air Unit", "fpv"),
    "O4P": ("DJI O4 Air Unit Pro", "fpv"),
    "OA6": ("DJI Osmo Action 6", "action"),
    "OA": ("DJI Osmo Action", "action"),
    "GOPRO": ("GoPro", "action"),
    "INSTA": ("Insta360", "action"),
    "TEL": ("Téléphone", "tel"),
    "EDIT": ("Fichier retravaillé", "autre"),
    "": ("Inconnu", "autre"),
}
SMALL = 256 * 1024   # au-delà, une boîte n'est pas lue (vignettes, mdat…)
_PHONE_KEYS = ("com.apple.quicktime.model", "com.oplus.product.model", "com.android.model",
               "com.samsung.android.model", "com.xiaomi.product.model", "com.android.product.model")
_MAKE_KEYS = ("com.apple.quicktime.make", "com.android.manufacturer")


def _boxes(f, start, end):
    """Boîtes enfants entre start et end : (type, début du contenu, fin)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        h = f.read(16)
        if len(h) < 8:
            return
        size, typ = struct.unpack(">I4s", h[:8])
        hl = 8
        if size == 1 and len(h) >= 16:
            size, hl = struct.unpack(">Q", h[8:16])[0], 16
        elif size == 0:
            size = end - pos
        if size < hl or pos + size > end:
            return
        yield typ, pos + hl, pos + size
        pos += size


def _child(f, start, end, *path):
    for typ, a, b in _boxes(f, start, end):
        if typ == path[0]:
            if len(path) == 1:
                return a, b
            if typ == b"meta":           # meta « iTunes » : 4 octets de version avant les enfants
                f.seek(a)
                if f.read(8)[4:8] != b"hdlr":
                    a += 4
            r = _child(f, a, b, *path[1:])
            if r:
                return r
    return None


def _read(f, a, b):
    if b - a > SMALL:
        return b""
    f.seek(a)
    return f.read(b - a)


def _ilst_text(f, ilst):
    """Textes de la liste iTunes (©too, ©cmt, ©mod…)."""
    out = {}
    for typ, a, b in _boxes(f, *ilst):
        if b - a > 4096:
            continue
        for t2, a2, b2 in _boxes(f, a, b):
            if t2 == b"data":
                raw = _read(f, a2 + 8, b2)
                out[typ.decode("latin1")] = raw.decode("utf-8", "replace").strip("\x00 ")
                break
    return out


def _keys_text(f, meta):
    """Clés QuickTime (moov/meta/keys + ilst) : {nom de clé: texte}."""
    keys = _child(f, *meta, b"keys")
    ilst = _child(f, *meta, b"ilst")
    if not keys or not ilst:
        return {}
    raw = _read(f, *keys)
    names, i = [], 8
    while i + 8 <= len(raw):
        n = struct.unpack(">I", raw[i:i + 4])[0]
        if n < 8:
            break
        names.append(raw[i + 8:i + n].decode("utf-8", "replace"))
        i += n
    out = {}
    for typ, a, b in _boxes(f, *ilst):
        idx = struct.unpack(">I", typ)[0] - 1
        if not 0 <= idx < len(names) or b - a > 4096:
            continue
        for t2, a2, b2 in _boxes(f, a, b):
            if t2 == b"data":
                out[names[idx]] = _read(f, a2 + 8, b2).decode("utf-8", "replace").strip("\x00 ")
                break
    return out


def _varint(b, i):
    r = s = 0
    while i < len(b):
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i
    raise ValueError


def _pb_fields(b):
    """Champs d'un message protobuf : [(numéro, octets)] pour les champs « longueur » seulement."""
    out, i = [], 0
    try:
        while i < len(b):
            k, i = _varint(b, i)
            wt = k & 7
            if wt == 0:
                _, i = _varint(b, i)
            elif wt == 1:
                i += 8
            elif wt == 5:
                i += 4
            elif wt == 2:
                n, i = _varint(b, i)
                out.append((k >> 3, b[i:i + n]))
                i += n
            else:
                break
    except (ValueError, IndexError):
        pass
    return out


def _djmd(f, moov):
    """Premier échantillon de la piste de données DJI : (proto, n° de série, modèle)."""
    for typ, a, b in _boxes(f, *moov):
        if typ != b"trak":
            continue
        stbl = _child(f, a, b, b"mdia", b"minf", b"stbl")
        if not stbl:
            continue
        stsd = _child(f, *stbl, b"stsd")
        if not stsd:
            continue
        f.seek(stsd[0] + 12)
        if f.read(4) != b"djmd":
            continue
        co, sz = _child(f, *stbl, b"stco"), _child(f, *stbl, b"stsz")
        c64 = None if co else _child(f, *stbl, b"co64")
        if not sz or not (co or c64):
            return None
        if co:
            f.seek(co[0] + 8)
            off = struct.unpack(">I", f.read(4))[0]
        else:
            f.seek(c64[0] + 8)
            off = struct.unpack(">Q", f.read(8))[0]
        f.seek(sz[0] + 4)
        fixed, count = struct.unpack(">II", f.read(8))
        first = fixed or (struct.unpack(">I", f.read(4))[0] if count else 0)
        if not 0 < first <= 65536:
            return None
        f.seek(off)
        sample = f.read(first)
        for n1, m1 in _pb_fields(sample):
            if n1 != 1:
                continue
            for n2, m2 in _pb_fields(m1):
                if n2 != 1:
                    continue
                info = {n: v.decode("ascii", "replace") for n, v in _pb_fields(m2)}
                return info.get(1, ""), info.get(5, "").strip(), info.get(10, "")
        return None
    return None


def _from_encoder(enc):
    e = (enc or "").strip()
    u = e.upper().replace(" ", "")
    if u == "DJIDEFAULTENCODING":
        return "O3", ""
    if u == "DJIO4P":
        return "O4P", ""
    if u == "DJIO4":
        return "O4", ""
    if u.startswith("DJIOSMOACTION"):
        n = u[len("DJIOSMOACTION"):]
        return ("OA6", "") if n == "6" else ("OA", "DJI Osmo Action " + n if n else "DJI Osmo Action")
    if "GOPRO" in u:
        return "GOPRO", ""
    if "INSTA360" in u:
        return "INSTA", ""
    return None


_BMD = re.compile(r"^[A-Z]\d{3}_\d{8}_C\d{3}", re.I)   # app Blackmagic Camera (A001_08151841_C017)


def identify(path):
    """Renvoie {device, label, family, serial, model, edited}. Ne lève jamais d'exception."""
    res = {"device": "", "label": DEVICES[""][0], "family": "autre", "serial": "", "model": "", "edited": False}
    name = os.path.basename(path)
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            moov = None
            for typ, a, b in _boxes(f, 0, size):
                if typ == b"moov":
                    moov = (a, b)
                    break
            if not moov:
                raise ValueError("pas de moov")
            ilst = _child(f, *moov, b"udta", b"meta", b"ilst")
            tags = _ilst_text(f, ilst) if ilst else {}
            enc = tags.get("©too", "")
            udta = _child(f, *moov, b"udta")
            if udta and not enc:
                for typ, a, b in _boxes(f, *udta):
                    if typ in (b"\xa9enc", b"\xa9too") and b - a < 512:
                        enc = _read(f, a, b)[4:].decode("utf-8", "replace").strip("\x00 ")
            meta = _child(f, *moov, b"meta")
            keys = _keys_text(f, meta) if meta else {}
            dji = _djmd(f, moov)
            dev = _from_encoder(enc)
            if dji:
                proto, serial, model = dji
                res["serial"], res["model"] = serial, model
                if not dev:
                    p = proto.lower()
                    dev = ("O3", "") if "wm169" in p else ("O4P", "") if "o4p" in p else ("O4", "") if "o4" in p else \
                          ("OA6", "") if "ac206" in p else _from_encoder(model)
            if dev:
                res["device"] = dev[0]
                res["label"] = dev[1] or DEVICES[dev[0]][0]
            else:
                phone = next((keys[k] for k in _PHONE_KEYS if keys.get(k)), "") or tags.get("©mod", "")
                make = next((keys[k] for k in _MAKE_KEYS if keys.get(k)), "") or tags.get("©mak", "")
                if phone:
                    res["device"], res["model"] = "TEL", phone
                    res["label"] = phone if (not make or make.lower() in phone.lower()) else f"{make} {phone}"
                elif _BMD.match(name):
                    res["device"], res["label"] = "TEL", "Téléphone (app Blackmagic)"
                elif enc.lower().startswith(("lavf", "vlc", "handbrake")) or "original filename" in tags.get("©cmt", "").lower():
                    res["device"], res["label"], res["edited"] = "EDIT", DEVICES["EDIT"][0], True
            res["family"] = DEVICES.get(res["device"], DEVICES[""])[1]
    except Exception:
        if _BMD.match(name):
            res.update(device="TEL", label="Téléphone (app Blackmagic)", family="tel")
    return res


def short_serial(serial):
    """Repère lisible : les 4 caractères du milieu, comme « …DK8K… »."""
    s = serial or ""
    return f"…{s[3:7]}…" if len(s) > 8 else s


if __name__ == "__main__":   # test : python appareil.py fichier.mp4 …
    import sys
    for p in sys.argv[1:]:
        print(identify(p), "·", os.path.basename(p))
