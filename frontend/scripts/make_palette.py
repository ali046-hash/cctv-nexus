"""Generates src/theme/palette.css: the colour variables of the two interface themes.

    python frontend/scripts/make_palette.py

Every Tailwind colour the pages use (slate, amber, emerald, red, ...) is a CSS variable, so the same
markup follows the chosen theme. "Açık" (light, the default) keeps Tailwind's own scales (amber is a
softer gold). "Gece Modu" (night) mirrors each scale (50 <-> 950, 100 <-> 900, ...): a light tint used
as a background becomes a deep one, a dark shade used for text becomes a light one, so contrast is
kept; its neutral scale is a charcoal grey like the earlier night mode.

Lines have their own scale (--c-line-*): `border-slate-*` and `divide-slate-*` use it, so table and
card lines are clearly visible in both themes while slate backgrounds stay as they are."""
from pathlib import Path

SHADES = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]
TW = {
    "slate": "f8fafc f1f5f9 e2e8f0 cbd5e1 94a3b8 64748b 475569 334155 1e293b 0f172a 020617",
    "amber": "fbf7ec f5ecd2 ead7a4 dfc176 d4ac4f c19434 a07a26 7f601f 5f481a 423214 261c0a",  # gold
    "yellow": "fefce8 fef9c3 fef08a fde047 facc15 eab308 ca8a04 a16207 854d0e 713f12 422006",
    "orange": "fff7ed ffedd5 fed7aa fdba74 fb923c f97316 ea580c c2410c 9a3412 7c2d12 431407",
    "red": "fef2f2 fee2e2 fecaca fca5a5 f87171 ef4444 dc2626 b91c1c 991b1b 7f1d1d 450a0a",
    "rose": "fff1f2 ffe4e6 fecdd3 fda4af fb7185 f43f5e e11d48 be123c 9f1239 881337 4c0519",
    "pink": "fdf2f8 fce7f3 fbcfe8 f9a8d4 f472b6 ec4899 db2777 be185d 9d174d 831843 500724",
    "emerald": "ecfdf5 d1fae5 a7f3d0 6ee7b7 34d399 10b981 059669 047857 065f46 064e3b 022c22",
    "sky": "f0f9ff e0f2fe bae6fd 7dd3fc 38bdf8 0ea5e9 0284c7 0369a1 075985 0c4a6e 082f49",
    "indigo": "eef2ff e0e7ff c7d2fe a5b4fc 818cf8 6366f1 4f46e5 4338ca 3730a3 312e81 1e1b4b",
    "violet": "f5f3ff ede9fe ddd6fe c4b5fd a78bfa 8b5cf6 7c3aed 6d28d9 5b21b6 4c1d95 2e1065",
    "purple": "faf5ff f3e8ff e9d5ff d8b4fe c084fc a855f7 9333ea 7e22ce 6b21a8 581c87 3b0764",
}
FAMILIES = list(TW)

# name: (slate scale 50..950, white = card surface, app background, gold accent, gold text on it, focus)
# Açık (light): slate-400/500 (secondary text) and the gold used as text are a little darker
# than Tailwind's so they reach 4.5:1 on the light page background as well as on white cards
LIGHT_SLATE = TW["slate"].split()
LIGHT_SLATE[4] = "677385"
LIGHT_SLATE[5] = "5b6578"
LIGHT_GOLD = TW["amber"].split()
LIGHT_GOLD[6] = "8a6516"
LIGHT_GOLD[7] = "6f5214"
THEMES = {
    "light-pro": dict(
        label="Açık", dark=False,
        slate=LIGHT_SLATE, amber=LIGHT_GOLD, white="ffffff", bg="eef1f6", bg2="e6eaf2",
        gold="b8892b", gold2="d4ac4f", gold_text="8a6516", on_gold="1b1406", focus="1d4ed8", sidebar="0b1324", sidebar2="0f1a31",
        # lines: two steps darker than Tailwind's slate up to 400, then slate itself
        line="e2e8f0 d0d7e1 bfc8d4 a3aebe 8a96a8 5b6578 475569 334155 1e293b 0f172a 020617".split(),
        border="c9d1dc", border_strong="9eaabb", input="b4bfcd"),
    "night": dict(
        label="Gece Modu", dark=True,
        slate="2b2e35 32353d 3f434c 50545e 9a9ea8 a7abb4 bcc0c8 d0d3d9 e2e4e8 f0f1f3 f9f9fa".split(),
        white="26292f", bg="1d1f24", bg2="202228", gold="d0aa4f", gold2="e6c97f", on_gold="1b1406", focus="7aa2f7",
        sidebar="0b1324", sidebar2="0f1a31",
        line="30333a 3a3d45 474b54 585c66 70747f 8a8e98 a3a7b0 bcc0c8 d0d3d9 e2e4e8 f9f9fa".split(),
        border="43464f", border_strong="5d616b", input="555963"),
}


def rgb(h: str) -> str:
    return f"{int(h[0:2], 16)} {int(h[2:4], 16)} {int(h[4:6], 16)}"


def hsl(h: str) -> str:
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    mx, mn = max(r, g, b), min(r, g, b)
    light = (mx + mn) / 2
    if mx == mn:
        hue = sat = 0.0
    else:
        d = mx - mn
        sat = d / (2 - mx - mn) if light > 0.5 else d / (mx + mn)
        hue = ((g - b) / d + (6 if g < b else 0)) if mx == r else ((b - r) / d + 2) if mx == g else ((r - g) / d + 4)
        hue *= 60
    return f"{hue:.0f} {sat * 100:.0f}% {light * 100:.0f}%"


def scale(name: str, t: dict) -> list:
    if name == "slate":
        return t["slate"]
    if name in t and isinstance(t[name], list):  # a theme's own scale (light gold)
        return t[name]
    base = TW[name].split()
    if not t["dark"]:
        return base
    return list(reversed(base))


def block(selector: str, t: dict, scales_only: bool = False) -> str:
    s = t["slate"]
    lines = [f"{selector} {{"]
    lines.append(f"  color-scheme: {'dark' if t['dark'] else 'light'};")
    lines.append(f"  --c-white: {rgb(t['white'])};")
    lines.append("  --c-black: 0 0 0;")
    for fam in FAMILIES:
        for shade, value in zip(SHADES, scale(fam, t)):
            lines.append(f"  --c-{fam}-{shade}: {rgb(value)};")
    for shade, value in zip(SHADES, t["line"]):
        lines.append(f"  --c-line-{shade}: {rgb(value)};")
    if scales_only:
        lines.append("}")
        return "\n".join(lines)
    text, muted = s[9], s[5]
    if not t["dark"]:
        text, muted = "0f172a", "5b6578"
    border = t["border"]
    tokens = {
        "background": t["bg"], "foreground": text, "card": t["white"], "card-foreground": text,
        "popover": t["white"], "popover-foreground": text, "primary": t["gold"], "primary-foreground": t["on_gold"],
        "secondary": s[1] if t["dark"] else "eef1f6", "secondary-foreground": text, "muted": s[1] if t["dark"] else "f1f4f8",
        "muted-foreground": muted, "accent": s[1] if t["dark"] else "f1f4f8", "accent-foreground": text,
        "destructive": "ef4444" if t["dark"] else "dc2626", "destructive-foreground": "ffffff", "border": border,
        "input": t["input"], "ring": t["focus"],
    }
    for k, v in tokens.items():
        lines.append(f"  --{k}: {hsl(v)};")
    nx = {
        "bg": t["bg"], "bg-2": t["bg2"], "surface": t["white"], "surface-2": s[0] if t["dark"] else "f6f8fb",
        "surface-3": s[1] if t["dark"] else "eef2f7", "border": border, "border-strong": t["border_strong"],
        "text": text, "text-2": s[6] if t["dark"] else "334155", "muted": muted, "gold": t["gold"], "gold-2": t["gold2"],
        "gold-text": t.get("gold_text", t["gold"]),
        "on-gold": t["on_gold"], "focus": t["focus"], "sidebar": t["sidebar"], "sidebar-2": t["sidebar2"],
        "row-hover": s[1] if t["dark"] else "f3f6fa", "zebra": s[0] if t["dark"] else "f8fafc",
    }
    for k, v in nx.items():
        lines.append(f"  --nx-{k}: {rgb(v)};")
    lines.append("}")
    return "\n".join(lines)


def main():
    out = ["/* Generated by frontend/scripts/make_palette.py: do not edit by hand. */"]
    out.append(block(':root,\n[data-theme="light-pro"]', THEMES["light-pro"]))
    for name, t in THEMES.items():
        if name != "light-pro":
            out.append(block(f'[data-theme="{name}"]', t))
    # The sidebar and the sign-in screen are dark by design in every theme: the original colour
    # scales there (white is white), while the theme's own gold and sidebar tones still apply
    fixed = dict(THEMES["light-pro"], slate=TW["slate"].split(), amber=TW["amber"].split(), line=TW["slate"].split())
    out.append(block(".nx-fixed-palette", fixed, scales_only=True).replace("color-scheme: light;", "color-scheme: dark;"))
    target = Path(__file__).resolve().parents[1] / "src" / "theme" / "palette.css"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print(f"{target}: {len(THEMES)} themes")


if __name__ == "__main__":
    main()
