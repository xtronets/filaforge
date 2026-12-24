<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.jpg">
    <img src="docs/logo-light.jpg" alt="FilaForge" width="600">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/xtronets/filaforge/releases/latest"><img src="https://img.shields.io/github/v/release/xtronets/filaforge" alt="Release"></a>
  <a href="https://github.com/xtronets/filaforge/actions/workflows/build.yml"><img src="https://github.com/xtronets/filaforge/actions/workflows/build.yml/badge.svg" alt="Build"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center"><a href="README.md">Polski</a> · <b>English</b></p>

# FilaForge

An OrcaSlicer plugin that builds filament profiles from open databases, the maker's data sheet and your own
measurements. Every value shows where it came from and how sure it is.

<p align="center"><img src="docs/filaforge.gif" alt="FilaForge" width="480"></p>

## FilaForge 1.0

The first stable release. The main things the 0.9 series and 1.0 brought:

- **The pre-flight check.** After every slice FilaForge reads the G-code and checks it against your measurements,
  the preset and the spool. Findings are fixed in one click. In 1.0 the window has tiles with icons, a count of
  findings and short findings with the details folded below.
- **Flow and part fan per kind of move** in one table with bars: you see at once which moves run at the flow limit
  and which go without fan.
- **Cooling that actually works.** FilaForge sets the fan min threshold's layer time and the overhang fan threshold,
  and the check warns when a preset leaves the fan, or the overhangs, without it.
- **Options in Settings:** the cooling check (layers too short, overhang fan, too much fan on materials that warp)
  and the print journal, which learns defect limits from your own prints.
- **One table for the whole plate**, Spoolman spools for every toolhead and slot, **Show layers**, shared
  temperatures with several filaments, a process change preview with undo.
- **Seven interface languages**: Polish, English, German, Czech, Slovak, Ukrainian and French.

The full list of changes is in [CHANGELOG.md](CHANGELOG.md).

## Contents

- [What it does](#what-it-does)
- [Where the data comes from](#where-the-data-comes-from)
- [How a value is chosen](#how-a-value-is-chosen)
- [A print process for the filament](#a-print-process-for-the-filament)
- [Material habits](#material-habits)
- [The pre-flight check](#the-pre-flight-check)
- [Preset review and history](#preset-review-and-history)
- [Print defects](#print-defects)
- [Requirements](#requirements)
- [Install, update, uninstall](#install-update-uninstall)
- [How to use it](#how-to-use-it)
- [Settings](#settings)
- [What it stores and where](#what-it-stores-and-where)
- [Privacy and network](#privacy-and-network)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [License](#license)

## What it does

- **Finds data about a filament** picked from Spoolman, from your OrcaSlicer presets or typed in (brand,
  material, kind) in several sources at once, and shows it in one table.
- **Improves the presets you already have**: on the *From OrcaSlicer* tab you pick one of your filament
  presets, and FilaForge fills it with the maker's data and saves it as a new preset marked FF. Your preset
  stays as it is, and its values (such as a flow ratio you set by hand) win over the maker's presets.
- **Reads makers' data sheets (TDS)** from a PDF file, or from the address of a PDF or product page: nozzle
  temperatures (including ranges that depend on print speed), bed, retraction, density, Vicat/HDT and drying.
- **Creates a filament preset in OrcaSlicer** in one click. It is a standalone preset with its own
  `filament_id`, so *Sync from AMS* and printer agents (such as U1 Control) can match it. The name carries the
  **FF** mark (e.g. `Sunlu PLA+ FF`), and the preset is limited to the selected printer.
- **Saves settings to Spoolman**, in the filament's `orca_settings` field, for every printer or only this
  printer model. Missing settings are added; settings already there with another value (such as an old
  flow ratio) are overwritten only when you tick them. Before writing you see what will be added, overwritten
  and kept. [Spooler](https://github.com/bloodf/spooler) turns them into presets.
- **Keeps your measurements**: nozzle and bed temperature, flow ratio, pressure advance, max flow and
  retraction. They are stored per filament, for every printer or one, and always win. Pressure advance and
  max flow are kept per nozzle diameter (0.4, 0.6…), since a value measured on 0.4 is wrong for 0.6.
- **Helps with OrcaSlicer's calibration**: for the flow ratio (YOLO, Pass 1/2), max flow, pressure advance,
  temperature and retraction tests it says how to read the result, works it out with the formulas from the
  OrcaSlicer wiki and puts it into your measurements.
- **Checks the sliced G-code before printing**: the flow of every kind of move, the preset against your
  measurements, filament on the spool, retractions and brim. You can switch between filaments in the report,
  apply available fixes, and recalculate and select the process in OrcaSlicer.
- **Diagnoses 15 print defects**: stringing, the first layer, layers splitting, dimensions, over- and
  under-extrusion, overhangs and bridges, lifting corners, seam and zits, ghosting, holes on top, gaps at the
  walls, curling edges, supports and layer shift. It orders the causes by material, settings and measurements,
  fixes one thing at a time, learns from how the print came out and from similar filaments, and keeps the whole
  fix history in one place.
- **Knows material habits**: slower PETG bridges, the bridge fan, the chamber and fan-free first layers for
  ABS/ASA/PC/PA, a warning for an open printer. Every factor can be changed in the **Materials** window.
- **Sets the cooling** for the material (lowest/highest fan, auxiliary fan, shortest layer time, full fan from a
  layer) and for the kind of print: "detail and overhangs" and "strength" preset variants.
- **Keeps presets in order**: **Review** finds missing and conflicting values and presets left behind by an
  OrcaSlicer update, and brings changes you made by hand in OrcaSlicer into your measurements.
- **Keeps a history**: before an FF preset is replaced or removed, the earlier version is kept to compare
  and restore.
- **Calculates a print process for the filament**: speeds lowered to its max flow, material habits, bridges,
  accelerations, printer limits and a variant for small parts.
- **Interface in seven languages**, in OrcaSlicer's light and dark themes.
- **Works offline** with OrcaSlicer's presets, your measurements and answers fetched earlier.

## Where the data comes from

| Source | What it gives | Kind |
|---|---|---|
| [Open Filament Database](https://openfilamentdatabase.org) (MIT) | nozzle and bed ranges, density, max flow, fan, drying, the data sheet's address, the matching OrcaSlicer preset | maker |
| The maker's data sheet (PDF or product page) | nozzle range per print speed, bed, retraction, Vicat/HDT, density, drying | maker |
| [SpoolmanDB](https://github.com/Donkie/SpoolmanDB) (MIT) | temperatures, density | maker |
| OrcaSlicer's presets | the maker's preset for this filament on your printer, and the generic preset of the material | preset / generic |
| Your preset picked on the *From OrcaSlicer* tab | the values you print with now; it is the new preset's base | preset (ahead of the maker's preset) |
| Your measurements, and the `orca_settings` already in Spoolman | anything you calibrated | tested |

## How a value is chosen

Each setting in the table has a value, its origin (colour), a confidence (bars) and the values the other
sources gave. Confidence rises when sources agree.

Order of precedence:

1. **Tested**: your measurement always wins.
2. **Maker**: values declared in the databases and the data sheet. Nozzle and bed temperatures are picked
   inside the maker's range, by how trustworthy each source is. When the data sheet gives temperatures per
   print speed, the band matching your printer's process speed is used.
3. **Preset**: a value from an OrcaSlicer preset is kept only when it is inside the maker's range.
4. **Estimated**: e.g. max flow worked out from the maker's print speed.
5. **Generic**: the material's generic preset value, when there is nothing better.

You tick which settings go into the preset and into Spoolman. Settings equal to the base preset are hidden by
default; a link below the table shows them.

## A print process for the filament

The **Print process for this filament** card takes the selected printer process and makes a copy that
inherits it (`inherits`), changing only what is needed:

- **Speeds** are capped at the filament's max flow: v = flow / (h · (w − h·(1 − π/4))), where h is the layer
  height and w the line width. This covers walls, infill, top surface, gap fill, small perimeters, scarf seams,
  supports and their interface, and bridges. Bridges use the cross-section of a round strand.
- **Material habits**: PETG and silk PLA get slower outer walls and top surfaces. ABS, ASA and carbon-filled
  materials are a little slower, PC and PA about 70%. TPU runs at about 30%, never above 60 mm/s, with gentler
  accelerations. You can change every one of these factors, see [Material habits](#material-habits).
- **Bridges**: PETG gets slower bridges (×0.8), since a slow bridge with a gentle fan strings and sags less.
  PLA stays as it is. The bridge acceleration is set so a bridge reaches its speed in about 25 ms and the
  strand isn't torn at the start (at least 500 mm/s²).
- **Printer limits**: no speed or acceleration goes above the machine limits in the printer profile.
- **Variants**: *Regular parts*, *Small parts (up to 40 mm)* with slower walls and accelerations, or
  *From the parts on the plate*, which picks the variant from the sizes of the models on the plate.

Every change shows the current value, the new one and the reason. The process is saved in OrcaSlicer as,
for example, `0.20mm Standard Sunlu PLA+ FF`.

## Material habits

The **Materials** button in the header opens the table of rules FilaForge uses for each kind of material (PLA,
silk PLA, PETG/PCTG, ABS, ASA, PC, PA, carbon-filled, TPU). They are rules of thumb, not the maker's data, so
you can change them. Changes are kept in `settings.json`; **Restore defaults** goes back to FilaForge's values.
A material without a row (HIPS, PP, PVA and so on) keeps its base preset's values.

- **Speeds and accelerations (×)**: process factors for the outer wall, inner walls, top, infill, bridges and
  accelerations. 1 = unchanged. An empty field in a group takes the "All" column. A factor only lowers a
  speed, it never raises one.
- **Cooling** (the second table):
  - **Min and Max (%)** (`fan_min_speed`, `fan_max_speed`): part fan on long and short layers. By default
    PLA and TPU 100/100, PETG 30/60, ABS 10/30, ASA 10/35, PC 0/30, PA 15/50.
  - **Bridges (%)** (`overhang_fan_speed`): part fan on bridges and overhangs. By default PLA 100%, PETG 60%,
    ABS and ASA 50%, PC 40%, PA 60%.
  - **Full from layer** (`full_fan_speed_layer`): from this layer the part fan runs at full speed. PLA and
    PETG 3, ABS, ASA and PA 4, PC 5.
  - **Min layer time (s)** (`slow_down_layer_time`): a shorter layer slows down and gets the highest fan.
    PLA 8, PETG 10, ABS, ASA and PA 12, PC 15.
  - **Aux (%)** (`additional_cooling_fan_speed`): the auxiliary fan. PLA 70%, PETG 20%, materials that warp
    0%. Set only when the printer profile has an auxiliary fan (`auxiliary_fan`).
- **Layers without fan** (`close_fan_the_first_x_layers`): ABS and ASA 3, PC 4, PA 3, so the first layers
  stick to the bed.
- **Chamber** (`chamber_temperature`): ABS and ASA 45 °C, PC 55 °C, PA 45 °C. Set only when the printer
  profile has chamber temperature control (`support_chamber_temp_control`); FilaForge then also turns on
  `activate_chamber_temp_control`.
- **Needs enclosure**: ABS, ASA, PC and PA. When the printer doesn't heat its chamber and nothing says it is
  closed, the result and the process show a warning with a **My printer is enclosed** button. FilaForge
  remembers that for the printer and then suggests warming the inside up before printing instead.

The filament preset values show as **Estimate** in the results table. A maker's preset, a data sheet and your
own measurement win over them; they only replace the value of the material's generic preset.

## The pre-flight check

OrcaSlicer tells the plugin about every exported G-code, including the preview after slicing. FilaForge reads
it in the background, without slowing OrcaSlicer down, and works out the time, filament used (per extruder),
layers, retractions (firmware `G10`/`G11` too) and the flow in mm³/s for every kind of move. Peaks are taken as
p99, so single short segments don't raise false alarms. On the first run OrcaSlicer asks for permission to read
the `orcaslicer_model` folder, where it writes the G-code preview. The permission is remembered.

The report opens with a table of the toolheads or slots in use: filament, nozzle, usage, spool remaining and the
top finding. Select a row to see that filament's details. Then FilaForge checks:

| Finding | When | What you can do |
|---|---|---|
| Profile doesn't match your measurements | a preset value differs from your measurement | **Fix**: saved in an FF preset |
| Flow above your measurement | a kind of move's p99 is over the measured limit | **Preview process changes**, then **Save and select process** |
| Printing at the preset's limit | no measurement, and moves reach the preset's limit | **The limit is checked** or **Enter the test result** |
| Not enough filament | the selected Spoolman spool won't last, or only just | change the spool |
| Many retractions | PETG, TPU, PA over the per-layer threshold | **Fix**: avoid crossing walls on travel |
| First layer without a brim | ABS, ASA, PC, PA with a large first layer | **Fix**: outer brim |
| Different material temperatures | several filaments with different bed or chamber temperatures | pick a shared value |

- **Fix all** (next to the count of findings, when two or more have a fix) writes every fix at once. A process
  change goes into the FF process already made from the same base for this filament, and FilaForge selects it (with
  a way back). When a new FF copy of the filament is made, the message names it for you to select in OrcaSlicer.
- **Show layers** on flow and retraction findings expands the layer and Z-height ranges.
- **Flow and part fan per kind of move**: for every kind of move a bar for its share of the time, a flow bar (mean,
  a p99 tick, a dashed limit line) and a mean fan bar. Red: above the filament's limit, orange: from 90% of it,
  blue: moves held back by a preset limit lower than your measurement. The fan is red or orange when a move runs
  mostly without the fan the preset asks for. Moves under 1% of the time are folded. Flow up to 2% over the preset's
  limit counts as "at the limit".
- **The part fan barely runs** (always): the fan min threshold's layer time is not longer than the max threshold's,
  so OrcaSlicer runs the fan only on very short layers. **Fix** sets 60 s.
- **The spool.** Pick the spool loaded in a toolhead or slot from Spoolman. FilaForge remembers it per printer,
  toolhead and slot and suggests it again after a restart, for you to confirm. Without a selected spool the
  remaining weight is unknown: FilaForge doesn't guess which spool is loaded.
- **Shared temperatures.** With several filaments it compares the bed (first and later layers) and chamber
  temperatures of their presets. With a saved PEI plate range it also flags a first-layer target outside it.
- **Comparing slices.** The last two slices of the same plate side by side: process, time, usage and highest p99.
- **The process.** The preview groups changes by extruder variant. After saving, the FF process is selected in
  OrcaSlicer, and **Return to previous process** undoes that during the session. A stale preview, e.g. after
  changing the printer, is rejected.

Fixes only work on a current report with a matching filament, printer and process. They are saved in FF presets
and processes; yours stay untouched. Slice the plate again after a fix. **Check again** repeats the read of the
last G-code, e.g. after you approve the folder permission.

### Optional features (switched on in the settings)

Both are off by default. Switch them on in **Settings**, under **Optional features**.

- **Cooling check.** The check also reads the part fan from the G-code (M106):
  - **Layers too short**: at least three layers shorter than 75% of the shortest layer time that OrcaSlicer couldn't slow
    down any further. **Fix** lowers the minimum speed when slowing down, or turns slowing down for cooling on.
  - **Too little fan on overhangs**: overhangs and bridges below 80% fan (PLA) or 40% (PETG, TPU). **Fix** sets the
    overhang and bridge fan.
  - **Too much fan**: ABS, ASA, PC and PA printed at over 50% fan on average. **Fix** caps the fan at 50%.
  - **Overhangs without the overhang fan**: a high overhang fan threshold (such as 95%) keeps the fan off overhangs.
    **Fix** sets 25%.
- **Print journal.** Below the findings you log how a print came out: **Good** or a defect from the list. The entry
  keeps numbers from the G-code: p99 flow, mean retractions per layer and the share of layers too short. Once a printer
  and material have at least 5 entries, at least two with the same defect, FilaForge looks for the value from which
  that defect showed up, and warns (**Your prints warn**) when a new print reaches it. The journal is in
  `<OrcaSlicer data>/filaforge/journal.json`; remove an entry under **Latest entries**.

## Print defects

The **Defects** button in the header helps fix what went wrong in a print. Pick the defect from the list:

<p align="center"><img src="docs/defects.png" alt="The Print defects window" width="760"></p>

stringing · first layer not sticking · layers splitting and cracking · dimensions, holes, elephant foot ·
over-extrusion · under-extrusion · drooping overhangs and bridges · corners lifting · seam and zits ·
ghosting (ringing) · holes on top · gaps at the walls · curling edges · supports · layer shift.

**A diagnosis, not one fixed tweak.** Every defect has several possible causes. FilaForge puts them in order,
likeliest first, from:

- **the material**: PETG and nylon get drying first; ABS/ASA/PC in an open printer get the enclosure first;
  PLA in a closed printer can overheat the heatsink;
- **the settings you printed with**: the temperature within the preset's range, direct drive or Bowden
  retraction, fan, flow, brim; a fix never goes outside the preset's range or the material's limits (e.g. a PLA
  bed stays at 65 °C or below);
- **your answers** to one or two questions, e.g. whether the filament was dried or where the layer lets go;
- **your measurements**: sizes from calipers, a single wall's thickness, a saved flow ratio;
- **what you already tried** on this filament.

How some fixes are calculated:

- **Dimensions**: from two different outside sizes (e.g. 20 and 100 mm) FilaForge tells material shrinkage
  (`filament_shrink`) from walls that are offset (`xy_contour_compensation`). Holes get their own compensation.
  When the outside is too big and the holes too small by about the same, it asks for a flow calibration first.
- **Flow ratio from a wall**: a cube in vase mode, the wall measured with calipers, new flow ratio =
  flow ratio × line width / measured wall.

Some causes aren't settings: drying, washing the plate, levelling, Z offset, a clogged nozzle, a draft, a
loose belt, resonance calibration. FilaForge says so instead of changing something blindly.

**Test prints.** Where a test beats guessing, the cause names the OrcaSlicer calibration test (flow, pressure
advance, max flowrate, temperature tower, retraction, input shaping) and what to read from it. **Enter the
test result** takes you to the calculator in "Your measurements" with that test picked, so the result goes
straight into your measurements.

**One change at a time, and a loop after the print.** The change goes into the FF filament or process preset
(with its history). When you printed with your own preset, FilaForge makes an FF copy of it and fixes that.
After the print, answer in the same window:

| Answer | What happens |
|---|---|
| Fixed, Better | The change stays. Filament values go into your measurements, so the next preset gets them too. After "Better" the plan can offer the next step of the same cause. |
| No change, Worse | The change is undone and that cause drops to the bottom of the list. Go on to the next one. |

**Fix history.** The **Fix history** button in the Defects window lists every attempt for the filament on the
plate (or for all filaments): the defect, the cause, the changed values, the preset, the outcome and the date.
FilaForge learns from it: a fix that helped another filament of the same kind on the same printer moves up the
plan with a "helped with: …" tag, and one that didn't moves a little down.

## Preset review and history

The **Review** button in the header checks the filament presets FilaForge made and your own; the number on it
says how many things are worth a look. Presets not made by FilaForge are never changed: they can only be opened
in FilaForge to make a new preset from them.

| What it finds | What you can do |
|---|---|
| **You changed a value by hand in OrcaSlicer**: PA, flow, max flow, temperatures, retraction or fan, in an FF preset or a preset saved from one | **Keep as my measurement**: the value goes into your measurements (for that printer and nozzle), so the next preset gets it too; when the preset was made from a spool, into Spoolman as well. Or **Leave it, don't ask**. |
| **Your measurement differs from an FF preset** | **Put measurement in preset** |
| **OrcaSlicer updated the base preset** (e.g. after an OrcaSlicer update) | **Refresh on the new base**: the base's new values, while what FilaForge set and what you changed stays |
| Base preset gone, preset file deleted by hand, OrcaSlicer didn't load a preset | Remove from list, Repair (processes), Remove |
| No max flow, PA on but 0, nozzle temperature outside the preset's range, min fan above max, missing parent preset | **Open in FilaForge** |
| Presets with identical settings | information; an FF duplicate can be removed |

The review also runs on its own when the tab opens, and tells you when it notices a change made in OrcaSlicer.

**History** (**Saved** → **History…**): before FilaForge replaces or removes one of its presets, it keeps the
earlier version, up to 20 per preset. Compare any of them with the current one (**Show changes**) and restore it.
Restoring keeps the current version too, so a restore can be undone. A removed preset comes back with the printer
and spool it was made for.

## Requirements

- OrcaSlicer **2.5** or newer, with plugin support, on **Windows, macOS or Linux**. The plugin is plain Python
  with no extra libraries, so one `.whl` works on every system.
- Optional: [Spoolman](https://github.com/Donkie/Spoolman), to pick spools and save settings. Everything else works without it.
- Optional: [Spooler](https://github.com/bloodf/spooler). If you have it, FilaForge takes the Spoolman address from it.

## Install, update, uninstall

**Install**

1. Download `filaforge_any.whl` from [Releases](https://github.com/xtronets/filaforge/releases/latest).
2. In OrcaSlicer open the **Plugins** menu (on Windows and Linux it is under the ▾ next to File, on macOS in the
   menu bar at the top of the screen).
3. Click **Install local plugin** and pick the downloaded file.
4. Tick **Activate** and allow what the plugin asks for: a background thread, its own folder and the network
   addresses listed in [Privacy and network](#privacy-and-network).
5. The **FilaForge** tab appears next to Prepare, Preview and Device.

**Update**: install the new `.whl` the same way, then restart OrcaSlicer. Your settings, measurements and
presets are kept.

**Uninstall**: remove the plugin in the **Plugins** menu. Remove FilaForge's presets first in the **Saved**
window or in OrcaSlicer. You can then delete the `<OrcaSlicer data>/filaforge/` folder by hand.

## How to use it

1. **Pick the filament.** On the *From Spoolman* tab pick a spool from the list (there is a search box). On the
   *From OrcaSlicer* tab pick one of your filament presets for this printer; FilaForge reads the brand,
   material, kind and colour from it. On the *Manual* tab type the brand, material and kind; kinds are
   suggested from Open Filament Database.
2. **Optionally add a data sheet**: paste the address of a PDF or product page, or pick a PDF file.
3. Click **Find data**. The sources bar shows what was found in each source.
4. **Review the table** and untick what you don't want.
5. Click **Create preset in OrcaSlicer**. The preset appears under Filament → User presets.
6. Optionally click **Save to Spoolman…**: choose the section (every printer or only this model), check the
   plan and confirm.
7. After calibrating, enter the results in **Your measurements**. Or use **OrcaSlicer calibration**: pick the
   test, enter what you read from the print (such as the block's modifier or a height) and click **Put into
   measurements**. Then click **Save and recalculate**.
   Above the measurements you see the test order and what is already measured. In **Adaptive pressure
   advance** you can enter PA by flow and acceleration; FilaForge picks the points to measure from the last
   sliced print.
8. In **Print process for this filament** pick a process and a variant, click **Calculate**, then
   **Save process in OrcaSlicer**.

**Without Spoolman** the plugin works as usual: it opens on the *From OrcaSlicer* tab with your presets (or on
*Manual* when you have none of your own), and the Save to Spoolman button is hidden. Finding data, presets, your measurements and the print process work the same.

The **Saved** button in the header lists every preset and process made by FilaForge, and removes them.

**Cooling for the print**: OrcaSlicer keeps every fan setting in the filament preset, not in the process.
So next to the preset name you pick the cooling, and FilaForge makes a separate filament preset:
- **Standard**: the values from the results table.
- **Detail and overhangs**: highest fan +20 points, bridge and auxiliary fan +20, shortest layer time +4 s.
  Materials that warp get 50% at most. "detail" is added to the name.
- **Strength**: lowest and highest fan at about 60%, the auxiliary fan halved, bridges unchanged. The layers
  bond better, so it suits functional parts. "strength" is added to the name.

**Preset names**: FilaForge adds the **FF** mark and leaves out `@printer`. If a preset with the same name
already exists for another printer, the printer model is added in brackets, e.g.
`Sunlu PLA+ FF (Snapmaker U1)`.

## Settings

| Setting | Description |
|---|---|
| Spoolman address | e.g. `http://192.168.1.2:7912`. When empty and Spooler is installed, Spooler's address is used. |
| Language | Automatic (system language) or manual: Polish, English, German, Czech, Slovak, Ukrainian or French. Some detailed troubleshooting descriptions are in English. |
| Search online | Off = only OrcaSlicer's presets, your measurements and answers fetched earlier. |
| Materials (its own button) | Factors and estimates for each material, see [Material habits](#material-habits). |

## What it stores and where

`<OrcaSlicer data>` is OrcaSlicer's data folder: `%APPDATA%\OrcaSlicer` on Windows,
`~/Library/Application Support/OrcaSlicer` on macOS and `~/.config/OrcaSlicer` on Linux (in Flatpak
`~/.var/app/io.github.softfever.OrcaSlicer/config/OrcaSlicer`). FilaForge finds it by itself.

| What | Where |
|---|---|
| Filament and process presets | a separate **FilaForge** bundle in your user presets: `<OrcaSlicer data>/user/<account>/_local/filaforge/` |
| Settings | `<OrcaSlicer data>/filaforge/settings.json` |
| Your measurements | `<OrcaSlicer data>/filaforge/measured.json` |
| Preset history | `<OrcaSlicer data>/filaforge/history/` |
| Defect fix history | `<OrcaSlicer data>/filaforge/defects.json` |
| Presets OrcaSlicer refused | `<OrcaSlicer data>/filaforge/refused/` (to attach to a bug report) |
| Cached internet answers | `<OrcaSlicer data>/filaforge/cache/`. Filament data is kept for half a year; **Refresh from the internet** fetches it anew. Without a network an older copy is used. |
| Log | `<OrcaSlicer data>/filaforge/filaforge.log` |
| Settings in Spoolman | the filament's `orca_settings` extra field. Density, diameter and price stay in Spoolman's own fields. |

## Privacy and network

FilaForge connects only to:

- `api.openfilamentdatabase.org` (Open Filament Database),
- `api.github.com` and `raw.githubusercontent.com` (SpoolmanDB and OrcaSlicer's presets),
- your Spoolman,
- the data sheet sites you give it.

It sends nothing about you or your prints. It writes to Spoolman only what you confirm.

OrcaSlicer asks for permission for network addresses when the plugin starts. When you give a data sheet from a
new site, FilaForge remembers the address and asks for it at the next OrcaSlicer start. Until then you can pick
the PDF file instead.

## Troubleshooting

- **The tab icon didn't change after an update.** Quit OrcaSlicer completely and start it again. OrcaSlicer
  unpacks the plugin from its own copy of the `.whl` at start, so update through *Install local plugin*, not by
  replacing files.
- **"Set the Spoolman address in Settings."** Enter the Spoolman address in **Settings**, or set it up in Spooler.
- **A data sheet from a new site won't download.** Restart OrcaSlicer and allow the new address, or pick the PDF file.
- **No maker preset.** FilaForge uses the material's generic preset and says so in the sources bar.
- **"Local bundle contains an invalid preset".** Since 0.7.1 FilaForge fixes this itself (0.9.0 adds the filament colour cause): a preset OrcaSlicer
  refuses is made standalone or set aside into History, and a value it refuses is taken from the base preset.
  If the error stays, attach the file from the `refused/` folder to your report.
- **The check shows nothing after slicing.** OrcaSlicer blocked the G-code read. Approve the access prompt for
  the `orcaslicer_model` folder (or restart OrcaSlicer to see it again) and click **Check again**.
- **Something went wrong.** Details are in `<OrcaSlicer data>/filaforge/filaforge.log`. Report it in
  [Issues](https://github.com/xtronets/filaforge/issues) with that file attached.

## Development

```
python3 -m unittest discover -s tests          # core and plugin, with a fake OrcaSlicer
python3 scripts/build.py                       # dist/filaforge_any.whl
python3 scripts/vendor_pypdf.py pypdf-*.whl    # refresh the vendored PDF reader
```

- `src/filaforge/core/`: the core, independent of OrcaSlicer (sources, merge, measurements, processes, preset writing, Spoolman).
- `src/filaforge/plugin.py` and `__init__.py`: the OrcaSlicer tab and the page's messages.
- `src/filaforge/ui/page.html`: the interface (PL/EN).
- `src/filaforge/_vendor/pypdf/`: vendored [pypdf](https://github.com/py-pdf/pypdf) 5.4.0 (BSD).

**Tests on three systems**: the *Build* workflow runs the tests on Windows, macOS and Linux before it builds
`filaforge_any.whl`.

**Test in a real OrcaSlicer**: the *Real OrcaSlicer* workflow runs the Linux OrcaSlicer (2.5.2 and the latest) on a
virtual screen with a clean data folder and the plugin installed. The plugin tests itself (`src/filaforge/selftest.py`,
only when `FILAFORGE_SELFTEST` is set): the plugin API, presets, research, saving and removing a preset and a process.
A second job checks in a browser that no card is cut off in a short window (`tests/layout_check.py`). It runs on every
change and weekly, so a new OrcaSlicer that breaks the plugin shows up before users see it.

**Releasing**: raise `VERSION` in `src/filaforge/plugin.py`, push, then publish a release tagged `v<VERSION>` on
GitHub. The *Build* workflow runs the tests, builds `filaforge_any.whl` and attaches it to the release. The *Publish to Orca Cloud* workflow sends the same version to Orca Cloud
(the repository has to be connected in Orca Cloud: *Edit plugin → GitHub publishing*).

**Test version**: set `VERSION` to, say, `1.3.0-beta.1` and publish the release with *Set as a pre-release*
ticked. It gets the plugin file but does not go to Orca Cloud. Release the full version afterwards as a new
release with its own tag: just unticking *pre-release* sends nothing.

## License

[MIT](LICENSE) © xtronets. Data comes from Open Filament Database and SpoolmanDB (both MIT) and from
OrcaSlicer's presets. The vendored pypdf is under the BSD license.
