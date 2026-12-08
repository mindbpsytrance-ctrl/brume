"""Builds Brume (working name), a Bitwig audio FX (.bwdevice, Bitwig 6.1.7 Linux) loaded through
Patchbay: Clouds' looping delay mode (Mutable Instruments, Emilie Gillet, MIT), the processor
running at the module's 32 kHz behind a host <-> 32 kHz resampler (nitro/device.nitro.in).

Graph (as Polarity's Orbit, a Nitro audio FX with a trigger button):
  audio proxy in -> delay compensation -> core (Nitro: in_lr, 8 decimal parameters,
  freeze / quality / tap_count value inports) -> audio proxy out
  trigger atom TAP -> tap counter (Nitro: event inport -> value outport tap_count) -> core
                                (and audio outport flash -> value LED atom -> TAP's LED)
  Tap gate (Off / On, modulatable: a trigger atom cannot be) -> core (a rising edge taps)
  (plus Orbit's audio source atom on the input, and its note proxy)
The device never sleeps: a frozen loop or a reverb tail plays on in silence.

Panel: Brume's drawn panel (panel/, modeled on Macro 24's): the native controls, the opaque
panel image over them (images take no clicks), then the knob, LED and button images, each
shown by a panel expression on its parameter. --native: the plain native panel instead.

usage: python3 -I build_device.py [--out PATH] [--json PATH] [--native]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
BLUEPRINT = Path(os.environ.get("BLUEPRINT", Path.home() / "bitwig-devices-blueprint"))
sys.path[:0] = [str(BLUEPRINT), str(BLUEPRINT / "scripts"), str(BLUEPRINT / "tools/nitro_ast/src")]

import compiler_profiles  # noqa: E402
from devices.common.document_graph import iter_owned_objects  # noqa: E402
from devices.common.panel_helpers import connection, grid_layout, obj, value as v  # noqa: E402

INPUTS = BLUEPRINT / "local/host-tools/linux-x86_64-bitwig-6.1.7/compiler-inputs.json"
CODEC = BLUEPRINT / "tools/document_codec/target/release/bwmodule-parser"

# Working name, our own (Mutable's module names, logo and panel art are theirs).
UUID = "bfb5051c-45e6-4b7e-92db-d3931e254462"
NAME = "Brume"
CREATOR = "Brume"
DESCRIPTION = "Granular processor, looping delay, pitch shifter / time stretcher and spectral processor, tempo-synced: Clouds' DSP (Mutable Instruments, Emilie Gillet, MIT)"
KEYWORDS = "clouds mutable granular grains looping delay freeze loop pitch shifter time stretch wsola spectral phase vocoder fft reverb texture sync"
VERSION = "6.1.7"
REVISION_TAG = "v6-all-modes"

U_NONE, U_PCT, U_ST_REL = 0, 1, 10
D_LIN, D_PITCH_REL = 0, 6

# (preset id, Nitro port, label, short, min, max, default, unit, decimals): the core's audio
# inputs after in_lr, in this order (then the transport's beat_per_frame and beat_time).
PARAMS = [
    ("POSITION", "position", "Position", "Pos", 0.0, 1.0, 0.5, U_PCT, 0),
    ("SIZE", "size", "Size", "Size", 0.0, 1.0, 0.5, U_PCT, 0),
    ("PITCH", "pitch", "Pitch", "Pitch", -24.0, 24.0, 0.0, U_ST_REL, 2),
    ("DENSITY", "density", "Density", "Dens", 0.0, 1.0, 0.7, U_PCT, 0),
    ("TEXTURE", "texture", "Texture", "Text", 0.0, 1.0, 0.5, U_PCT, 0),
    ("BLEND", "blend", "Dry / Wet", "Blend", 0.0, 1.0, 0.5, U_PCT, 0),
    ("FEEDBACK", "feedback", "Feedback", "Fdbk", 0.0, 1.0, 0.0, U_PCT, 0),
    ("REVERB", "reverb", "Reverb", "Reverb", 0.0, 1.0, 0.0, U_PCT, 0),
    ("SPREAD", "spread", "Spread", "Spread", 0.0, 1.0, 0.0, U_PCT, 0),
]
# (preset id, Nitro port, label, items, default): the core's value inports freeze, quality
# (then tap_count, tap_gate), mode, sync (then transport_playing).
CHOICES = [
    ("FREEZE", "freeze", "Freeze", ["Off", "On"], 0),
    ("QUALITY", "quality", "Quality", ["Stereo 1 s", "Mono 2 s", "Lo-fi stereo 4 s", "Lo-fi mono 7 s"], 0),
]
MODES = [
    ("MODE", "mode", "Mode", ["Granular", "Looping delay", "Pitch shifter / stretcher", "Spectral"], 0),
    ("SYNC", "sync", "Sync", ["Off", "On"], 0),
]
TIPS = {
    "POSITION": "Granular: where the grains read in the recording (later = older). Looping: delay time (frozen: the loop's start). Stretch: where the windows read. Spectral: which stored spectrum plays while frozen. Sync on (granular, looping): a note division (1/64 to 2/1)",
    "SIZE": "Granular: grain length. Looping: frozen loop length, and the pitch shifter's window. Stretch: window size. Spectral: spectral warp (formants). Sync on (granular, looping): a note division (1/64 to 2/1)",
    "PITCH": "Pitch shift in semitones (grains; the looping delay's shifter, or the frozen loop's speed; the stretcher's windows; the spectral shift)",
    "DENSITY": "Granular: grain rate, regular below the middle, random above, none at the middle (sync on: one grain per note division, 1/64 to 2/1). Looping, stretch: diffusion. Spectral: refresh rate of the spectrum, random phases at the ends",
    "TEXTURE": "Granular: grain window (sharp to smooth), diffusion in the last quarter. Looping, stretch: low-pass below the middle, high-pass above. Spectral: spectral quantization (blurs to tones)",
    "SPREAD": "Granular: random stereo position of each grain",
    "MODE": "Granular processor, looping delay, pitch shifter / time stretcher (WSOLA) or spectral processor (phase vocoder): the module's four modes",
    "SYNC": "Tempo sync (granular and looping modes): POSITION, SIZE and DENSITY step through note divisions (1/64 to 2/1). Granular: grain rate (DENSITY), length (SIZE), how far back (POSITION). Looping: delay time (POSITION), frozen loop length (SIZE)",
    "BLEND": "Dry / wet crossfade",
    "FEEDBACK": "Repeats fed back into the recording",
    "REVERB": "Reverb amount",
    "FREEZE": "Stop recording and loop what is in the buffer (spectral: hold the spectrum)",
    "QUALITY": "Buffer format: 16-bit or 8-bit mu-law at 16 kHz, stereo or mono (longer buffer)",
    "TAP": "Granular: one grain. Looping: tap the delay time (twice); frozen: the loop length. Stretch: jump back to the oldest audio and slide to POSITION, over the time between the last two taps. Spectral: a glitch",
    "TAP_GATE": "Tap gate: each rise to On taps, as the TAP button (spectral: glitches while On). Map a modulator here (LFO, Steps, a note gate)",
}
# The Tap gate: after tap_count in the core's value inports.
GATE = ("TAP_GATE", "tap_gate", "Tap gate", ["Off", "On"], 0)
KNOB_W, KNOB_H = 12, 12
ROW1 = ["POSITION", "SIZE", "PITCH", "DENSITY", "TEXTURE"]
ROW2 = ["BLEND", "FEEDBACK", "REVERB", "SPREAD"]
PANEL_W, PANEL_H = 4 + KNOB_W * 5 + 2 + 26, 53
FOOTER = "grains · loops  ·  Clouds DSP, Mutable Instruments (MIT)"


def owned(*objects):
    return [{"Object": item} for item in objects]


def settings(connections=(), poly=False):
    desktop = obj(17, "desktop_settings", {
        "x#17": v("Int16", 0), "y#18": v("Int16", 0), "color#19": v("Color", [0.5, 0.5, 0.5, 1.0]),
    })
    return v("Object", obj(236, "component_settings", {
        "desktop_settings#612": v("Object", desktop),
        "inport_connections#614": v("ObjectList", list(connections)),
        "is_polyphonic#615": v("Bool", poly),
    }))


def proxy_in(*, note):
    fields = {
        "name#498": v("String", ""), "description#4741": v("String", ""),
        "decorated_name#499": v("String", " Note out" if note else " Audio out (PARENT)"),
        "is_inport#500": v("Bool", False), "is_optional#1384": v("Bool", False),
        "exclude_from_graph#7174": v("Bool", False),
    }
    if note:
        fields["oversampling#13326"] = v("Byte", 0)
        port = obj(61, "note_port", fields)
    else:
        fields.update({"channel_count#372": v("Byte", 3), "oversampling#13324": v("Byte", 0)})
        port = obj(242, "audio_port", fields)
    return obj(154, "proxy_in_port_component", {"settings#6194": settings(), "port#301": v("Object", port)})


def proxy_out(connections):
    port = obj(242, "audio_port", {
        "name#498": v("String", ""), "description#4741": v("String", ""),
        "decorated_name#499": v("String", " Audio in (PARENT)"), "is_inport#500": v("Bool", True),
        "is_optional#1384": v("Bool", False), "exclude_from_graph#7174": v("Bool", False),
        "channel_count#372": v("Byte", 3), "oversampling#13324": v("Byte", 0),
    })
    return obj(50, "proxy_out_port_component", {"settings#6194": settings(connections), "port#301": v("Object", port)})


def decimal_atom(pid, label, short, lo, hi, default, unit, decimals):
    domain = D_PITCH_REL if unit == U_ST_REL else D_LIN
    value_type = obj(123, "decimal_value_type", {
        "min#292": v("Double", lo), "max#293": v("Double", hi),
        "default_value#891": v("Double", default), "domain#294": v("Byte", domain),
        "engine_domain#295": v("Byte", domain), "value_origin#3014": v("Byte", 0),
        "pixel_step_size#1988": v("Double", -1.0), "unit#296": v("Byte", unit),
        "parameter_smoothing#4433": v("Bool", True), "allow_automation_curves#4434": v("Bool", True),
        "#297": v("Byte", decimals),
    })
    return obj(289, "decimal_value_atom", {
        "settings#6194": settings(), "channel_count#607": v("Byte", 0), "oversampling#608": v("Byte", 0),
        "name#374": v("String", label), "short_name#821": v("String", short),
        "preset_identifier#701": v("String", pid), "modulations_to_ignore#3826": v("String", ""),
        "value_type#702": v("Object", value_type), "value#712": v("Double", default),
        "allow_automation#7489": v("Bool", True), "allow_modulation#7490": v("Bool", True),
    })


def indexed_atom(pid, label, items, default):
    entries = [obj(258, "indexed_value_item", {
        "id#650": v("Byte", i), "name#651": v("String", name), "icon#9823": v("String", ""),
        "description#9824": v("String", ""), "deprecated#10795": v("Bool", False),
    }) for i, name in enumerate(items)]
    value_type = obj(155, "indexed_value_type", {
        "items#393": v("ObjectList", owned(*entries)), "default_value#6958": v("Byte", default),
        "is_periodic#16667": v("Bool", False),
    })
    return obj(180, "indexed_value_atom", {
        "settings#6194": settings(), "channel_count#607": v("Byte", 0), "oversampling#608": v("Byte", 0),
        "preset_identifier#701": v("String", pid), "name#374": v("String", label),
        "short_name#821": v("String", label), "should_inherit_name#10561": v("Bool", False),
        "modulations_to_ignore#3826": v("String", ""), "value_type#702": v("Object", value_type),
        "allow_automation#7489": v("Bool", True), "allow_modulation#7490": v("Bool", True),
        "value#457": v("Byte", default),
    })


def nitro_port(name, index, channels, kind, *, output=False, event=None, double=False):
    return obj(2428, "nitro_port_info", {
        "name#8557": v("String", name), "desc#8558": v("String", ""),
        "channel_count#8559": v("Byte", channels), "index#8560": v("Byte", index),
        "kind#8561": v("Byte", kind), "is_input#8562": v("Bool", not output),
        "is_double_precision#10071": v("Bool", double), "is_compressed_mask#8563": v("Int32", 16777215),
        "is_compressable#8564": v("Bool", False), "event_size#8565": v("Byte", 0),
        "event_type#8566": v("String", event or ""),
    })


def nitro_atom(binary, connections, inputs, outputs):
    return obj(1721, "nitro_atom", {
        "settings#6194": settings(connections),
        "channel_count#607": v("Byte", 0), "oversampling#608": v("Byte", 0),
        "fft_order#6567": v("Byte", 0), "code_storage#10421": v("ByteArray", [0, *binary]),
        "is_code_storage_binary_ast#14616": v("Bool", True),
        "use_code_path#11360": v("Bool", False), "code_path#11357": v("String", ""),
        "nitro_inputs#15756": v("ObjectList", owned(*inputs)),
        "nitro_outputs#15757": v("ObjectList", owned(*outputs)),
    })


def layout(x, y, w, h):
    return v("Object", grid_layout(x, y, w, h))


def label(text, x, y, w, h=3, align=1):
    return obj(1683, "label_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "text#6219": v("String", text),
        "color#6520": v("Int16", 6), "horizontal_alignment#6400": v("Byte", align),
        "vertical_alignment#6401": v("Byte", 1), "is_visible#6309": v("Bool", True),
    })


def knob(binding, title, tooltip, x, y, w=KNOB_W, h=KNOB_H):
    return obj(1687, "knob_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "is_enabled#6310": v("Bool", True), "tooltip_text#6867": v("String", tooltip),
        "data_model#6220": binding, "title#6241": v("String", title), "knob_size#6223": v("Byte", 1),
        "show_value_popup#10569": v("Bool", True), "attribute_id#11012": v("Int16", 712),
        "knob_style#7055": v("Byte", 3), "label_color#7056": v("Int16", 6), "pie_color#7057": v("Byte", 0),
        "help_id#10543": v("String", ""),
    })


def buttons(binding, tooltip, x, y, w, h, horizontal=True):
    return obj(1712, "button_group_chooser_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "is_enabled#6310": v("Bool", True), "tooltip_text#6867": v("String", tooltip),
        "data_model#6220": binding, "attribute_id#11012": v("Int16", 457),
        "is_horizontal#6255": v("Bool", horizontal), "break_count#6256": v("Byte", 0),
        "button_style#7548": v("Byte", 0), "label_style#6257": v("Byte", 0), "color#10143": v("Int16", 6),
    })


def popup(binding, tooltip, x, y, w, h):
    return obj(1714, "popup_chooser_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "is_enabled#6310": v("Bool", True), "tooltip_text#6867": v("String", tooltip),
        "data_model#6220": binding, "attribute_id#11012": v("Int16", 457),
        "label_style#6262": v("Byte", 0), "style#6266": v("Byte", 7), "color#7528": v("Int16", 6),
    })


def trigger_button(binding, title, tooltip, x, y, w, h):
    return obj(1880, "trigger_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "is_enabled#6310": v("Bool", True), "tooltip_text#6867": v("String", tooltip),
        "data_model#6220": binding, "title#6241": v("String", title), "style#6694": v("Int32", 0),
    })


# Bitwig's display colours (enum float_core.display_color, bitwig.jar): red 0, orange 1, yellow 2
# (an LED's default), green 3, blue 4, purple 5, white 6, black 7, light grey 8, lime 9, mint 10,
# turquoise 11, dark grey 12, grey 13, default 999
TURQUOISE = 11


def led_item(binding, tooltip, x, y, w, h, colour=TURQUOISE):
    return obj(1723, "led_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "is_enabled#6310": v("Bool", True), "tooltip_text#6867": v("String", tooltip),
        "data_model#6220": binding, "color#10432": v("Int16", colour),
    })


def grid(items):
    return obj(1681, "grid_panel_item", {
        "layout_settings#6226": v("NullObject"), "items#6221": v("ObjectList", owned(*items)),
        "border_style#6228": v("Byte", 0), "title#6242": v("String", ""),
        "show_title#6243": v("Bool", False), "title_color#6522": v("Byte", 6), "brightness#6245": v("Byte", 0),
    })


def panel(name, items, width, height, expressions=()):
    return obj(1680, "panel", {
        "name#6211": v("String", name), "root_item#6212": v("Object", grid(items)),
        "width#6232": v("Int16", width), "height#6233": v("Byte", height),
        "expressions#6277": v("ObjectList", owned(*expressions)),
    })


# ---- the drawn panel (panel/)
ART = HERE / "panel"
sys.path.insert(0, str(ART))
PANEL_ART = True


def art_cells():
    return json.loads((ART / "out" / "cells.json").read_text())


def image(name, cell):
    svg = (ART / "out" / f"{name}.svg").read_text(encoding="utf-8")
    x, y, w, h = cell
    assert f'width="{w * 4.0:.2f}" height="{h * 4.0:.2f}"' in svg, name
    return obj(1719, "image_panel_item", {
        "layout_settings#6226": layout(x, y, w, h), "is_visible#6309": v("Bool", True),
        "svg_data#6259": v("String", svg), "horizontal_alignment#6400": v("Byte", 1),
        "vertical_alignment#6401": v("Byte", 1), "scale#6767": v("Double", 1.0),
        "opacity#6768": v("Double", 1.0),
    })


def num(x):
    """A number for a panel expression, never in exponent form nor negative (Bitwig refuses both)."""
    text = f"{x:.9g}"
    if "e" in text:
        text = f"{x:.12f}".rstrip("0").rstrip(".")
    assert not text.startswith("-"), x
    return text


def nearest_conditions(param, m):
    """For each of m positions evenly over the knob's travel, the panel expression true while the
    value is nearest to it (as Macro 24's). A range below zero is shifted (PITCH + 24 > ...)."""
    pid, lo, hi = param[0], param[4], param[5]
    shift = -lo if lo < 0 else 0.0
    term = f"{pid} + {num(shift)}" if shift else pid
    # nudged off round numbers: a value exactly on an edge would show no pointer
    edges = [lo + (hi - lo) * ((k + 0.5) / (m - 1) + 3.1415926e-6) + shift for k in range(m - 1)]
    out = []
    for k in range(m):
        parts = ([f"{term} > {num(edges[k - 1])}"] if k else []) + ([f"{term} < {num(edges[k])}"] if k < m - 1 else [])
        out.append(" && ".join(parts))
    return out


def metadata(revision):
    fields = {
        "application_version_name": v("String", VERSION), "branch": v("String", ""),
        "comment": v("String", ""), "creator": v("String", CREATOR),
        "device_category": v("String", "Audio FX"), "device_creator": v("String", CREATOR),
        "device_description": v("String", DESCRIPTION), "device_id": v("String", UUID),
        "device_name": v("String", NAME), "device_type": v("String", "audio_to_audio"),
        "device_uuid": v("Uuid", UUID), "has_audio_input": v("Bool", True),
        "has_audio_output": v("Bool", True), "has_note_input": v("Bool", False),
        "has_note_output": v("Bool", False), "preset_name": v("String", NAME),
        "revision_id": v("String", revision), "revision_no": v("Int32", 1),
        "suggest_for_audio_input": v("Bool", True), "suggest_for_note_input": v("Bool", False),
        "tags": v("String", KEYWORDS), "type": v("String", "application/bitwig-device"),
    }
    return {**obj(4, "meta", fields), "wide_names": [False] * len(fields)}


def check_backward_refs(root):
    """Bitwig resolves references while reading (depth-first, fields in order): a reference
    may only name an object already started."""
    started = 0

    def walk(item):
        nonlocal started
        started += 1
        for key, entry in item.get("fields", {}).items():
            kind, val = entry.get("type"), entry.get("value")
            if kind == "ObjectRef" and val > started:
                raise SystemExit(f"forward ObjectRef {val} in {item.get('class_name')}.{key}")
            if kind == "Object" and isinstance(val, dict):
                walk(val)
            elif kind == "ObjectList":
                for element in val:
                    if isinstance(element.get("Object"), dict):
                        walk(element["Object"])

    walk(root)


def native_panel(atoms, choices, tap, gate, tap_led, ref):
    """The plain native panel (--native)."""
    items = []
    x0 = 2
    for col, key in enumerate(ROW1):
        p = next(p for p in PARAMS if p[0] == key)
        items.append(knob(ref(atoms[key]), p[3], TIPS[key], x0 + col * KNOB_W, 2))
    for col, key in enumerate(ROW2):
        p = next(p for p in PARAMS if p[0] == key)
        items.append(knob(ref(atoms[key]), p[3], TIPS[key], x0 + col * KNOB_W, 17))
    xs = x0 + 4 * KNOB_W + 1
    items.append(label("FREEZE", xs, 18, 11))
    items.append(buttons(ref(choices["FREEZE"]), TIPS["FREEZE"], xs, 21, 11, 5))
    items.append(trigger_button(ref(tap), "TAP", TIPS["TAP"], xs, 27, 8, 5))
    items.append(led_item(ref(tap_led), TIPS["TAP"], xs + 8, 28, 3, 3))
    items.append(buttons(ref(gate), TIPS["TAP_GATE"], xs, 33, 11, 4))
    xr = x0 + 5 * KNOB_W + 2
    for row, key in enumerate(("MODE", "SYNC", "QUALITY")):
        items.append(label(key, xr, 2 + 9 * row, 24))
        if key == "SYNC":
            items.append(buttons(ref(choices[key]), TIPS[key], xr, 5 + 9 * row, 24, 5))
        else:
            items.append(popup(ref(choices[key]), TIPS[key], xr, 5 + 9 * row, 24, 5))
    items.append(label("BRUME", xr, 30, 24))
    items.append(label(FOOTER, 2, PANEL_H - 6, PANEL_W - 4))
    return panel("Main", items, PANEL_W, PANEL_H)


def document(core_binary, counter_binary):
    bindings = []

    def ref(target):
        wrapper = v("ObjectRef", 0)
        bindings.append((wrapper, target))
        return wrapper

    def wire(target, port=0):
        entry = connection(port=port)
        entry["Object"]["fields"]["source_component#248"] = ref(target)
        return entry

    audio_proxy = proxy_in(note=False)
    note_proxy = proxy_in(note=True)
    source = obj(2000, "audio_source_atom", {
        "settings#6194": settings([wire(audio_proxy)]), "channel_count#607": v("Byte", 0),
        "oversampling#608": v("Byte", 0), "port_color#10378": v("Int16", 999),
        "name#3639": v("String", "In"), "preset_identifier#3640": v("String", "IN"),
    })
    compensation = obj(1371, "delay_compensation_atom", {
        "settings#6194": settings([wire(audio_proxy)]), "channel_count#607": v("Byte", 0),
        "oversampling#608": v("Byte", 0),
    })
    atoms = {p[0]: decimal_atom(p[0], *p[2:]) for p in PARAMS}
    choices = {c[0]: indexed_atom(c[0], c[2], c[3], c[4]) for c in CHOICES + MODES}
    # the transport (as Polarity's Halftime): outport 0 playing, 1 beat time (f64), 2 beats per frame
    transport = obj(1839, "transport_component", {
        "settings#6194": settings(), "use_double_precision_beattime#10070": v("Bool", True),
    })
    gate = indexed_atom(GATE[0], GATE[2], GATE[3], GATE[4])
    tap = obj(239, "trigger_atom", {
        "settings#6194": settings(), "channel_count#607": v("Byte", 0), "oversampling#608": v("Byte", 0),
        "preset_identifier#701": v("String", "TAP"), "name#374": v("String", "Tap"),
        "short_name#821": v("String", "Tap"),
    })
    counter = nitro_atom(counter_binary, [wire(tap)],
                         [nitro_port("tap", 0, 1, 2, event="void")],
                         [nitro_port("tap_count", 0, 1, 3, output=True), nitro_port("flash", 1, 1, 1, output=True)])
    # TAP's flash LED (as Polarity's Normalizer: a Nitro audio outport -> value LED atom -> LED item)
    tap_led = obj(189, "value_led_atom", {
        "settings#6194": settings([wire(counter, 1)]), "channel_count#607": v("Byte", 0),
    })
    # the core's inputs, in its declaration order (nitro/device.nitro.in): (port info, source)
    ports = [(("in_lr", 2, 1), wire(compensation))]
    ports += [((p[1], 1, 1), wire(atoms[p[0]])) for p in PARAMS]
    ports += [(("beat_per_frame", 1, 1), wire(transport, 2)), (("beat_time", 1, 1, True), wire(transport, 1))]
    ports += [((c[1], 1, 3), wire(choices[c[0]])) for c in CHOICES]
    ports += [(("tap_count", 1, 3), wire(counter)), ((GATE[1], 1, 3), wire(gate))]
    ports += [((c[1], 1, 3), wire(choices[c[0]])) for c in MODES]
    ports += [(("transport_playing", 1, 3), wire(transport, 0))]
    inputs = [nitro_port(info[0], i, info[1], info[2], double=len(info) > 3) for i, (info, _) in enumerate(ports)]
    core = nitro_atom(core_binary, [source for _, source in ports],
                      inputs, [nitro_port("out_lr", 0, 2, 1, output=True)])
    output_proxy = proxy_out([wire(core)])

    items, expressions = [], []
    if PANEL_ART:
        import layout as art
        cells = art_cells()
        by_id = {p[0]: p for p in PARAMS}
        assert set(art.KNOBS) == set(by_id), set(art.KNOBS) ^ set(by_id)

        def visible_if(item, condition):
            expressions.append(obj(1728, "panel_expression", {
                "expression#6274": v("String", condition), "attribute_id#6316": v("Int16", 6309),
                "panel_item#6275": ref(item),
            }))

        def shown(name, condition):
            item = image(name, cells[name])
            items.append(item)
            visible_if(item, condition)

        # the native controls, under the panel image (they still take the mouse)
        for key in art.KNOBS:
            items.append(knob(ref(atoms[key]), "", TIPS[key], *art.knob_cell(key)))
        items.append(buttons(ref(choices["QUALITY"]), TIPS["QUALITY"], *art.QUALITY_GROUP))
        items.append(buttons(ref(choices["MODE"]), TIPS["MODE"], *art.MODE_GROUP, horizontal=False))
        for state in (0, 1):   # the toggle trick: the other state's half lies under the button
            group = buttons(ref(choices["FREEZE"]), TIPS["FREEZE"], *art.freeze_group_cell(state))
            items.append(group)
            visible_if(group, f"FREEZE == {state}")
            group = buttons(ref(gate), TIPS["TAP_GATE"], *art.tap_gate_group_cell(state))
            items.append(group)
            visible_if(group, f"TAP_GATE == {state}")
            group = buttons(ref(choices["SYNC"]), TIPS["SYNC"], *art.sync_group_cell(state))
            items.append(group)
            visible_if(group, f"SYNC == {state}")
        items.append(trigger_button(ref(tap), "", TIPS["TAP"], *art.TAP_HIT))   # over the gate's group
        items.append(image("bg", cells["bg"]))
        for key in art.KNOBS:
            for k, condition in enumerate(nearest_conditions(by_id[key], art.pointers(key))):
                shown(f"ptr_{key}_{k}", condition)
        for k in range(len(art.QUALITY)):
            shown(f"led_{k}", f"QUALITY == {k}")
        for k in range(len(art.MODES)):
            shown(f"mode_{k}", f"MODE == {k}")
        for state in (0, 1):
            shown(f"freeze_{state}", f"FREEZE == {state}")
            shown(f"tapgate_{state}", f"TAP_GATE == {state}")
            shown(f"sync_{state}", f"SYNC == {state}")
        # SYNC on: each knob's division under its label (DENSITY's only in granular mode, the
        # others in granular and looping: sync does nothing in the stretch and spectral modes), on
        # the same edges as the core's rounding (knob * 13, to the nearest)
        for key in art.DIVISION_CELLS:
            extra = " && MODE == 0" if key == "DENSITY" else " && MODE < 1.5"
            for k, condition in enumerate(nearest_conditions(by_id[key], len(art.DIVISIONS))):
                shown(f"div_{key}_{k}", f"SYNC == 1{extra} && {condition}")
        # TAP flashes on each tap (mouse or a mapped trigger): a native LED over the cap, last so it
        # is drawn over the art; small, so most of the cap still reaches the trigger under it
        items.append(led_item(ref(tap_led), TIPS["TAP"], *art.TAP_FLASH))
        # over it, the cap again with a round window: the (square) LED shows as a round light
        for state in (0, 1):
            shown(f"tapmask_{state}", f"TAP_GATE == {state}")
        main = panel("Main", items, art.W, art.H, expressions)
    else:
        main = native_panel(atoms, choices, tap, gate, tap_led, ref)

    body = obj(151, "device_contents", {
        "proxy_in_ports#177": v("ObjectList", owned(audio_proxy, note_proxy)),
        "child_components#173": v("ObjectList", owned(
            source, compensation, transport, *atoms.values(), *choices.values(), tap, counter, tap_led, gate, core)),
        "panels#6213": v("ObjectList", owned(main)),
        "proxy_out_ports#178": v("ObjectList", owned(output_proxy)),
        "device_UUID#385": v("Uuid", UUID), "device_name#386": v("String", NAME),
        "description#2057": v("String", DESCRIPTION), "creator#387": v("String", CREATOR),
        "category#390": v("String", "Audio FX"),
        "suggest_for_note_input#4846": v("Bool", False), "suggest_for_audio_input#4847": v("Bool", True),
        "settings#6194": v("NullObject"), "fft_order#6566": v("Byte", 0),
        "analysis_fft_order#11047": v("Byte", 11), "analysis_fft_fall_speed#11110": v("Byte", 1),
        "device_revision#13647": v("Byte", 1), "sleep_level_threshold#1977": v("Double", -96.0),
        "sleep_level_timeout#1978": v("Double", 0.55), "prevent_sleep#14608": v("Bool", True),
        "comment#388": v("String", ""), "keywords#389": v("String", KEYWORDS),
        "device_type#391": v("Byte", 0), "has_been_modified#392": v("Bool", True),
        "color_tint#13354": v("Color", [0.0, 0.0, 0.0, 0.0]),
        "header_area_panel#6417": v("NullObject"), "maximized_panel#7549": v("NullObject"),
        "synth_display_panel#10713": v("NullObject"), "synth_overview_panel#10727": v("NullObject"),
        "mixer_eq_panel#10992": v("NullObject"), "is_allowed_to_show_maximized_panel#10663": v("Bool", True),
    })

    ids = {id(item): index for index, item in enumerate(iter_owned_objects(body), 1)}
    for wrapper, target in bindings:
        wrapper["value"] = ids[id(target)]
    check_backward_refs(body)

    revision = hashlib.sha1(f"{UUID}/{REVISION_TAG}".encode()).hexdigest()
    return {
        "header": {"format_version": 3, "serialization_format": 2, "document_version": 207,
                   "object_offset": 0, "resources_offset": 0, "flags": 0},
        "metadata": metadata(revision), "body": body,
        "meta_nonce": "0" * 32, "body_nonce": "0" * 32,
    }


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--json", type=Path, help="also write the document JSON here")
    cli.add_argument("--native", action="store_true", help="the plain native panel, no drawn art")
    args = cli.parse_args()
    global PANEL_ART
    PANEL_ART = not args.native
    if PANEL_ART:
        subprocess.run([sys.executable, "-I", str(ART / "make_panel_art.py")], check=True)
    out = (args.out or HERE / "build" / f"{NAME}.bwdevice").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    core_src = HERE / "build" / "device.nitro"
    subprocess.run([sys.executable, "-I", str(HERE / "build_nitro.py"), str(HERE / "nitro/device.nitro.in"),
                    str(core_src), "-D", "IDENTITY=0"], check=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        tmp = Path(tmp)
        core_bin, counter_bin = tmp / "core.nitrobin", tmp / "counter.nitrobin"
        compiler_profiles.compile_source(core_src, core_bin, INPUTS)
        compiler_profiles.compile_source(HERE / "nitro/tap_counter.nitro", counter_bin, INPUTS)
        doc = document(core_bin.read_bytes(), counter_bin.read_bytes())
        source = tmp / "device.json"
        source.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        if args.json:
            args.json.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        candidate = tmp / out.name
        result = subprocess.run([str(CODEC), "from-json", str(source), str(candidate)],
                                capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise SystemExit(f"codec failed: {result.stderr or result.stdout}")
        candidate.replace(out)
    print(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
