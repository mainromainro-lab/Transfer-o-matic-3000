"""Fabrique les icônes de l'appli à partir du logo dégradé (icone/logo-tom3000-degrade.svg).
À relancer seulement si le logo change :  python icone/fabriquer_icones.py   (demande Pillow)
Produit : icone.ico (Windows, 16 à 256 px), icone.icns + icone-1024.png (Mac)."""
import sys, os, re, base64, io
from PIL import Image, ImageDraw
ICI = os.path.dirname(os.path.abspath(__file__))
_svg = open(os.path.join(ICI, "logo-tom3000-degrade.svg"), encoding="utf-8").read()
_b64 = re.search(r'href="data:image/\w+;base64,([^"]+)"', _svg).group(1)
grad = Image.open(io.BytesIO(base64.b64decode(_b64))).convert("RGB").resize((900,900), Image.LANCZOS)
out = ICI
# formes du logo (coordonnées viewBox 100x100), placées à translate(100,100) scale(7) dans 900x900
POLYS = [
 [(44.12,0.0),(28.46,0.0),(28.46,17.38),(11.08,0.0),(0.0,11.08),(17.38,28.46),(0.0,28.46),(0.0,44.12),(28.46,44.12),(44.12,44.12),(44.12,28.46)],
 [(55.88,0.0),(55.88,28.46),(55.88,44.12),(71.54,44.12),(100.0,44.12),(100.0,28.46),(82.62,28.46),(100.0,11.08),(88.92,0.0),(71.54,17.38),(71.54,0.0)],
 [(67.02,96.41),(96.41,67.02),(85.33,55.94),(76.17,65.09),(66.95,55.88),(55.88,66.95),(65.09,76.17),(55.94,85.33)],
 [(44.12,55.88),(28.46,55.88),(0.0,55.88),(0.0,71.54),(17.38,71.54),(0.0,88.92),(11.08,100.0),(28.46,82.62),(28.46,100.0),(44.12,100.0),(44.12,71.54)],
 [(74.5,100.0),(100.0,100.0),(100.0,74.5)],
]
IVORY=(244,242,238,255)
SS=8
def logo_layer(h):
    """logo dégradé carré de h px, fond transparent"""
    H=h*SS; W=H; k=H/100
    mask=Image.new("L",(W,H),0); d=ImageDraw.Draw(mask)
    for p in POLYS: d.polygon([(x*k,y*k) for x,y in p],fill=255)
    # dégradé : même cadrage que dans le SVG (zone 100..800 de l'image 900)
    g=grad.crop((100,100,800,800)).resize((W,H),Image.LANCZOS).convert("RGBA")
    g.putalpha(mask)
    return g.resize((h,h),Image.LANCZOS)
def tile(S, body, radius, logo_h, bg=IVORY):
    """S: taille finale ; body: taille du carré ivoire ; radius: arrondi (fraction de body)"""
    big=Image.new("RGBA",(S*SS,S*SS),(0,0,0,0))
    b=body*SS; o=(S*SS-b)//2
    ImageDraw.Draw(big).rounded_rectangle((o,o,o+b-1,o+b-1),radius=int(b*radius),fill=bg)
    img=big.resize((S,S),Image.LANCZOS)
    L=logo_layer(logo_h)
    img.alpha_composite(L,((S-L.width)//2,(S-L.height)//2))
    return img
# Windows : carré ivoire presque plein cadre, logo grand pour rester lisible en petit
win={}
for S in (16,20,24,32,40,48,64,96,128,256):
    body=S if S<=32 else round(S*0.94)
    lh=round(S*(0.86 if S<=24 else 0.80 if S<=48 else 0.74))
    win[S]=tile(S,body,0,lh)
win[256].save(f"{out}/icone.ico",format="ICO",sizes=[(s,s) for s in sorted(win)],append_images=[win[s] for s in sorted(win) if s!=256])
# Mac : grille Apple 1024 (carré 824, sans arrondi, logo ~ 55 %)
mac=tile(1024,824,0,460)
mac.save(f"{out}/icone-1024.png")
mac.save(f"{out}/icone.icns",format="ICNS")
print("Icônes fabriquées dans", out)
