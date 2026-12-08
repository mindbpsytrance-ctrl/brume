"""Draws Brume's panel art (layout.py) into SVGs for build_device.py: out/<name>.svg, each exactly
its cell's size, with out/cells.json (name -> [x, y, w, h] in grid units). Modeled on Macro 24's
(plaits/panel/make_panel_art.py); the drawing is our own.

  bg              the whole panel, opaque (JPEG): it covers the native controls, which still
                  take the mouse (images are not interactive)
  ptr_<KEY>_<k>   knob KEY at position k (the render's cell, opaque; flat: the pointer alone)
  led_<k>         QUALITY k's LED lit
  freeze_<s>      the FREEZE button and its LED, off (0) / on (1: LED lit, cap pressed, backlit)
  tapgate_<s>     the TAP button and the Tap gate's LED, off (0) / on (1)
  tapmask_<s>     TAP's cap over Bitwig's own (square) flash LED, a round window in its middle
  sync_<s>        the SYNC button and its LED, off (0) / on (1)
  div_<KEY>_<k>   the division k written under knob KEY (SYNC on): flat, transparent

With render/ (render_panel.py, Blender) the pieces are the 3D renders; --flat (or no render/)
draws them with cairo. Rendered at SCALE px per unit (2x Bitwig's 4) for high-density screens.

usage: python3 -I make_panel_art.py [--print [PNG]] [--flat] [--preview PNG]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import sys
from pathlib import Path

import cairo
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import layout as L  # noqa: E402

OUT = HERE / "out"
RENDER = HERE / "render"
SCALE = 8.0
FONT = "Inter Nerd Font Propo"


# ---------------------------------------------------------------- drawing primitives

def text(c, s, x, y, size, colour=L.INK, align="centre", tracking=0.06, bold=True):
    """Capitals centred on (x, y) (the middle of the cap height)."""
    c.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)
    cap = c.text_extents("H").height
    widths = [c.text_extents(ch).x_advance for ch in s]
    total = sum(widths) + tracking * size * (len(s) - 1)
    x0 = x - total / 2 if align == "centre" else (x - total if align == "right" else x)
    c.set_source_rgb(*colour)
    for ch, w in zip(s, widths):
        c.move_to(x0, y + cap / 2)
        c.show_text(ch)
        x0 += w + tracking * size
    return total


def disc(c, x, y, r, colour, alpha=1.0):
    c.arc(x, y, r, 0, 2 * math.pi)
    c.set_source_rgba(*colour, alpha)
    c.fill()


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    c.close_path()


def angle(key, k):
    m = L.pointers(key)
    return math.radians(-L.SWEEP / 2 + L.SWEEP * k / (m - 1))


def knob_centre(key):
    _, x, y, d, *_ = L.KNOBS[key]
    return x + d / 2, y + d / 2, d


def knob_body(c, key):
    """Flat stand-in for the render: a black knurled ring, a light cap."""
    x, y, d = knob_centre(key)
    r = d / 2
    for i in range(6):
        disc(c, x, y + 0.05 * d, r * (1.0 + 0.025 * (6 - i)), (0, 0, 0), 0.035)
    disc(c, x, y, r * 0.92, (0.06, 0.06, 0.07))
    c.set_line_width(0.012 * d)
    c.set_source_rgba(0.3, 0.3, 0.32, 0.8)
    for i in range(48):
        a = 2 * math.pi * i / 48
        c.move_to(x + math.sin(a) * r * 0.66, y - math.cos(a) * r * 0.66)
        c.line_to(x + math.sin(a) * r * 0.90, y - math.cos(a) * r * 0.90)
    c.stroke()
    cap = cairo.LinearGradient(x, y - 0.55 * r, x, y + 0.55 * r)
    cap.add_color_stop_rgb(0, 0.86, 0.87, 0.88)
    cap.add_color_stop_rgb(1, 0.66, 0.67, 0.69)
    c.arc(x, y, r * 0.52, 0, 2 * math.pi)
    c.set_source(cap)
    c.fill()


def knob_pointer(c, key, k):
    x, y, d = knob_centre(key)
    a = angle(key, k)
    sx, sy = math.sin(a), -math.cos(a)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_width(0.07 * d)
    c.set_source_rgb(0.80, 0.81, 0.83)
    c.move_to(x + sx * 0.54 * d / 2, y + sy * 0.54 * d / 2)
    c.line_to(x + sx * 0.88 * d / 2, y + sy * 0.88 * d / 2)
    c.stroke()


def division_text(c, key, k):
    """Division k under KEY's label (SYNC on)."""
    x, y, w, h = L.DIVISION_CELLS[key]
    text(c, L.DIVISIONS[k], x + w / 2, y + h / 2, 1.8, L.DIVISION_COLOUR, tracking=0.08)


def led_drawing(c, x, y, colour, lit):
    if lit:
        for i in range(8):
            disc(c, x, y, L.LED_R * (2.4 - 0.17 * i), colour, 0.07)
        disc(c, x, y, L.LED_R, colour)
        disc(c, x - 0.2, y - 0.25, L.LED_R * 0.35, (1, 1, 1), 0.7)
    else:
        disc(c, x, y, L.LED_R * 1.45, (0.80, 0.81, 0.82))
        disc(c, x, y, L.LED_R, (0.88, 0.89, 0.89))


def button_drawing(c, x, y, r, colour=None):
    disc(c, x, y, r * 1.22, (0.12, 0.12, 0.13))
    if colour:     # latched: backlit between cap and bezel
        disc(c, x, y, r * 1.16, colour)
    disc(c, x, y, r, (0.03, 0.03, 0.035) if colour else (0.05, 0.05, 0.06))


def freeze(c, on):
    """The FREEZE button and its LED, flat (the renders replace it)."""
    button_drawing(c, *L.FREEZE_BUTTON, L.FREEZE_COLOUR if on else None)
    led_drawing(c, *L.FREEZE_LED, L.FREEZE_COLOUR, on)


def tap(c, on):
    """The TAP button and the Tap gate's LED, flat."""
    button_drawing(c, *L.TAP_BUTTON, L.ACCENT if on else None)
    led_drawing(c, *L.TAP_LED, L.ACCENT, on)


def sync(c, on):
    """The SYNC button and its LED, flat."""
    button_drawing(c, *L.SYNC_BUTTON, L.ACCENT if on else None)
    led_drawing(c, *L.SYNC_LED, L.ACCENT, on)


def quality_led(c, k, lit):
    led_drawing(c, *L.quality_led_centre(k), L.ACCENT, lit)


# ---------------------------------------------------------------- the panel

def mist(c, x0, x1, y, amplitude, phase, alpha):
    """A drifting line of mist (the wordmark's pictogram)."""
    c.set_line_width(0.32)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_source_rgba(*L.INK, alpha)
    n = 40
    for i in range(n + 1):
        t = i / n
        px = x0 + (x1 - x0) * t
        py = y + amplitude * math.sin(2 * math.pi * (1.3 * t + phase))
        (c.move_to if i == 0 else c.line_to)(px, py)
    c.stroke()


def background(c, printed=False):
    """The panel; printed: only what is printed on it (Blender's texture: no knobs, LEDs, buttons)."""
    c.set_source_rgb(*L.PANEL)
    c.paint()
    # the striped band across the top
    c.set_source_rgb(*L.STRIPE)
    c.rectangle(0, 0.7, L.W, 0.28)
    c.rectangle(0, 3.0, L.W, 0.28)
    c.fill()
    c.save()
    c.rectangle(0, 1.2, L.W, 1.6)
    c.clip()
    c.set_line_width(0.45)
    for i in range(-2, int(L.W / 1.1) + 3):
        c.move_to(i * 1.1, 2.9)
        c.line_to(i * 1.1 + 1.7, 1.1)
    c.stroke()
    c.restore()
    c.set_source_rgb(*L.STRIPE)
    c.rectangle(2, 51.8, L.W - 4, 0.45)
    c.fill()

    # the wordmark, its mist, the credit
    tx, ty = L.TITLE
    text(c, "BRUME", tx, ty, 3.6, tracking=0.16)
    sx, sy = L.SUBTITLE
    for j, (dy, ph, al) in enumerate(((0.0, 0.0, 0.55), (1.0, 0.35, 0.35))):
        mist(c, sx - 8.5, sx + 8.5, sy + dy, 0.28, ph, al)
    text(c, L.SUBTITLE_TEXT, sx, sy + 2.9, 1.55, tracking=0.12)
    cx, cy, pitch = L.CREDIT_AT
    for i, line in enumerate(L.CREDIT_LINES):
        text(c, line, cx, cy + i * pitch, 1.35, (0.40, 0.43, 0.47), tracking=0.1)

    # FREEZE, TAP
    fx, fy = L.FREEZE_LABEL
    text(c, "FREEZE", fx, fy, 2.2)
    tx, ty = L.TAP_LABEL
    text(c, "TAP", tx, ty, 2.2)
    sx, sy = L.SYNC_LABEL
    text(c, "SYNC", sx, sy, 2.2)
    if not printed:
        freeze(c, False)
        tap(c, False)
        sync(c, False)

    # QUALITY: brackets over the 16-bit and lo-fi pairs, the format under each LED
    for name, a, b in L.QUALITY_BRACKETS:
        xa, _ = L.quality_led_centre(a)
        xb, _ = L.quality_led_centre(b)
        y = L.QUALITY_BRACKET_Y
        c.set_source_rgb(*L.INK)
        c.set_line_width(0.22)
        c.move_to(xa - 2.5, y + 0.6)
        c.line_to(xa - 2.5, y)
        c.line_to(xb + 2.5, y)
        c.line_to(xb + 2.5, y + 0.6)
        c.stroke()
        w = text(c, name, (xa + xb) / 2, y, 1.6, tracking=0.1)
        c.rectangle((xa + xb) / 2 - w / 2 - 0.6, y - 0.5, w + 1.2, 1.0)
        c.set_source_rgb(*L.PANEL)
        c.fill()
        text(c, name, (xa + xb) / 2, y, 1.6, tracking=0.1)
    for k, (mode, length) in enumerate(L.QUALITY):
        x, y = L.quality_led_centre(k)
        text(c, mode, x, y + 3.3, 1.55, tracking=0.08)
        text(c, length, x, y + 5.4, 1.55, tracking=0.08)
        if not printed:
            quality_led(c, k, False)
    x0, _ = L.quality_led_centre(0)
    text(c, "QUALITY", x0 - 7.6, L.QUALITY_Y, 1.7, align="centre", tracking=0.1)

    # the knobs' scales: a dot at each end of the travel, one at 12 o'clock for the bipolar PITCH
    for key in L.KNOBS:
        x, y, d = knob_centre(key)
        on_dark = L.KNOBS[key][6]
        colour = (0.70, 0.74, 0.79) if on_dark else L.INK
        ends = (-L.SWEEP / 2, L.SWEEP / 2) + ((0.0,) if key == "PITCH" else ())
        for deg in ends:
            a = math.radians(deg)
            rr = d / 2 + 0.75
            disc(c, x + math.sin(a) * rr, y - math.cos(a) * rr, 0.22, colour)
    # TEXTURE's two filters, at the ends of its travel
    x, y, d = knob_centre("TEXTURE")
    text(c, "LP", x - d / 2 - 0.9, y + d / 2 - 0.2, 1.35, align="right")
    text(c, "HP", x + d / 2 + 0.9, y + d / 2 - 0.2, 1.35, align="left")

    # MODE: two LEDs and their names
    tx, ty = L.MODE_TITLE
    text(c, "MODE", tx, ty, 2.1)
    for k, name in enumerate(L.MODES):
        x, y = L.mode_led_centre(k)
        text(c, name, x + 2.4, y, 1.75, align="left", tracking=0.08)
        if not printed:
            led_drawing(c, x, y, L.ACCENT, False)

    # the slate MIX box
    bx, by, bw, bh = L.MIX_BOX
    rounded(c, bx, by, bw, bh, 1.4)
    c.set_source_rgb(*L.BOX)
    c.fill()

    for key, (style, x, y, d, label, at, on_dark) in L.KNOBS.items():
        if not printed:
            knob_body(c, key)
        if label:
            text(c, label, at[0], at[1], 2.5 if d >= 10 else 2.1, L.WHITE if on_dark else L.INK)


# ---------------------------------------------------------------- output

def render(draw, cell, opaque=False):
    """Draws (panel coordinates) into the cell; returns a PIL image at SCALE px per unit."""
    x, y, w, h = cell
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, round(w * SCALE), round(h * SCALE))
    c = cairo.Context(surface)
    c.scale(SCALE, SCALE)
    c.translate(-x, -y)
    draw(c)
    surface.flush()
    image = Image.frombuffer("RGBA", (surface.get_width(), surface.get_height()), bytes(surface.get_data()),
                             "raw", "BGRA", 0, 1)
    # cairo's pixels are premultiplied: undo it
    return image.convert("RGBa").convert("RGBA") if not opaque else image.convert("RGB")


def svg(image, cell, opaque=False):
    """An SVG exactly the cell's size (Bitwig hangs a larger image from the cell's top-left),
    the image cropped to its visible pixels when transparent."""
    _, _, w, h = cell
    ox = oy = 0
    if not opaque:
        box = image.getchannel("A").getbbox() or (0, 0, 1, 1)
        image = image.crop(box)
        ox, oy = box[0], box[1]
    buffer = io.BytesIO()
    if opaque:
        image.save(buffer, "JPEG", quality=92)
        mime = "jpeg"
    else:
        image.save(buffer, "PNG", optimize=True)
        mime = "png"
    k = L.PX_PER_UNIT / SCALE
    data = base64.b64encode(buffer.getvalue()).decode()
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{w * L.PX_PER_UNIT:.2f}" height="{h * L.PX_PER_UNIT:.2f}" '
            f'viewBox="0 0 {w * L.PX_PER_UNIT:.2f} {h * L.PX_PER_UNIT:.2f}">'
            f'<image x="{ox * k:.3f}" y="{oy * k:.3f}" width="{image.width * k:.3f}" height="{image.height * k:.3f}" '
            f'xlink:href="data:image/{mime};base64,{data}"/></svg>')


def from_render(name, cell):
    """A Blender render (render_panel.py) of the cell, as a PIL image at SCALE px per unit."""
    image = Image.open(RENDER / f"{name}.png").convert("RGB")
    x, y, w, h = cell
    rx, ry, rw, rh = L.render_cell(cell)
    assert image.size == (round(rw * SCALE), round(rh * SCALE)), (name, image.size, cell)
    if (rx, ry, rw, rh) != tuple(cell):
        left, top = round((x - rx) * SCALE), round((y - ry) * SCALE)
        image = image.crop((left, top, left + round(w * SCALE), top + round(h * SCALE)))
    return image


def glow(image, cell, centre, colour, radius=1.95):
    """A lit LED's light over its render: the colour laid over the panel round it (a pale panel
    hardly shows light added to it), a small hot core, fading out within radius (grid units),
    inside the cell."""
    import numpy as np
    x, y, w, h = cell
    cx, cy = centre
    yy, xx = np.mgrid[0:image.height, 0:image.width]
    d = np.hypot((xx + 0.5) / SCALE + x - cx, (yy + 0.5) / SCALE + y - cy) / radius
    halo = (np.clip(1.0 - d, 0.0, 1.0) ** 1.6 * 0.75)[..., None]
    core = (np.clip(1.0 - d / 0.28, 0.0, 1.0) ** 1.5 * 0.8)[..., None]
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    tint = np.array(colour, dtype=np.float32)
    out = rgb * (1.0 - halo) + tint * halo                       # the colour over the panel
    out = 1.0 - (1.0 - out) * (1.0 - core)                       # the hot centre
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")


def backlit(image, cell, button, colour):
    """A latched (On) button: a ring of light between its cap and its bezel, in its LED's
    colour, with a soft spill outside (the render has the cap sunk; at Bitwig's size that
    alone hardly shows)."""
    import numpy as np
    x, y, w, h = cell
    cx, cy, r = button
    yy, xx = np.mgrid[0:image.height, 0:image.width]
    d = np.hypot((xx + 0.5) / SCALE + x - cx, (yy + 0.5) / SCALE + y - cy) / r
    ring = np.clip(1.0 - np.abs(d - 1.1) / 0.13, 0.0, 1.0) ** 1.2 * 0.95
    spill = np.clip(1.0 - np.abs(d - 1.1) / 0.55, 0.0, 1.0) ** 2.0 * 0.35
    a = np.maximum(ring, spill)[..., None]
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    tint = np.array(colour, dtype=np.float32)
    out = rgb * (1.0 - a) + tint * a
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")


def buttons_only(rendered):
    """The latching buttons' two states (name, cell, image function, opaque)."""
    # On: the LED lit, the cap pressed and backlit (the Tap gate On holds TAP down)
    for name, cell, led_at, button, colour, flat in (
            ("freeze", L.FREEZE_ART_CELL, L.FREEZE_LED, L.FREEZE_BUTTON, L.FREEZE_COLOUR, freeze),
            ("tapgate", L.TAP_ART_CELL, L.TAP_LED, L.TAP_BUTTON, L.ACCENT, tap),
            ("sync", L.SYNC_ART_CELL, L.SYNC_LED, L.SYNC_BUTTON, L.ACCENT, sync)):
        for state in (0, 1):
            if rendered:
                yield f"{name}_{state}", cell, (lambda name=name, state=state, cell=cell, led_at=led_at, button=button, colour=colour: backlit(
                    glow(from_render(f"{name}_{state}", cell), cell, led_at, colour), cell, button, colour)
                    if state else from_render(f"{name}_{state}", cell)), True
            else:
                yield f"{name}_{state}", cell, (lambda state=state, cell=cell, flat=flat: render(
                    lambda c: (background(c), flat(c, state == 1)), cell, True)), True


def pieces(rendered):
    """(name, cell, image function, opaque) of every piece; rendered: the 3D look (render/)."""
    full = (0, 0, L.W, L.H)
    if rendered:
        yield "bg", full, lambda: from_render("bg", full), True
    else:
        yield "bg", full, lambda: render(background, full, True), True
    for key in L.KNOBS:
        cell = L.knob_cell(key)
        for k in range(L.pointers(key)):
            if rendered:
                yield f"ptr_{key}_{k}", cell, (lambda key=key, k=k, cell=cell: from_render(f"knob_{key}_{k}", cell)), True
            else:
                yield f"ptr_{key}_{k}", cell, (lambda key=key, k=k, cell=cell: render(
                    lambda c: knob_pointer(c, key, k), cell)), False
    for k in range(len(L.QUALITY)):
        cell = L.led_cell(k)
        if rendered:
            yield f"led_{k}", cell, (lambda k=k, cell=cell: glow(from_render(f"led_{k}", cell), cell,
                                                                  L.quality_led_centre(k), L.ACCENT)), True
        else:
            yield f"led_{k}", cell, (lambda k=k, cell=cell: render(lambda c: quality_led(c, k, True), cell)), False
    for k in range(len(L.MODES)):
        cell = L.mode_led_cell(k)
        if rendered:
            yield f"mode_{k}", cell, (lambda k=k, cell=cell: glow(from_render(f"mode_{k}", cell), cell,
                                                                   L.mode_led_centre(k), L.ACCENT)), True
        else:
            yield f"mode_{k}", cell, (lambda k=k, cell=cell: render(
                lambda c: led_drawing(c, *L.mode_led_centre(k), L.ACCENT, True), cell)), False
    for key, cell in L.DIVISION_CELLS.items():
        for k in range(len(L.DIVISIONS)):
            # printed text (no 3D): transparent
            yield f"div_{key}_{k}", cell, (lambda key=key, k=k, cell=cell: render(
                lambda c: division_text(c, key, k), cell)), False
    yield from buttons_only(rendered)
    for state in (0, 1):
        # the full tapgate image again, cut and holed (cheap: one cell of 2 x 2 units)
        button = next(mk for n, c, mk, _ in buttons_only(rendered) if n == f"tapgate_{state}")
        yield f"tapmask_{state}", L.TAP_FLASH, (lambda button=button, state=state: tap_mask(button(), state)), False


def tap_mask(image, state):
    """The TAP_FLASH cell of tapgate_<state>, with a round window (soft edged) for the LED."""
    import numpy as np
    ax, ay = L.TAP_ART_CELL[:2]
    x, y, w, h = L.TAP_FLASH
    left, top = round((x - ax) * SCALE), round((y - ay) * SCALE)
    crop = image.convert("RGBA").crop((left, top, left + round(w * SCALE), top + round(h * SCALE)))
    cx, cy = L.TAP_BUTTON[:2]
    yy, xx = np.mgrid[0:crop.height, 0:crop.width]
    d = np.hypot((xx + 0.5) / SCALE + x - cx, (yy + 0.5) / SCALE + y - cy)
    alpha = np.clip((d - L.TAP_FLASH_HOLE) * SCALE + 0.5, 0.0, 1.0)   # 1 px soft edge
    a = np.asarray(crop, dtype=np.float32)
    a[..., 3] = 255.0 * alpha
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def print_layer(path):
    """The printed panel for Blender's texture, at layout.PRINT_SCALE px per unit."""
    global SCALE
    keep, SCALE = SCALE, float(L.PRINT_SCALE)
    image = render(lambda c: background(c, printed=True), (0, 0, L.W, L.H), True)
    SCALE = keep
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    print(path)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--print", dest="print_png", type=Path, nargs="?", const=RENDER / "print.png",
                     help="write the printed layer for render_panel.py and stop")
    cli.add_argument("--flat", action="store_true", help="the flat cairo art even if render/ exists")
    cli.add_argument("--preview", type=Path, help="also write the panel as shown (quality 0, freeze on)")
    args = cli.parse_args()
    if args.print_png:
        print_layer(args.print_png)
        return
    rendered = not args.flat and (RENDER / "bg.png").exists()
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.svg"):
        old.unlink()
    cells, images, total = {}, {}, 0
    for name, cell, make, opaque in pieces(rendered):
        image = make()
        text_svg = svg(image, cell, opaque)
        (OUT / f"{name}.svg").write_text(text_svg, encoding="utf-8")
        cells[name] = list(cell)
        images[name] = image
        total += len(text_svg)
    (OUT / "cells.json").write_text(json.dumps(cells, indent=0), encoding="utf-8")
    print(f"{len(cells)} pieces ({'rendered' if rendered else 'flat'}), {total / 1e6:.2f} MB of SVG")
    if args.preview:
        panel = images["bg"].convert("RGBA")

        def put(name):
            x, y = cells[name][:2]
            panel.alpha_composite(images[name].convert("RGBA"), (round(x * SCALE), round(y * SCALE)))

        shown = {"POSITION": 20, "SIZE": 45, "PITCH": 35, "DENSITY": 50, "TEXTURE": 30, "SPREAD": 40,
                 "BLEND": 35, "FEEDBACK": 10, "REVERB": 60}
        for key in L.KNOBS:
            put(f"ptr_{key}_{shown[key]}")
        put("led_0")
        put("mode_0")
        put("sync_1")
        for key, k in (("POSITION", 6), ("SIZE", 9), ("DENSITY", 3)):
            put(f"div_{key}_{k}")
        put("freeze_1")
        put("tapgate_0")
        panel.convert("RGB").save(args.preview)
        print(args.preview)


if __name__ == "__main__":
    main()
