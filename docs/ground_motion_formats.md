---
title: "Ground-Motion File Formats"
description: "A reference catalogue of the strong-motion file formats the toolkit can read — structure, units, reader status and sources — used to decide which readers to implement."
status: "partial"
tags: [ground-motion, io, formats, response-spectrum, nonlinear-dynamic]
category: [io]
related: [ground_motion_data.md, analysis.md]
---
# Ground-Motion File Formats

This is the working reference for earthquake ground-motion file formats.  It
records, per format, the on-disk layout, the unit convention, which reader
implements it, and where the authoritative spec lives.  It is maintained **by
hand** and is the first place to look before adding a reader.

Time-history **record** readers return their series in the canonical **SI**
system — acceleration in m/s², velocity in m/s and displacement in m, as each
format declares — see [Ground-Motion Data & Benchmark Sources](ground_motion_data.md)
§1, so callers scale to model units exactly once.  Response-**spectrum**
readers return spectral-acceleration ordinates (**Sa**) in **g**.

## Summary

| Format | Extension | Reader | Unit in file | Status |
|---|---|---|---|---|
| PEER (legacy) | `.at2` | `io.ground_motion.read_peer_record` | g | ✅ |
| PEER NGA (key=value) | `.at2` | `io.ground_motion.read_peer_record` | g | ✅ |
| PEER response spectrum | `.000 … .200` | `io.ground_motion.read_peer_spectrum` | g | ✅ |
| USGS NSMP SMC | `.smc` | `io.ground_motion.read_smc_record` | cm/s² | ✅ |
| Generic time-history CSV | `.csv` | `io.ground_motion.read_time_history_csv` | m/s² (assumed) | ✅ |
| SAC Steel | `.acc` | `io.ground_motion_formats.read_sac_record` | cm/s² | ✅ |
| DYNA 1.2 | `.asc` | `io.ground_motion_formats.read_dyna12_record` | declared (`UNITS`) | ✅ |
| RSP-MATCH type 2 | `.acc` | `io.ground_motion_formats.read_rspmatch2_record` | g | ✅ |
| K-NET / KiK-net | `.ns`/`.ew`/`.ud`… | `io.ground_motion_formats.read_knet_record` | gal (counts + scale) | ✅ |
| NBCC (Canada) | — | `io.ground_motion_formats.read_nbcc_record` | cm/s² | ✅ |
| PEER NRC (spectral-matched) | `.at2` | — | g | 🚧 |
| COSMOS | `.v2c` | `io.ground_motion_formats.read_cosmos_v2c_record` | cm/s² (declared) | ✅ |
| COSMOS response spectrum | `.v3c` | `io.ground_motion_formats.read_cosmos_v3c_spectrum` | cm/s² (→ g) | ✅ |
| CSMIP (CGS) Volume 2 | `.v2` | `io.ground_motion_formats.read_csmip_v2_record` | cm/s² | ✅ |
| CSMIP (CGS) response spectrum | `.v3` | `io.ground_motion_formats.read_csmip_v3_spectrum` | Sa in g | ✅ |
| LIS (Costa Rica) | `.lis` | — | gal | 🚧 |
| GeoNet-NZ | `.v1a`/`.v2a` | — | mm/s² (scaled) | 🚧 |
| RSP-MATCH type 1 | `.acc` | — | ambiguous | 🚧 |

Status key: ✅ reader implemented and tested · 🚧 documented but not yet
implemented (see the note in each section).

## Implemented formats

### PEER / PEER NGA (`.at2`)

Four header lines (title, event/station, units + optional filter points,
`NPTS`/`DT`).  The fourth line is either positional (`18000 0.0050 NPTS, DT`)
or key=value (`NPTS= 5106, DT= .0100 SEC`); `read_peer_record` handles both.
Acceleration is in **g** and converted to m/s² at read.

### PEER response spectrum (`.000 … .200`)

The extension is the damping ratio as a three-digit decimal.  Four header lines
(the fourth is `NO FREQ=…,DAMP=…: FREQ NO,FREQ,RD,RV,PRV,AA,PAA,MAG RAT,PER`),
then nine space-separated columns per row: period (s) is column 9 and absolute
spectral acceleration in **g** is column 6.  Periods are listed descending and
are re-sorted ascending by `read_peer_spectrum`.  The spectrum-library import
sniffs this header (`_sniff_peer_spectrum`) so a renamed/extension-less file
still routes correctly.

### USGS NSMP SMC (`.smc`)

27 header lines (11 text, 6×8 integers, 10×5 reals) + optional comment lines,
then 8 fixed-width values of 10 characters per line.  Acceleration in cm/s²,
converted to m/s² (`parse_smc` / `read_smc_record`).

### SAC Steel (`.acc`)

Two header lines; line 2 is `NPTS DT <filter values…>`.  Data read horizontally,
acceleration in cm/s², time step in seconds.  See `read_sac_record`.

### DYNA 1.2 (`.asc`)

64 `KEY: value` metadata lines, then one acceleration value per line.
`SAMPLING_INTERVAL_S`, `NDATA` and `UNITS` drive the read; the unit is mapped to
m/s².  See `read_dyna12_record`.

### RSP-MATCH type 2 (`.acc`)

Five header lines (title, `#Misfit`, `File Type: Accelerations (g)`,
`#Indentifier`, `NPTS= … , DT= … SEC`), then one value per line.  Acceleration in
**g**.  See `read_rspmatch2_record`.

### K-NET / KiK-net (`.ns`, `.ew`, `.ud`, `.ns1`, …)

Seventeen `Label  value` header lines, then eight raw integer counts per line.
The scale factor (header line 14, `Scale Factor N(gal)/M`) converts counts to
gal, and the sampling frequency (line 11) gives the time step.  See
`read_knet_record`.  Spec: `kyoshin.bosai.go.jp/en/knetascii/`.

### NBCC (Canada)

Seven header lines, then a `Time(unit) 1 2 3 …` column-counter line, then
columns of data — column 0 is time, each later column a channel (cm/s²).  See
`read_nbcc_record(column=…)`.

## Deferred formats

### PEER NRC (spectral-matched, `.at2`)

Seven header lines: a correction-method line, `OLD HEADERS FOLLOW`, an `OUTPUT
… TIME HISTORY (G'S): NIT = …` line, the old `NPTS/DT/AMAX`, the end-of-old
marker, and a new `NPTS= …, dt= …, SCALED BY …` line.  Parseable from the
layout, but the NRC (NRC-CNSC spectral matching) records are niche; a reader
can be added when a real file is available to pin the exact spacing.

### COSMOS (`.v2c`)

Self-describing: a 13-line text header (line 1 `Corrected acceleration (Format
v01.20 …)`), then an integer header and a real header, each introduced by a
``N …-header values follow on L lines, Format = (FMT)`` declaration, optional
``|`` comment lines, a data-section header (`N … data …, in <units> (FMT)`) and
fixed-width data ending at an ``End-of-data`` flag.  The value count and format
are declared per file, so the reader parses the Fortran format string.  See
`read_cosmos_v2c_record` — the series type (acceleration m/s², velocity m/s,
displacement m) is auto-detected from the declared unit; `dt` is read from
Rhdr(62), in msec.
Verified against the spec v1.20 worked example and the Silale 2021 (`us6000f02w`)
CESMD files.  Spec: `strongmotioncenter.org/vdc/cosmos_format_1_20.pdf`.

### COSMOS response spectrum (`.v3c`)

Same header as the V2 time-history file, then a ``N damping values …`` line, a
``M periods …, units=sec, Format=(…)`` line, the ``M`` periods, an approximate
Fourier spectrum, and ``Sd``/``Sv``/``Sa`` blocks for each damping.  See
`read_cosmos_v3c_spectrum` → ``(periods, damping, sa_g)`` with ``Sa`` (absolute
acceleration) converted from the declared unit to **g**.  Note `Sa` here is *absolute*
acceleration, not pseudo-spectral acceleration (which COSMOS omits as derivable).

### CSMIP (CGS) Volume 2 (`.v2`)

25-line text header, a 100-integer header (``16I5`` — 16 per line, last line 4)
and a 100-real header (``8F10.6`` — 8 per line, last line 4), then three
channels, each with an acceleration, velocity and displacement block.  Each
block is introduced by a ``N points of accel/veloc/displ data equally spaced at
DT sec, in <units>. (8f10.x)`` line and followed by 10-character fixed-width
values (8 per line).  See `read_csmip_v2_record(channel=…, kind=…)` — `kind` is
`accel` (m/s²), `vel` (m/s) or `displ` (m).  Note the summary line ``… points of
instrument- and baseline-corrected accel, veloc and displ data`` in the text
header is *not* a data-start line.

### CSMIP (CGS) response spectrum (`.v3`)

Text/integer/real headers (as V2), then a bare damping value, a 100-value period
block (the first ``N periods`` values are real), a ``Fourier amplitude spectra``
title + block, and a ``Damping = … Data of Sd,Sv,Sa,…`` title followed by seven
100-value blocks (`Sd`, `Sv`, `Sa`, `Pssv`, `ttSd`, `ttSv`, `ttSa`).  See
`read_csmip_v3_spectrum` → ``(periods, damping, sa_g)``; `Sa` is already a
fraction of **g** (single damping value per file).

### LIS (Costa Rica, `.lis`)

Thirty-four `Key: value` header lines (agency, event, station, soil type, PGA,
filter frequencies, …), then a channel-title line and columnar data in **gal**.

### GeoNet-NZ (`.v1a` / `.v2a`)

Sixteen 80-character alphanumeric lines, then 40 integers (`10I8`) and 60 reals
(`10F8.0`), then acceleration / velocity / displacement, ten values per line, in
mm/s².  The integer header holds the sample counts (indices 34–36); the real
header carries the instrument scale factor.  Spec:
`geonet.org.nz/data/supplementary/strong_motion_file_formats`.

### RSP-MATCH type 1 (`.acc`)

Two header lines (`Time history matched to spectrum: …`, then
`NPTS DT <extra>`); data in five columns per line.  The acceleration unit is not
stated in the available documentation, so a reader is deferred rather than
guessed (see .clinerules §12).

