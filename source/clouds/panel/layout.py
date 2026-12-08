"""Brume's panel layout, shared by make_panel_art.py (draws it), render_panel.py (models it in
Blender) and build_device.py (places the native controls and the art, writes the panel
expressions). Modeled on Macro 24's drawn panel (plaits/panel/), our own design: a pale mist
grey-blue panel, a striped band, black knurled knobs with light caps, a slate MIX box.

Grid units: Bitwig's device panel grid, 4 SVG px per unit, 53 units high. Every image is drawn
in panel coordinates and cut to its cell (an integer rectangle), so the pieces line up.
"""

PX_PER_UNIT = 4.0
W, H = 126, 53

INK = (0.12, 0.14, 0.17)
PANEL = (0.858, 0.874, 0.890)    # mist: a pale grey with a little blue
STRIPE = (0.690, 0.715, 0.745)
BOX = (0.235, 0.275, 0.322)      # slate, behind the mix knobs
WHITE = (0.96, 0.97, 0.98)
ACCENT = (0.30, 0.80, 0.98)      # the LEDs' light: a cold cyan
FREEZE_COLOUR = (0.42, 0.74, 1.0)

# knob preset id -> (style, box x, box y, diameter, label, label position (centre of the caps), on dark)
KNOBS = {
    "POSITION": ("light", 27, 6, 12, "POSITION", (33, 21.3), False),
    "SIZE": ("light", 45, 6, 12, "SIZE", (51, 21.3), False),
    "PITCH": ("light", 63, 6, 12, "PITCH", (69, 21.3), False),
    "DENSITY": ("light", 36, 23, 10, "DENSITY", (41, 36.0), False),
    "TEXTURE": ("light", 55, 23, 10, "TEXTURE", (60, 36.0), False),
    "SPREAD": ("light", 85, 26, 8, "SPREAD", (89, 24.2), False),
    "BLEND": ("light", 109, 11, 8, "DRY / WET", (113, 8.6), True),
    "FEEDBACK": ("light", 109, 25, 8, "FEEDBACK", (113, 22.6), True),
    "REVERB": ("light", 109, 39, 8, "REVERB", (113, 36.6), True),
}
POINTERS = 71            # positions over a knob's 300 degrees (as Macro 24)
SWEEP = 300.0            # degrees, centred on 12 o'clock
MIX_BOX = (102, 5, 22, 46)

# MODE: four LEDs stacked (granular, looping delay, pitch shifter / time stretcher, spectral),
# a native vertical 4-button group under them (each button 3.5 high, round its LED)
MODES = ("GRANULAR", "LOOPING", "STRETCH", "SPECTRAL")
MODE_LED_X, MODE_LED_Y0, MODE_LED_PITCH = 81.0, 9.75, 3.5
MODE_TITLE = (89.0, 6.2)
MODE_GROUP = (79, 8, 21, 14)


def mode_led_centre(k):
    return MODE_LED_X, MODE_LED_Y0 + k * MODE_LED_PITCH


def mode_led_cell(k):
    x, y = mode_led_centre(k)
    return (round(x - 2), round(y - 2), 4, 4)


# SYNC: the FREEZE button again (an Off | On parameter, the toggle trick). While it is on,
# POSITION, SIZE and DENSITY step through note divisions; each one's division is written under
# its label (one text image per division, DIVISION_CELLS; DENSITY's in granular mode only).
SYNC_BUTTON = (86.0, 41.0, 2.3)
SYNC_LED = (92.0, 41.0)
SYNC_LABEL = (88.5, 46.6)
SYNC_ART_CELL = (82, 37, 13, 8)
SYNC_HIT = (83, 38, 6, 6)
DIVISIONS = ("1/64", "1/32", "1/16T", "1/16", "1/8T", "1/16D", "1/8", "1/4T", "1/8D", "1/4", "1/4D",
             "1/2", "1/1", "2/1")
DIVISION_COLOUR = (0.02, 0.42, 0.62)     # the LEDs' cyan, dark enough to read on the mist
DIVISION_CELLS = {"POSITION": (28, 22, 10, 3), "SIZE": (46, 22, 10, 3), "DENSITY": (36, 37, 10, 3)}


def sync_group_cell(state):
    """Where the native Off | On group of SYNC lies while it is in `state`."""
    x, y, w, h = SYNC_HIT
    return (x - w, y, 2 * w, h) if state == 0 else (x, y, 2 * w, h)


LED_R = 1.0

# QUALITY: four LEDs in a row (the buffer formats), a native 4-button group under them
QUALITY = [("STEREO", "1 S"), ("MONO", "2 S"), ("STEREO", "4 S"), ("MONO", "7 S")]
QUALITY_X0, QUALITY_PITCH, QUALITY_Y = 38.0, 10.0, 43.0
QUALITY_GROUP = (33, 40, 40, 10)       # x, y, w, h: each button 10 wide, round its LED
QUALITY_BRACKETS = (("16-BIT", 0, 1), ("LO-FI", 2, 3))
QUALITY_BRACKET_Y = 40.4


def quality_led_centre(k):
    return QUALITY_X0 + k * QUALITY_PITCH, QUALITY_Y


def led_cell(k):
    x, y = quality_led_centre(k)
    return (round(x - 2), round(y - 2), 4, 4)


# FREEZE: a round black push button and its LED; ART_CELL holds both drawings (one image per
# state); HIT is the button, where a native Off | On group lies so that its other state's half
# is under it (KickForge's / Macro 24's toggle trick): a click always turns it over.
FREEZE_BUTTON = (9.0, 22.0, 2.3)       # centre x, y, radius
FREEZE_LED = (15.0, 22.0)
FREEZE_LABEL = (11.5, 27.6)
FREEZE_ART_CELL = (5, 18, 13, 8)
FREEZE_HIT = (6, 19, 6, 6)

# TAP: the same button, a native trigger under it (mouse taps). Its LED is the Tap gate, an
# Off | On parameter Bitwig can modulate (a rising edge taps, as the module's TRIG input): the
# toggle trick again, on the LED, lit while the gate is on.
TAP_BUTTON = (9.0, 34.0, 2.3)
TAP_LED = (15.0, 34.0)
TAP_LABEL = (11.5, 39.6)
TAP_ART_CELL = (5, 30, 13, 8)
TAP_HIT = (6, 31, 6, 6)
TAP_GATE_HIT = (13, 32, 4, 4)
TAP_FLASH = (8, 33, 2, 2)      # Bitwig's own LED (it flashes on each tap), on the cap's centre
TAP_FLASH_HOLE = 0.72          # radius of the round window the cap's image leaves over it

TITLE = (12.5, 9.2)
SUBTITLE_TEXT = "GRAINS  ·  LOOPS"                    # BRUME, the wordmark
SUBTITLE = (12.5, 13.0)
CREDIT_LINES = ("CLOUDS DSP", "MUTABLE", "INSTRUMENTS", "MIT LICENCE")
CREDIT_AT = (12.5, 44.6, 1.9)          # centre x, first line y, line pitch


def freeze_group_cell(state):
    """Where the native Off | On group lies while FREEZE is in `state`."""
    x, y, w, h = FREEZE_HIT
    return (x - w, y, 2 * w, h) if state == 0 else (x, y, 2 * w, h)


def tap_gate_group_cell(state):
    """Where the native Off | On group of the Tap gate lies while it is in `state`."""
    x, y, w, h = TAP_GATE_HIT
    return (x - w, y, 2 * w, h) if state == 0 else (x, y, 2 * w, h)


def pointers(key):
    return POINTERS


def knob_cell(key):
    _, x, y, d, *_ = KNOBS[key]
    return (x, y, d, d)


RENDER_MARGIN = 2     # grid units rendered round each cell, cropped off (the denoiser then sees
                      # the same neighbourhood as in the whole panel's render: no seams)


def render_cell(cell):
    """The rectangle actually rendered for a cell: the cell and its margin, inside the panel."""
    x, y, w, h = cell
    x0, y0 = max(0, x - RENDER_MARGIN), max(0, y - RENDER_MARGIN)
    x1, y1 = min(W, x + w + RENDER_MARGIN), min(H, y + h + RENDER_MARGIN)
    return (x0, y0, x1 - x0, y1 - y0)


RENDER_SCALE = 8      # px per grid unit of the Blender renders (2x Bitwig's 4)
PRINT_SCALE = 16      # px per grid unit of the panel's printed layer (Blender's texture)
