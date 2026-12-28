"""Machine de compilation : passe l'écran virtuel à la plus grande taille (sinon 1024×768, plus petit qu'un vrai Mac)."""
import Quartz as Q
d = Q.CGMainDisplayID()
modes = [m for m in Q.CGDisplayCopyAllDisplayModes(d, None) or [] if Q.CGDisplayModeGetWidth(m) <= 1920]
m = max(modes, key=lambda m: Q.CGDisplayModeGetWidth(m) * Q.CGDisplayModeGetHeight(m))
print("tailles :", sorted({(Q.CGDisplayModeGetWidth(x), Q.CGDisplayModeGetHeight(x)) for x in modes}))
e, c = Q.CGBeginDisplayConfiguration(None)
Q.CGConfigureDisplayWithDisplayMode(c, d, m, None)
print("choisie :", Q.CGDisplayModeGetWidth(m), Q.CGDisplayModeGetHeight(m), "->", Q.CGCompleteDisplayConfiguration(c, Q.kCGConfigureForSession))
