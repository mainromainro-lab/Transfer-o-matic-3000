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
# formes du logo (coordonnées viewBox 700x775), placées à translate(100,62.5) dans 900x900
POLYS = [
 [(350,0),(525,175),(454.29,245.71),(400,191.42),(400,275),(500,275),(500,375),(200,375),(200,275),(300,275),(300,191.42),(245.71,245.71),(175,175)],
 [(0,475),(300,475),(300,775),(200,775),(200,645.71),(70.71,775),(0,704.29),(129.29,575),(0,575)],
 [(700,475),(400,475),(400,775),(500,775),(500,645.71),(629.29,775),(700,704.29),(570.71,575),(700,575)],
 [(0,275),(100,275),(100,375),(0,375)],
 [(600,275),(700,275),(700,375),(600,375)],
]
IVORY=(244,242,238,255)
SS=8
def logo_layer(h):
    """logo dégradé haut de h px (largeur h*700/775), fond transparent"""
    H=h*SS; W=round(H*700/775); k=H/775
    mask=Image.new("L",(W,H),0); d=ImageDraw.Draw(mask)
    for p in POLYS: d.polygon([(x*k,y*k) for x,y in p],fill=255)
    # dégradé : même cadrage que dans le SVG (zone 100..800 x 62.5..837.5 de l'image 900)
    g=grad.crop((100,62.5,800,837.5)).resize((W,H),Image.LANCZOS).convert("RGBA")
    g.putalpha(mask)
    return g.resize((round(h*700/775),h),Image.LANCZOS)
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
    win[S]=tile(S,body,0.12 if S<=32 else 0.18,lh)
win[256].save(f"{out}/icone.ico",format="ICO",sizes=[(s,s) for s in sorted(win)],append_images=[win[s] for s in sorted(win) if s!=256])
# Mac : grille Apple 1024 (carré arrondi 824, logo ~ 60 %)
mac=tile(1024,824,0.225,500)
mac.save(f"{out}/icone-1024.png")
mac.save(f"{out}/icone.icns",format="ICNS")
print("Icônes fabriquées dans", out)
