# Brume

A granular audio effect for Bitwig Studio, built as a native Nitro device. Its DSP is a port of the Clouds module's four modes (granular processor, looping delay, pitch shifter / time stretcher, spectral processor), checked sample by sample against the original code. Brume adds a tempo sync, a modulatable tap gate and its own panel.

The DSP is a port of Emilie Gillet's MIT-licensed Clouds code (Mutable Instruments); see [Credits](#credits).

*Français plus bas.*

## Features

- **Four modes**: **Granular** (up to 64 overlapping grains read from a live recording), **Looping delay** (delay with tap tempo, pitch shifter and a frozen loop), **Pitch shifter / stretcher** (WSOLA time stretch) and **Spectral** (phase vocoder with quantization, warp and random phases).
- **Knobs**: Position, Size, Pitch (±24 semitones), Density, Texture, Dry / Wet, Feedback, Reverb and Spread. What each does depends on the mode; the tooltips say so.
- **Freeze** stops the recording and loops what is in the buffer (in Spectral mode, it holds the spectrum).
- **TAP** button, and a **Tap gate** (Off / On) that Bitwig can modulate: each rise taps. In Granular mode a tap fires one grain, in Looping delay it sets the delay time or the frozen loop length, in the other two modes it jumps or glitches.
- **Sync** (not in the original module): in Granular and Looping delay modes, Position, Size and Density step through note divisions from 1/64 to 2/1 of the host tempo.
- **Quality**: stereo 1 s, mono 2 s, lo-fi stereo 4 s or lo-fi mono 7 s (8-bit mu-law at 16 kHz), as on the module.
- The module's DSP runs at its own 32 kHz. Brume resamples to and from the host rate (a windowed-sinc converter, flat to 12 kHz) and keeps the dry signal at the host rate, delayed by the same 3.75 ms so wet and dry stay aligned.
- The device never sleeps: a frozen loop or a reverb tail keeps playing in silence.

## Requirements

- Bitwig Studio **6.1.7** or later. It was built and tested on Linux with 6.1.7 only.
- **Patchbay Mod Loader** with **Framework: Nitro Devices** (called **Custom Nitro Registration** in older releases). Bitwig does not load custom Nitro devices on its own.

## Install

1. Download a [Patchbay Mod Loader release](https://github.com/shaboogen-dev/Patchbay/releases) that supports your Bitwig version and follow `INSTALL.md` in the ZIP. On Windows and macOS you can use the [Patchbay Launcher](https://github.com/arius77R/patchbay-launcher/releases) instead.
2. Download this repository and keep the `Bitwig-6.1.7` folder somewhere permanent.
3. Close Bitwig. In Patchbay, enable **Framework: Nitro Devices**, open **Tools → Device Folders** and select the `Bitwig-6.1.7` folder. Click **Load** to start Bitwig.
4. Brume appears in the device browser under Audio FX. To get the preset, copy the `Presets` folder's file into `Bitwig Studio/Library/Presets/Brume`.

Register only one copy of Brume in Patchbay: every build has the same device ID.

## Updating

Close Bitwig and replace `Bitwig-6.1.7/Brume.bwdevice` with the new one. In projects that already use Brume, delete the device and insert it again: Bitwig keeps the drawings a device was created with, and loading a preset onto it does not update them.

## Presets

One preset by MindB: **Brume Modulated 01** (a patch with modulators on the knobs).

## Build from source

The sources are in [`source/`](source): the Nitro port (`clouds/nitro/`, the DSP in `nitro/lib/`), the device builder (`clouds/build_device.py`), the panel art (`clouds/panel/`, with its rendered images) and the tests. Building them gives the same `Brume.bwdevice` as the one in `Bitwig-6.1.7`, byte for byte.

1. Set up [polarity/bitwig-devices-blueprint](https://github.com/polarity/bitwig-devices-blueprint) as its [BUILD guide](https://github.com/polarity/bitwig-devices-blueprint/blob/main/docs/BUILD.md) says: its Python environment, the Nitro bridge (it uses the compiler from your own Bitwig installation) and the document codec. Brume looks for it in `~/bitwig-devices-blueprint`; set `BLUEPRINT` if it is somewhere else. Pillow and pycairo are needed for the panel art.
2. Clone the upstream Clouds sources, which the build reads the lookup tables from (they are not part of this repository):

   ```bash
   cd source
   mkdir -p upstream
   git clone --recurse-submodules https://github.com/pichenettes/eurorack upstream/eurorack
   ```

3. Build:

   ```bash
   <blueprint>/.venv/bin/python -I clouds/build_device.py --out build/Brume.bwdevice
   ```

Tests (optional): `sh clouds/reference/build.sh` compiles the original C++ Clouds as a desktop renderer (after the clone above); `python3 -I clouds/check_units.py` and `check_processor.py` then compare each block and the whole processor with it, sample by sample, and `check_device.py` compares the finished device. They need `clang`, `g++`, a JDK and your Bitwig installation (`BITWIG_HOME`, default `/opt/bitwig-studio`), through [`tools/nitro-ll`](source/tools/nitro-ll), which runs Bitwig's own Nitro front end from your install (it contains no Bitwig code). The panel images were rendered with Blender (`clouds/panel/render_panel.py`, `blender -b -P`) and are included, so Blender is not needed to build. The legends use the [Inter](https://rsms.me/inter/) font (SIL Open Font License, not included).

Contributions are welcome: open an issue or a pull request.

## Credits

Brume's DSP is a port of Emilie Gillet's MIT-licensed Clouds code (Mutable Instruments, <https://github.com/pichenettes/eurorack>). The upstream copyright and license are in [`source/THIRD_PARTY.md`](source/THIRD_PARTY.md). The upstream code itself is not included. The sample-rate converter, the tempo sync, the tap gate, the device and its panel are new.

Clouds and Mutable Instruments are trademarks of Mutable Instruments; Bitwig and Bitwig Studio are trademarks of Bitwig GmbH. This project is not affiliated with or endorsed by either.

## License

Copyright (C) 2026 MindB.

Brume (the device, its sources and the preset) is free software: you can redistribute it and/or modify it under the terms of the [GNU General Public License version 3](LICENSE) (GPL-3.0) as published by the Free Software Foundation. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the license for details. The parts ported from Clouds stay under their original MIT license as well, see [`source/THIRD_PARTY.md`](source/THIRD_PARTY.md).

---

## Français

Brume est un effet granulaire pour Bitwig Studio, sous forme de device Nitro natif. Son DSP est un port des quatre modes du module Clouds (processeur granulaire, delay en boucle, pitch shifter / time stretch, processeur spectral), vérifié échantillon par échantillon contre le code d'origine. Brume ajoute une synchro au tempo, un « tap gate » modulable et son propre panneau. Le DSP est un port du code Clouds d'Emilie Gillet (Mutable Instruments), sous licence MIT.

**Prérequis :** Bitwig Studio 6.1.7 ou plus récent, et Patchbay Mod Loader avec **Framework: Nitro Devices** (anciennement Custom Nitro Registration). Testé seulement sous Linux avec Bitwig 6.1.7.

**Installation :**
1. Installe Patchbay en suivant les étapes ci-dessus.
2. Dans **Tools → Device Folders**, sélectionne le dossier `Bitwig-6.1.7`, puis lance Bitwig avec **Load**.
3. Copie le preset dans `Bitwig Studio/Library/Presets/Brume`. Brume est dans le navigateur, sous Audio FX.

**Mise à jour :** remplace `Brume.bwdevice`, puis, dans les projets existants, supprime Brume et réinsère-le (recharger un preset ne met pas à jour les affichages d'un device déjà présent).

**Sources :** dans `source/`. Pour compiler, il faut cloner le code Clouds d'origine (voir « Build from source » plus haut) : il n'est pas inclus. Les contributions sont les bienvenues.

**Licence :** GNU GPL version 3 (GPL-3.0). Les parties portées de Clouds restent aussi sous leur licence MIT d'origine (`source/THIRD_PARTY.md`). « Clouds » et « Mutable Instruments » sont des marques de Mutable Instruments ; ce projet n'est ni affilié à eux ni approuvé par eux.
