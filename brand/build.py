"""Rebuild Granary's logo files. Needs: pip install fonttools brotli resvg-py
Run from the repository root: python brand/build.py"""
from pathlib import Path

import resvg_py
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

WEB, HERE = Path("app/static/brand"), Path("brand")
CHARCOAL, CREAM, LAMP, BLACK = "#1b1f24", "#f3efe4", "#ffc93c", "#000"


def lantern(line, flame):
    """The full mark, on a 64 grid."""
    return (f'<g fill="none" stroke="{line}"><path stroke-width="2.6" d="M13 13C13-1.500 51-1.500 51 13"/>'
            f'<path stroke-width="3.6" d="M19 51H11V18Q11 13.500 15.500 13.500H26M45 51H53V18Q53 13.500 48.500 13.500H38"/>'
            f'<path stroke-width="3.2" d="M25 45C17 37 18 27 24.500 21.500H39.500C46 27 47 37 39 45Z"/></g>'
            f'<path fill="{line}" d="M27 9H37V12L42 20H22L27 12ZM21 46.500H43L47 55H17ZM13 57H51V62.500H13Z"/>'
            f'<path fill="{flame}" d="M32 23.500C38 30 38 37.500 32 43.500C26 37.500 26 30 32 23.500Z"/>')


def small(line, flame):
    """Simplified for 32 px and below, on a 32 grid: no side tubes, bigger flame."""
    return (f'<path fill="none" stroke="{line}" stroke-width="2" d="M8.500 9C8.500 1 23.500 1 23.500 9"/>'
            f'<path fill="none" stroke="{line}" stroke-width="2.4" d="M10.500 13C6 17 6 21.500 10 25.500H22C26 21.500 26 17 21.500 13Z"/>'
            f'<path fill="{line}" d="M12 7H20L23.500 12.500H8.500ZM7 27H25V30.500H7Z"/>'
            f'<path fill="{flame}" d="M16 13.500C20.500 18 20.500 21.500 16 25C11.500 21.500 11.500 18 16 13.500Z"/>')


def wordmark(fill, height, x, y):
    """GRANARY as outlines, so it never depends on an installed font."""
    font = TTFont(WEB / "big-shoulders-800.woff2")
    if "fvar" in font:
        font = instantiateVariableFont(font, {a.axisTag: 800 if a.axisTag == "wght" else a.defaultValue for a in font["fvar"].axes})
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    k = height / font["OS/2"].sCapHeight
    out = ""
    for ch in "GRANARY":
        pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
        glyphs[cmap[ord(ch)]].draw(TransformPen(pen, (k, 0, 0, -k, x, y)))
        out += pen.getCommands()
        x += glyphs[cmap[ord(ch)]].width * k + height * .02
    return f'<path fill="{fill}" d="{out}"/>', x


def save(path, w, h, body, title="Granary"):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" width="{w:g}" height="{h:g}"><title>{title}</title>{body}</svg>'
    path.write_text(svg + "\n")
    return svg


def png(path, svg, size):
    path.write_bytes(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=size)))


def logo(path, line, flame):
    word, end = wordmark(line, 40, 76, 53)
    return save(path, round(end + 2), 64, lantern(line, flame) + word)


logo(WEB / "logo.svg", CREAM, LAMP)              # on dark
logo(HERE / "logo-on-light.svg", CHARCOAL, CHARCOAL)
logo(HERE / "logo-black.svg", BLACK, BLACK)      # one-color print
save(WEB / "mark.svg", 64, 64, lantern(CREAM, LAMP))
save(WEB / "mark-black.svg", 64, 64, lantern(BLACK, BLACK))
save(WEB / "favicon.svg", 32, 32, f'<rect width="32" height="32" rx="6" fill="{CHARCOAL}"/><g transform="translate(2.5 2.2) scale(.845)">{small(CREAM, LAMP)}</g>')


def tile(scale, radius=0):
    o = (64 - 64 * scale) / 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="{radius}" fill="{CHARCOAL}"/>'
            f'<g transform="translate({o} {o}) scale({scale})">{lantern(CREAM, LAMP)}</g></svg>')


png(WEB / "icon-192.png", tile(.74, 13), 192)
png(WEB / "icon-512.png", tile(.74, 13), 512)
png(WEB / "icon-maskable-512.png", tile(.58), 512)
png(WEB / "apple-touch-icon.png", tile(.7), 180)
word, end = wordmark(CREAM, 40, 76, 53)
k = 760 / end
png(HERE / "social-preview.png", f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 640"><rect width="1280" height="640" fill="{CHARCOAL}"/>'
    f'<g transform="translate({(1280 - end * k) / 2} {(640 - 64 * k) / 2}) scale({k})">{lantern(CREAM, LAMP)}{word}</g></svg>', 1280)
