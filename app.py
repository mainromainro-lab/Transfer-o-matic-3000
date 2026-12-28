"""TRANSFER-O-MATIC 3000 · fenêtre et pont vers l'interface
© 2026 Romain (KRIV). Tous droits réservés. Reproduction et diffusion interdites sans accord écrit."""
import os, sys, threading, time, uuid, traceback
from datetime import datetime
import core

_INSTANCE = "197c1498af3c"   # identifiant des threads de surveillance

FEEDBACK_URL = "https://docs.google.com/forms/d/e/1FAIpQLScn4PcWkE2CcXBbvuv7uHIVw_Jy4XI4g0PAxyf1v2pZqyIggQ/viewform"
FEEDBACK_DIAG_ENTRY = "1614543011"   # question « Rapport de diagnostic »
ALPHA_NO_DELETE = True   # alpha : aucune suppression, jamais


def _txt(v, n=60):
    """Texte libre des réglages (guillemets permis : 5" freestyle) ; jamais utilisé dans un nom de fichier."""
    return " ".join(str(v or "").replace("\x00", "").split())[:n]


class Api:
    def __init__(self):
        self._cfg = core.Config()
        self._index = core.Index()
        self._history = core.History()
        self._depot = core.Depot(self._cfg, self._index)
        self._deps = None       # cache des dépôts lus sur le disque
        self._jobs = {}         # id de source -> Depositor (dépôt en cours ou terminé)
        self._sources = {}      # id -> {info..., media: [...], status}
        self._lock = threading.Lock()
        self._plan = []
        self._plan_meta = {}
        self._copier = None
        self._thumb_cache = {}
        self._window = None
        threading.Thread(target=self._watch_drives, name="w-" + _INSTANCE, daemon=True).start()

    # ------------------------------------------------ état général
    def get_state(self):
        d = self._cfg.data
        return {"version": core.VERSION, "mac": core.MAC, "onboarded": d["onboarded"], "root": d["root"], "frames": d["frames"],
                "cams": d["cams"], "spots": d["spots"], "categories": d["categories"], "time_mode": d["time_mode"],
                "vtx": {k: {"label": v[0], "store": v[1]} for k, v in core.VTX.items()},
                "ffmpeg": bool(core.tool("ffmpeg")), "ffprobe": bool(core.tool("ffprobe")),
                "no_delete": ALPHA_NO_DELETE, "cam_mount": d.get("cam_mount", ""), "layout": d.get("layout", "plat"), "beta_ok": d.get("beta_ok", ""), "ui_scale": d.get("ui_scale", 1.2),
                "zoom": getattr(self, "_zoom", 1.0),
                "units": d.get("units", {}),
                "depot": self._depot.base(),
                "devices": {k: {"label": v[0], "family": v[1]} for k, v in core.appareil.DEVICES.items()}}

    def save_settings(self, data):
        d = self._cfg.data
        for k in ("root", "frames", "cams", "categories", "time_mode", "onboarded", "ui_scale", "layout", "beta_ok"):
            if k in data:
                d[k] = data[k]
        if "spots" in data:
            d["spots"] = [{"name": core.clean(s).upper(), "n": 0} if isinstance(s, str) else s for s in data["spots"] if s]
        d["frames"] = [{"name": core.clean(f.get("name", "")).upper(), "vtx": f.get("vtx", "X"),
                        "folder": core.clean(f.get("folder", "") or f.get("name", "")).upper(),
                        "serial": core.clean(f.get("serial", "")).upper(),
                        "chassis": _txt(f.get("chassis")), "forme": _txt(f.get("forme")),
                        "cam": _txt(f.get("cam")), "cam_serial": core.clean(f.get("cam_serial", "")).upper()}
                       for f in d["frames"] if core.clean(f.get("name", ""))]
        self._resuggest()
        self._cfg.save()
        return self.get_state()

    def link_unit(self, serial, frame):
        """Associe un n° de série d'unité (VTX ou action cam) à une frame, depuis l'accueil."""
        serial, frame = core.clean(serial).upper(), core.clean(frame).upper()
        unit = self._cfg.data.get("units", {}).get(serial, {})
        for f in self._cfg.data["frames"]:
            if f["name"] == frame:
                if core.appareil.DEVICES.get(unit.get("device", ""), ("", ""))[1] == "action":
                    f["cam_serial"] = serial
                    f["cam"] = f.get("cam") or unit.get("label", "")
                else:
                    f["serial"] = serial
        self._cfg.save()
        self._resuggest()
        return self.get_state()

    def _resuggest(self):
        for s in list(self._sources.values()):
            if s.get("media"):
                s["auto"] = core.suggest(self._cfg, s["media"])

    def pick_folder(self):
        import webview
        r = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        return r[0] if r else ""

    def open_path(self, path):
        return core.open_folder(path)

    def open_root(self):
        return core.open_folder(self._cfg.data["root"])

    # ------------------------------------------------ sources
    def _watch_drives(self):
        while True:
            try:
                drives = core.list_drives()
                roots = {d["root"] for d in drives}
                with self._lock:
                    for d in drives:
                        sid = "drv-" + d["serial"] + "-" + d["letter"]
                        old = self._sources.get(sid)
                        if old and old["status"] == "déconnectée":  # carte rebranchée : on la relit
                            old["status"] = "lecture"
                            threading.Thread(target=self._scan, args=(sid,), daemon=True).start()
                        if sid not in self._sources:
                            self._sources[sid] = {**d, "id": sid, "kind": core.guess_kind(d["label"]), "status": "lecture",
                                                 "media": [], "progress": [0, 0], "manual": False,
                                                 "frame": self._cfg.data["volume_frames"].get(d["serial"], "")}
                            threading.Thread(target=self._scan, args=(sid,), daemon=True).start()
                    for sid, s in self._sources.items():
                        if not s["manual"] and s["root"] not in roots and s["status"] != "déconnectée":
                            s["status"] = "déconnectée"
            except Exception:
                traceback.print_exc()
            time.sleep(2)

    def _scan(self, sid):
        s = self._sources[sid]
        try:
            def prog(i, n):
                s["progress"] = [i, n]
            s["media"] = core.scan_source(s["root"], self._cfg, self._index, prog)
            s["auto"] = core.suggest(self._cfg, s["media"])
            if core.remember_units(self._cfg, s["media"]):
                self._cfg.save()
            s["status"] = "prête"
        except PermissionError as e:
            s["status"] = str(e) if core.MAC else "erreur"
            s["error"] = str(e)
        except Exception as e:
            s["status"] = "erreur"
            s["error"] = str(e)

    def add_folder_source(self):
        path = self.pick_folder()
        if not path:
            return None
        sid = "dir-" + uuid.uuid4().hex[:8]
        with self._lock:
            self._sources[sid] = {"id": sid, "root": path, "letter": "", "label": os.path.basename(path) or path,
                                 "serial": "", "kind": "dossier", "status": "lecture", "media": [], "progress": [0, 0],
                                 "manual": True, "frame": ""}
        threading.Thread(target=self._scan, args=(sid,), daemon=True).start()
        return sid

    def rescan(self, sid):
        s = self._sources.get(sid)
        if s:
            s["status"] = "lecture"
            threading.Thread(target=self._scan, args=(sid,), daemon=True).start()
        return True

    def refresh_sources(self):
        """Bouton Actualiser : oublie les cartes débranchées, relit toutes les autres."""
        with self._lock:
            for sid in [k for k, s in self._sources.items() if s["status"] == "déconnectée"]:
                self._sources.pop(sid)
            ids = [k for k, s in self._sources.items() if s["status"] != "lecture"]
            self._thumb_cache.clear()
        for sid in ids:
            self.rescan(sid)
        return True

    def eject_source(self, sid):
        """Mac : éjecter la carte avant de la débrancher (sinon macOS affiche un avertissement)."""
        s, j = self._sources.get(sid), self._jobs.get(sid)
        if not core.MAC or not s or s["manual"] or (j and j.state["running"]):
            return {"ok": False, "msg": "pas possible maintenant"}
        ok, msg = core.macos.eject(s["root"])
        return {"ok": ok, "msg": msg}

    def forget_source(self, sid):
        with self._lock:
            self._sources.pop(sid, None)
        return True

    def list_sources(self):
        out = []
        pending = self._pending() if self._sources else set()
        for s in list(self._sources.values()):
            j = self._jobs.get(s["id"])
            job = {k: j.state[k] for k in ("running", "finished", "done", "total", "bytes", "bytes_total", "errors", "stopped", "current", "speed", "msgs")} if j else None
            in_dep = sum(1 for m in s["media"] if m["key"] in pending)
            med = s["media"]
            days = {}
            for m in med:
                d = days.setdefault(m["day"], {"day": m["day"], "count": 0, "new": 0, "first": m["start"], "last": m["end"]})
                d["count"] += 1
                d["new"] += 0 if m["imported"] else 1
                d["first"] = min(d["first"], m["start"]); d["last"] = max(d["last"], m["end"])
            out.append({k: s[k] for k in ("id", "root", "letter", "label", "serial", "kind", "status", "progress", "manual", "frame")}
                       | {"auto": s.get("auto")}
                       | {"count": len(med), "new": sum(1 for m in med if not m["imported"]),
                          "bytes": sum(m["size"] for m in med), "days": sorted(days.values(), key=lambda d: d["day"]),
                          "duration": sum(m["duration"] for m in med),
                          "job": job, "in_depot": in_dep,
                          "to_deposit": sum(1 for m in med if not m["imported"] and m["key"] not in pending)})
        return sorted(out, key=lambda s: (s["status"] == "déconnectée", s["letter"] or "Z", s["label"]))

    # ------------------------------------------------ dépôt
    def _load_deps(self, force=False):
        if force or self._deps is None or any(j.state["finished"] and not getattr(j, "_seen", False) for j in self._jobs.values()):
            for j in self._jobs.values():
                if j.state["finished"]:
                    j._seen = True
            deps = {}
            for d in self._depot.deposits():
                sid = "dep-" + d["id"]
                old = (self._deps or {}).get(sid)
                if old and len(old["media"]) == len(d["live"]) and old.get("role") == d.get("role") and old.get("frame") == d.get("frame") and old.get("status") == d.get("status"):
                    deps[sid] = old
                    continue
                deps[sid] = {"id": sid, "did": d["id"], "root": d["dir"], "letter": d.get("letter", ""), "label": d.get("label", ""),
                             "serial": d.get("volume", ""), "kind": d.get("kind", ""), "status": d.get("status", ""),
                             "role": d.get("role", "fpv"), "frame": d.get("frame", ""), "created": d.get("created", ""),
                             "errors": d.get("errors", 0), "media": d["live"], "manual": True,
                             "auto": core.suggest(self._cfg, d["live"])}
            self._deps = deps
        return self._deps

    def _src(self, sid):
        if sid in self._sources:
            return self._sources[sid]
        return self._load_deps().get(sid)

    def _pending(self):
        """Clés des fichiers déjà dans le dépôt (pas encore rangés), dépôts en cours compris."""
        keys = {m["key"] for d in self._load_deps().values() for m in d["media"]}
        for j in self._jobs.values():
            if j.state["running"]:
                keys |= {m["key"] for m in j.man["media"]} | {m["key"] for m in j.media}
        return keys

    def _running(self):
        return {j.state["deposit"] for j in self._jobs.values() if j.state["running"]}

    def deposit(self, sid, role, frame, reimport=False):
        """Dépose une source : copie vérifiée de ses nouveaux fichiers dans le dépôt."""
        s = self._sources.get(sid)
        if not s or s["status"] != "prête":
            return {"ok": False, "msg": "source pas prête"}
        j = self._jobs.get(sid)
        if j and j.state["running"]:
            return {"ok": False, "msg": "dépôt déjà en cours"}
        role = "cam" if role == "cam" else "fpv"
        frame = core.clean(frame).upper()
        if role == "fpv" and not frame:
            return {"ok": False, "msg": "choisis la frame"}
        pending = self._pending()
        todo = [dict(m, force=bool(m["imported"])) for m in s["media"]
                if m["key"] not in pending and (reimport or not m["imported"])]
        if not todo:
            return {"ok": False, "msg": "rien de nouveau à déposer"}
        need = sum(m["size"] for m in todo)
        base = self._depot.base()
        free = core.disk_free(base)
        if free and free < need * 1.02 + 200e6:
            return {"ok": False, "msg": f"pas assez de place sur le disque des rushs ({round(free / 1e9, 1)} Go libres)"}
        if s.get("serial") and role == "fpv":
            self._cfg.data["volume_frames"][s["serial"]] = frame
        if role == "cam":
            self._cfg.data["cam_mount"] = frame
        self._cfg.save()
        try:
            man = self._depot.create(s, role, frame)
        except Exception as e:
            return {"ok": False, "msg": str(e)[:200]}
        job = core.Depositor(self._depot, man, todo)
        self._jobs[sid] = job
        job.start()
        return {"ok": True}

    def stop_deposit(self, sid):
        j = self._jobs.get(sid)
        if j:
            j.stop()
        return True

    def list_deposits(self):
        run = self._running()
        out = []
        for d in self._load_deps().values():
            info = self._summ(d)
            if d["did"] in run:
                info["status"] = "en cours"
            elif d["status"] == "en cours":     # appli fermée pendant un dépôt
                info["status"] = "incomplet"
            info.update(role=d["role"], frame=d["frame"], created=d["created"], errors=d["errors"], did=d["did"])
            out.append(info)
        return sorted(out, key=lambda x: x["created"])

    def set_deposit_role(self, sid, role, frame):
        d = self._load_deps().get(sid)
        if not d:
            return False
        role = "cam" if role == "cam" else "fpv"
        self._depot.set_role(d["did"], role, core.clean(frame).upper())
        self._load_deps(force=True)
        return True

    def _summ(self, s):
        med = s["media"]
        days = {}
        for m in med:
            d = days.setdefault(m["day"], {"day": m["day"], "count": 0, "new": 0, "first": m["start"], "last": m["end"]})
            d["count"] += 1
            d["new"] += 0 if m["imported"] else 1
            d["first"] = min(d["first"], m["start"]); d["last"] = max(d["last"], m["end"])
        return ({k: s.get(k) for k in ("id", "root", "letter", "label", "serial", "kind", "status", "progress", "manual", "frame")}
                | {"auto": s.get("auto")}
                | {"count": len(med), "new": sum(1 for m in med if not m["imported"]),
                   "bytes": sum(m["size"] for m in med), "days": sorted(days.values(), key=lambda d: d["day"]),
                   "duration": sum(m["duration"] for m in med)})

    def get_media(self, sid):
        s = self._src(sid)
        return s["media"] if s else []

    def get_thumbs(self, sid, mid, full=True):
        """full=False : une vignette rapide ; full=True : 6 images pour le survol."""
        key = (sid, mid, bool(full))
        if key in self._thumb_cache:
            return self._thumb_cache[key]
        s = self._src(sid)
        m = next((x for x in (s["media"] if s else []) if x["id"] == mid), None)
        if not m:
            return []
        r = core.thumbs(m, 6 if full else 1)
        if r:
            self._thumb_cache[key] = r
        return r

    def open_feedback(self, diag=""):
        """Ouvre le formulaire de retours dans le navigateur, rapport de diagnostic pré-rempli."""
        import webbrowser, urllib.parse
        url = FEEDBACK_URL
        if diag:
            url += "?usp=pp_url&entry." + FEEDBACK_DIAG_ENTRY + "=" + urllib.parse.quote(str(diag)[:1500])
        webbrowser.open(url)
        return True

    def thumb_errors(self):
        return {"ffmpeg": core.tool("ffmpeg") or "", "errors": list(core.THUMB_ERRORS)}

    # ------------------------------------------------ plan
    def make_plan(self, payload):
        """payload: {sources:[{id, role:'fpv'|'cam', frame}], days:{jour:{spot,session}}, cats:{mid:cat},
        reimport: bool, only_days:[...]}"""
        items = []
        only = set(payload.get("only_days") or [])
        for src in payload.get("sources", []):
            s = self._src(src["id"])
            if not s:
                continue
            frame = core.clean(src.get("frame", "")).upper()
            if s.get("serial") and frame and src.get("role") == "fpv":
                self._cfg.data["volume_frames"][s["serial"]] = frame
            if src.get("role") == "cam":
                self._cfg.data["cam_mount"] = frame
            for m in s["media"]:
                if only and m["day"] not in only:
                    continue
                it = dict(m, role=src.get("role", "fpv"), frame=frame, cat=payload.get("cats", {}).get(m["id"], ""))
                if payload.get("reimport"):
                    it["imported"] = None
                items.append(it)
        self._cfg.save()
        self._plan = core.build_plan(self._cfg, items, payload.get("days", {}), self._index, payload.get("camframes", {}),
                                     sessions=payload.get("sessions"))
        self._plan_meta = {"payload": payload, "items": len(items)}
        summ = core.plan_summary(self._cfg, self._plan)
        # appariement visible dans l'interface
        summ["pairs"] = {}
        return summ

    def pairing(self, payload):
        """Vols et appariement, pour l'écran de tri (vols déjà importés compris)."""
        items = []
        for src in payload.get("sources", []):
            s = self._src(src["id"])
            if not s:
                continue
            for m in s["media"]:
                it = dict(m, role=src.get("role", "fpv"), frame=core.clean(src.get("frame", "")).upper())
                if payload.get("reimport"):
                    it["imported"] = None
                items.append(it)
        cats = dict(payload.get("cats", {}))
        cats["__defs__"] = self._cfg.data["categories"]
        folders = {f["name"]: (f.get("folder") or f["name"]) for f in self._cfg.data["frames"]}
        sess_of = core.sessions_to_days(payload.get("sessions"))[1] if payload.get("sessions") else None
        fpv, cam = core.assign(items, self._index, payload.get("camframes", {}), cats, folders=folders, sess_of=sess_of)
        nofly = sorted({c["day"] for c in cam if not c["day_has_flights"]})
        return {"fpv": [{k: m[k] for k in ("id", "start", "end", "day", "vol", "frame", "name", "duration")} for m in fpv],
                "cam": [{k: m.get(k) for k in ("id", "start", "end", "day", "vol", "vol_frame", "vol_known", "vol_folder", "late", "frame", "name", "kind", "suggest", "mount",
                                               "duration", "video")} for m in cam],
                "nofly_days": nofly}

    def known_days(self, days):
        """Spot et mot-clé déjà utilisés pour ces jours (vols déjà importés), pour pré-remplir la session."""
        out = {}
        for e in self._index.flights(set(days)):
            out.setdefault(e["day"], {"spot": e.get("spot", ""), "session": e.get("session", ""), "frames": []})
            if e.get("frame") and e["frame"] not in out[e["day"]]["frames"]:
                out[e["day"]]["frames"].append(e["frame"])
        return out

    # ------------------------------------------------ copie
    def start_copy(self):
        if not self._plan:
            return False
        pl = self._plan_meta.get("payload", {})
        for s in pl.get("days", {}).values():
            self._cfg.use_spot(s.get("spot", ""))
        for s in pl.get("sessions") or []:
            for sp in s.get("spots", []):
                self._cfg.use_spot(sp)
        self._cfg.save()
        self._copier = core.Copier(self._plan, self._index)
        self._copier.start()
        return True

    def copy_status(self):
        if not self._copier:
            return None
        st = dict(self._copier.state)
        st["results"] = st["results"][-400:]
        return st

    def stop_copy(self):
        if self._copier:
            self._copier.stop()
        return True

    def finish_import(self):
        if not self._copier:
            return None
        st = self._copier.state
        res = st["results"]
        ok = [r for r in res if r["status"] == "vérifié"]
        payload = self._plan_meta.get("payload", {})
        folders = sorted({p["session_dir"] for p in self._plan})
        srcs = [self._src(s["id"]) for s in payload.get("sources", [])]
        item = {"date": datetime.now().isoformat(timespec="seconds"), "folders": folders,
                "days": payload.get("days", {}), "sessions": payload.get("sessions", []),
                "frames": sorted({core.clean(s.get("frame", "")).upper() for s in payload.get("sources", []) if s.get("frame")}),
                "sources": [s["label"] for s in srcs if s],
                "verified": len(ok), "skipped": sum(1 for r in res if r["status"] == "ignoré"),
                "errors": sum(1 for r in res if r["status"] in ("erreur", "arrêté")),
                "bytes": sum(p["size"] for p in self._plan if not p["skip"]), "cleared": False}
        if ok or item["errors"]:
            self._history.add(item)
        if ok and not item["errors"]:
            try:
                os.remove(self._draft_path())      # rangement fait : le brouillon ne sert plus
            except OSError:
                pass
        try:
            self._depot.mark_ranged(self._plan, res)
        except Exception:
            traceback.print_exc()
        self._load_deps(force=True)
        # cartes encore branchées : relues, pour voir ce qui est maintenant rangé
        for sid, src in list(self._sources.items()):
            j = self._jobs.get(sid)
            if j and not j.state["running"]:
                self._jobs.pop(sid, None)
            if src["status"] == "prête":
                self.rescan(sid)
        return item

    # ------------------------------------------------ brouillon (saisies en cours)
    def _draft_path(self):
        return os.path.join(core.app_dir(), "brouillon.json")

    def save_draft(self, data):
        """Spots, mot-clé de session, catégories et frames choisis : gardés tant que le rangement n'est pas fait,
        même si on ferme l'appli ou qu'on la met à jour."""
        try:
            d = {"sessions": [{"days": [str(x) for x in s.get("days", [])][:60],
                               "spots": [core.clean(x).upper() for x in s.get("spots", [])][:10],
                               "session": core.clean(s.get("session", ""))[:40]} for s in (data or {}).get("sessions", [])][:100],
                 "cats": {str(k): str(v)[:40] for k, v in ((data or {}).get("cats") or {}).items()},
                 "camframes": {str(k): core.clean(v).upper() for k, v in ((data or {}).get("camframes") or {}).items()}}
            core.write_json(self._draft_path(), d)
            return True
        except Exception:
            traceback.print_exc()
            return False

    def get_draft(self):
        return core.read_json(self._draft_path(), None)

    def get_history(self):
        return self._history.items


def _debloquer_dll():
    """Exe dézippé depuis Internet : Windows marque chaque fichier « venant d'Internet »
    et .NET refuse alors de charger Python.Runtime.dll (erreur pythonnet au lancement).
    On enlève cette marque sur les fichiers livrés avec l'appli, comme « Débloquer »."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    for racine, _, fichiers in os.walk(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))):
        for f in fichiers:
            if f.lower().endswith((".dll", ".pyd", ".exe")):
                try:
                    os.remove(os.path.join(racine, f) + ":Zone.Identifier")
                except OSError:
                    pass


def main():
    _debloquer_dll()
    if core.MAC:
        core.macos.no_lan_lookup()
    import webview
    api = Api()
    ui = core.resource("ui", "index.html")
    # taille : 1280×760 × échelle choisie, réduite si l'écran est trop petit
    scale = float(api._cfg.data.get("ui_scale", 1.2) or 1)
    try:
        if core.MAC:
            w, h = core.macos.screen_room()
            scale = max(0.8, min(scale, (w - 20) / 1280, (h - 40) / 760))
        else:
            sc = webview.screens[0]
            scale = max(0.8, min(scale, (sc.width - 40) / 1280, (sc.height - 110) / 760))
    except Exception:
        pass
    scale = round(scale, 3)
    api._zoom = scale
    bord = (0, core.macos.title_height()) if core.MAC else (16, 39)   # cadre de la fenêtre autour du contenu
    win = webview.create_window("TRANSFER-O-MATIC 3000", url=ui, js_api=api,
                                width=int(1280 * scale) + bord[0], height=int(760 * scale) + bord[1],
                                resizable=False, background_color="#ECE9E3")
    api._window = win
    # icône : .ico sous Windows (fenêtre + barre des tâches), png ailleurs (Dock du Mac)
    icone = core.resource("icone", "icone.ico" if os.name == "nt" else "icone-1024.png")
    if os.name == "nt" and not getattr(sys, "frozen", False):
        try:   # lancé avec lancer.bat : sa propre case dans la barre des tâches, pas celle de Python
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KRIV.TransferOMatic3000")
        except Exception:
            pass
    import inspect
    opts = {"icon": icone} if "icon" in inspect.signature(webview.start).parameters else {}
    webview.start(debug="--debug" in sys.argv, **opts)


if __name__ == "__main__":
    main()
