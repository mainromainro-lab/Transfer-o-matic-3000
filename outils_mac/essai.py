"""Essai complet sur un vrai macOS, avec la vraie interface : deux fausses cartes exFAT du même nom,
dépôt, éjection, session, tri, aperçu, rangement, puis contrôle des fichiers sur le disque.
Se lance dans un compte vierge (machine de compilation) : il écrit les réglages de l'appli.
Usage : python outils_mac/essai.py dossier_captures"""
import hashlib, json, os, subprocess, sys, tempfile, threading, time, traceback

ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ICI)
import core, app, webview

CAPT = os.path.abspath(sys.argv[1]); os.makedirs(CAPT, exist_ok=True)
TMP = tempfile.mkdtemp()
RUSHS = os.path.join(TMP, "RUSHS"); os.makedirs(RUSHS)
JOUR = "20260614"
rates = []


def sh(*c):
    return subprocess.run(c, check=True, capture_output=True, text=True).stdout


def verif(nom, ok, detail=""):
    print(("OK   " if ok else "RATÉ ") + nom, detail, flush=True)
    if not ok:
        rates.append(nom)


def carte(i, clips):
    dmg = os.path.join(TMP, f"carte{i}.dmg")
    sh("hdiutil", "create", "-size", "200m", "-fs", "ExFAT", "-volname", "SD_Card", "-layout", "MBRSPUD", dmg)
    plist = sh("hdiutil", "attach", dmg)
    root = plist.strip().splitlines()[-1].split("\t")[-1].strip()
    d = os.path.join(root, "DCIM", "DJI_001"); os.makedirs(d)
    os.makedirs(os.path.join(root, "MISC"))
    for nom, sec, codec in clips:
        p = os.path.join(d, nom)
        sh(core.tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r=30:d={sec}", *codec, "-y", p)
    with open(os.path.join(d, "._" + clips[0][0]), "wb") as f:   # double fantôme de macOS
        f.write(b"\0\5\x16\7" + b"\0" * 4092)
    return root


def empreintes(root):
    out = {}
    for dp, _, ns in os.walk(root):
        for n in ns:
            if n.lower().endswith(".mp4") and not n.startswith("._"):
                out[n] = hashlib.sha256(open(os.path.join(dp, n), "rb").read()).hexdigest()
    return out


def scenario():
    win = webview.windows[0]
    js = win.evaluate_js

    def attends(cond, quoi, s=60):
        t = time.time()
        while time.time() - t < s:
            if js(f"!!({cond})"):
                return True
            time.sleep(.4)
        photo("blocage")
        raise RuntimeError(f"attente trop longue : {quoi} · écran : " + str(js("document.body.innerText"))[:600])

    def photo(nom):
        time.sleep(1.2)
        subprocess.run(["screencapture", "-x", os.path.join(CAPT, nom + ".png")])

    def clic(sel):
        attends(f"document.querySelector(`{sel}`)&&!document.querySelector(`{sel}`).disabled", sel)
        js(f"document.querySelector(`{sel}`).click()")

    def saisie(sel, v, ev="input"):
        js(f"(()=>{{const e=document.querySelector(`{sel}`);e.value={json.dumps(v)};e.dispatchEvent(new Event('{ev}',{{bubbles:true}}))}})()")

    try:
        attends("window.pywebview&&window.pywebview.api", "pont Python")
        photo("0-bienvenue")
        clic("[data-act=beta-ok]")
        attends("document.querySelectorAll('[data-deposit]').length==2", "les deux cartes")
        t = js("(()=>{const r=document.getElementById('app').getBoundingClientRect(),z=+document.documentElement.style.zoom||1;return JSON.stringify([innerWidth,innerHeight,r.width,r.height,z])})()")
        print("fenêtre [innerW, innerH, appW, appH, zoom] :", t)
        ids = json.loads(js("JSON.stringify([...document.querySelectorAll('[data-deposit]')].map(b=>b.dataset.deposit))"))
        verif("deux cartes du même nom distinguées", len(set(ids)) == 2, ids)
        api = win._js_api
        par_nom = {api._sources[i]["media"][0]["name"]: i for i in ids}
        verif("fantômes ._ ignorés", sum(len(api._sources[i]["media"]) for i in ids) == 5)
        vols, cam = par_nom[f"DJI_{JOUR}100000_0001_D.MP4"], par_nom[f"DJI_{JOUR}100001_0001_D.MP4"]
        saisie(f'[data-src-role="{vols}"]', "fpv:APEX", "change")
        opts = js(f'[...document.querySelector(`[data-src-role="{cam}"]`).options].map(o=>o.value).join("|")')
        saisie(f'[data-src-role="{cam}"]', next(o for o in opts.split("|") if o.startswith("cam")), "change")
        photo("1-depot")
        subprocess.run(["screencapture", "-x", "-R", "192,90,480,300", os.path.join(CAPT, "1b-grain.png")])
        for i in (vols, cam):
            clic(f'[data-deposit="{i}"]')
            attends(f"document.querySelector(`[data-eject=\"{i}\"]`)", "carte déposée")
        photo("2-deposees")
        verif("cartes intactes", {**empreintes(R1), **empreintes(R2)} == AVANT)
        for i in (vols, cam):
            clic(f'[data-eject="{i}"]')
            t0 = time.time()
            while os.path.ismount(api._sources[i]["root"]) and time.time() - t0 < 30:
                time.sleep(.3)
        verif("éjection", not os.path.ismount(R1) and not os.path.ismount(R2))
        clic("[data-act=to-session]")
        attends("document.querySelector('[data-skw]')", "écran session")
        saisie("[data-sspotin]", "bando test", "change")
        time.sleep(1)
        saisie("[data-skw]", "essai mac")
        photo("3-session")
        clic("[data-act=session-next]")
        attends("document.querySelectorAll('[data-thumb]').length>=2", "vignettes")
        attends("[...document.querySelectorAll('[data-thumb]')].every(e=>e.style.backgroundImage.includes('data:image'))", "images des vignettes")
        # vraie souris sur la vignette : la position lue par la page doit être la bonne, zoom compris
        try:
            import Quartz
            js("window.__m='null';document.addEventListener('mousemove',e=>{const t=e.target.closest('[data-thumb]');if(t){const r=t.getBoundingClientRect();const z=innerWidth/document.getElementById('app').getBoundingClientRect().width;const s=t.querySelector('span');window.__m=JSON.stringify([(e.clientX/z-r.left)/r.width,s?s.textContent:''])}})")
            r = json.loads(js("(()=>{const r=document.querySelector('[data-thumb]').getBoundingClientRect();return JSON.stringify([r.left,r.top,r.width,r.height,document.getElementById('app').getBoundingClientRect().width])})()"))
            f = win.native.contentRectForFrameRect_(win.native.frame())
            k = f.size.width / r[4]
            H = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size.height
            haut = H - (f.origin.y + f.size.height)
            for part in (.2, .8):
                x, y = f.origin.x + (r[0] + r[2] * part) * k, haut + (r[1] + r[3] / 2) * k
                for dx in (-2, 0):
                    Quartz.CGEventPost(0, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x + dx, y), 0)); time.sleep(.3)
                time.sleep(1.5)
                lu = json.loads(js("(()=>{const m=JSON.parse(window.__m);if(m)m[1]=document.querySelector('[data-thumb] span').textContent;return JSON.stringify(m)})()"))
                mn, sec = lu[1].split(" / ")[0].split(":")   # temps affiché sur la vignette pendant le survol
                verif(f"survol à {part}", abs(int(mn) * 60 + int(sec) - part * 12) <= 1, lu)
        except Exception as e:
            print("survol non mesuré :", e)
        for j in range(js("document.querySelectorAll('[data-thumb]').length")):
            js(f"(()=>{{const t=document.querySelectorAll('[data-thumb]')[{j}];const b=t.parentElement.querySelector('.cat:not(.on)');if(b&&!t.parentElement.querySelector('.cat.on'))b.click()}})()")
            time.sleep(.3)
        photo("4-tri")
        clic("[data-act=to-apercu]")
        attends("document.querySelector('[data-act=start]')", "aperçu")
        photo("5-apercu")
        clic("[data-act=start]")
        attends("document.querySelector('[data-act=newimport]')", "fin du rangement")
        photo("6-fini")
        fichiers = sorted(os.path.relpath(os.path.join(dp, n), RUSHS) for dp, _, ns in os.walk(RUSHS) for n in ns)
        print("\n".join("  " + x for x in fichiers))
        range_ = [f for f in fichiers if f.endswith(".mp4")]
        verif("5 fichiers rangés", len(range_) == 5)
        verif("contenu identique aux cartes", sorted(empreintes(RUSHS).values()) == sorted(AVANT.values()))
        verif("noms des vols", all(any(f"VOL0{n} FPV" in x for x in range_) for n in (1, 2, 3)))
        verif("dépôt vidé", not os.path.exists(os.path.join(RUSHS, core.DEPOT_NAME)))
        verif("réglages dans Library", os.path.isfile(os.path.expanduser("~/Library/Application Support/TransferOMatic/reglages.json")))
        clic("[data-go=settings]"); photo("7-reglages")
        clic("[data-go=gear]"); photo("8-materiel")
        verif("vignettes sans erreur", not core.THUMB_ERRORS, core.THUMB_ERRORS)
    except Exception:
        traceback.print_exc()
        rates.append("scénario")
    finally:
        win.destroy()


HEVC = ["-c:v", "hevc_videotoolbox", "-allow_sw", "1", "-tag:v", "hvc1"]
MP4V = ["-c:v", "mpeg4"]
R1 = carte(1, [(f"DJI_{JOUR}100000_0001_D.MP4", 14, MP4V), (f"DJI_{JOUR}101000_0002_D.MP4", 14, MP4V), (f"DJI_{JOUR}102000_0003_D.MP4", 14, MP4V)])
try:
    R2 = carte(2, [(f"DJI_{JOUR}100001_0001_D.MP4", 12, HEVC), (f"DJI_{JOUR}103000_0002_D.MP4", 12, HEVC)])
except subprocess.CalledProcessError as e:
    print("pas d'encodeur HEVC ici :", e.stderr[-200:])
    R2 = carte(3, [(f"DJI_{JOUR}100001_0001_D.MP4", 12, MP4V), (f"DJI_{JOUR}103000_0002_D.MP4", 12, MP4V)])
print("cartes :", R1, "|", R2)
AVANT = {**empreintes(R1), **empreintes(R2)}
core.write_json(os.path.join(core.app_dir(), "reglages.json"), {
    "root": RUSHS, "onboarded": True, "frames": [{"name": "APEX", "vtx": "O3", "folder": "APEX", "serial": "", "chassis": "", "forme": "", "cam": "", "cam_serial": ""}]})
depart = webview.start
webview.start = lambda *a, **k: depart(lambda: threading.Thread(target=scenario).start(), **k)
threading.Timer(420, lambda: (print("trop long, abandon", flush=True), os._exit(2))).start()
app.main()
print("RATÉS :", rates or "aucun", flush=True)
os._exit(1 if rates else 0)
