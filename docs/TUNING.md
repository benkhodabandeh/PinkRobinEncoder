# Tuning — measured values

Every quality number in `config.py` and `planner.py` comes from the sweeps below.
They were produced with the same FFmpeg features the app uses (libx264, libx265,
libvmaf with `bin/vmaf_v0.6.1.json`) so the encoders, the metric and the pipeline
match the shipped product. The x265 sweeps used a 10-bit encoder; the shipped
build is 8-bit, and the 8-bit section below records the difference.

## Reference set

| id | source | character |
|---|---|---|
| `sintel` | Sintel trailer, 6 s @ 1080p24 | CG feature look, fine dither, dark gradients — the *hard* case at high quality |
| `jelly` | Jellyfish 1080p, 6 s @ 24p | very high spatial detail, low temporal change — the *hard* case at low bitrate |

Both were re-wrapped losslessly (FFV1) first, so VMAF measures the encoder, not
the source compression. Delivery-size references are produced with the app's
exact scaler (`lanczos+accurate_rnd+full_chroma_int+full_chroma_inp`), and 4K
pairs are brought to 1080p before scoring, the way 4K is normally judged.

Method: encode → decode → `libvmaf` against the scaled reference → pooled mean.
Size is the largest single factor in the numbers below; a ±0.2 VMAF difference
is noise.

## CRF → VMAF, 1080p, preset `slow`

| CRF | x264 sintel | x264 jelly | x265 10-bit sintel | x265 10-bit jelly |
|---|---|---|---|---|
| 16 | 97.01 | 99.13 | – | – |
| 17 | – | – | 97.21 | – |
| 18 | 96.50 | 98.09 | 97.02 | 99.55 |
| 20 | 95.80 | 96.62 | 96.50 | 98.86 |
| 22 | 95.03 | 94.70 | 95.91 | 97.82 |
| 24 | 93.80 | 92.27 | 95.16 | 96.40 |
| 26 | 92.05 | 89.22 | 94.24 | 94.51 |
| 27 | – | – | – | 93.3 (interpolated) |
| 28 | – | – | 93.10 | 92.09 |

The two codecs do **not** share a CRF scale: x265 CRF 27 is still worth
VMAF 93, while x264 CRF 27 lands near 91. The intent ladders reflect that.

`QUALITY_INTENTS` targets and the CRF that meets them on both references:

| intent | target VMAF | x264 | x265 10-bit |
|---|---|---|---|
| Archive | ≥ 97.0 | 16 | 17 |
| High | ≥ 96.0 | 18 | 20 |
| Balanced | ≥ 95.0 | 21 | 23 |
| Compact | ≥ 92.0 | 24 | 27 |

`Compact` at x264 24 is the tightest fit (92.27 on `jelly`); anything larger and
the detailed reference drops below the target.

## Resolution is not neutral for CRF

Same CRF, same encoder, three delivery sizes (x264 fast, x265 fast):

| codec | CRF | 720p | 1080p | 4K |
|---|---|---|---|---|
| x264 | 18 | 95.56 | 96.32 | 97.64 |
| x264 | 22 | 93.75 | 94.74 | 96.82 |
| x264 | 18 (jelly) | 97.36 | 97.74 | 99.95 |
| x265 | 20 | 94.96 | 95.11 | 97.03 |
| x265 | 24 | 92.88 | 93.03 | 96.01 |

A 720p encode loses ~0.8 VMAF at the same CRF; a 4K encode gains 1.3–2.2,
because it has four times as many pixels to distribute the error over. Hence
`config.CRF_HEIGHT_OFFSETS`: x264 `720: -2, 2160: +2`, x265 `720: 0, 2160: +2`.

Verified after the change (fast preset):

| check | VMAF | 1080p baseline at the intent CRF |
|---|---|---|
| x264 CRF 19 @ 720p, sintel | 95.19 | 95.22 |
| x264 CRF 19 @ 720p, jelly | 96.62 | 95.43 |
| x265 CRF 23 @ 720p, sintel | 93.50 | 93.66 |
| x264 CRF 23 @ 4K, sintel | 96.53 | 95.22 |
| x265 CRF 25 @ 4K, sintel | 95.70 | 93.66 |

## Encoder preset: what speed actually costs

1080p, x264 CRF 21 / x265 CRF 23:

| x264 preset | VMAF sintel | VMAF jelly | kbps sintel | seconds (6 s clip) |
|---|---|---|---|---|
| veryslow | 95.98 | 95.90 | 2935 | 8.1 / 14.4 |
| slower | 96.02 | 96.08 | 3058 | 4.8 / 8.4 |
| slow | 95.44 | 95.74 | 3181 | 2.5 / 4.0 |
| medium | 95.36 | 95.70 | 3222 | 1.8 / 3.0 |
| fast | 95.22 | 95.43 | 3331 | 1.7 / 2.5 |
| faster | 94.97 | 95.25 | 3209 | 1.3 / 2.0 |

| x265 preset | VMAF sintel | VMAF jelly | seconds (6 s clip) |
|---|---|---|---|
| slower | 95.83 | 97.42 | 46.3 / 76.3 |
| slow | 95.57 | 97.16 | 12.6 / 21.0 |
| medium | 94.26 | 94.86 | 4.8 / 7.0 |
| fast | 93.66 | 93.71 | 3.7 / 5.4 |

Two conclusions shaped the code:

- x264 drops only ~0.2 VMAF from `slow` to `fast`, so the fast budget costs no
  CRF compensation. `veryslow` is not better than `slower` on quality — it is
  ~4 % smaller for twice the time, which is the right trade for "No limit".
- x265 loses 1.3–2.3 VMAF going from `slow` to `medium` and 1.9–3.5 to `fast`.
  The fast budget therefore uses `medium` **and** lowers CRF by 2
  (`SPEED_BUDGETS[...]["x265_crf_delta"]`), which measured 95.26 (sintel) /
  96.57 (jelly) against 95.57 / 97.16 for `slow` — near-identical quality at
  2.6–3x the speed for ~20 % more bits.

## Two-pass ABR: a fixed bitrate is not a fixed quality

1080p, preset `medium`, 2-pass:

| kbps | x264 sintel | x264 jelly | x265 sintel | x265 jelly |
|---|---|---|---|---|
| 1200 | – | – | 91.85 | 75.37 |
| 1800 | – | – | 93.63 | 84.59 |
| 2000 | 92.55 | 77.10 | – | – |
| 2500 | – | – | 94.74 | 90.06 |
| 3000 | 94.68 | 85.64 | – | – |
| 3500 | – | – | 95.75 | 93.97 |
| 4000 | 95.74 | 90.06 | – | – |
| 5000 | 96.52 | 92.72 | – | – |
| 6500 | 97.07 | 95.17 | – | – |

The same 3000 kbps is VMAF 94.7 on one source and 85.6 on the other. Fixed
bitrate presets are therefore scaled by the source class measured at import
(`config.ABR_COMPLEXITY_FACTOR`, film = 1.7 from the 1.6–1.7x ratio needed at
equal quality) and by delivery size (`ABR_RESOLUTION_EXPONENT`: x264 needed
3.1x the bits for 4x the pixels = 0.80, x265 2.4x = 0.70).

4K x265 reference points: 6000 kbps → 96.97 / 97.50, 9000 → 97.57 / 99.33,
12000 → 97.85, 16000 → 98.04. This is why Web H.265 no longer forces 4K from
a 1080p source, and why its bitrates scale with output pixels instead of being
fixed.

## Encoder parameters

1080p, CRF 21 (x264) / CRF 23 (x265) with preset `slow`:

| x264 variant | sintel | jelly | sintel kbps |
|---|---|---|---|
| default (aq-mode 1) | 95.44 | 95.74 | 3181 |
| **aq-mode 2** | **95.80** | **96.44** | **3140** |
| aq-mode 3 | 95.94 | 96.38 | 3550 |
| aq-mode 3, strength 1.2 | 96.08 | 96.15 | 3878 |
| psy-rd 0.6 | 95.35 | 95.64 | 3072 |
| psy-rd 1.4,0.2 | 95.72 | 96.07 | 3386 |
| deblock −1,−1 | 95.41 | – | 3181 |
| deblock 2,2 | 95.34 | – | 3209 |

`aq-mode 2` is the only strict win: **+0.36 / +0.70 VMAF for 1 % / 6 % fewer
bits** than the x264 default. Every x264 preset now sets it; the tuned
`aq-strength` bumps (1.1–1.3) were removed because they cost 10–20 % more bits
for ≤ 0.14 VMAF, and the deblock/psy tweaks measured inside the noise floor.

| x265 variant | sintel | jelly | sintel kbps |
|---|---|---|---|
| default (aq-mode 2, sao on) | 95.57 | 97.16 | 1993 |
| **sao=0** | **95.72** | **97.38** | **2007** |
| aq-mode 3 | 95.85 | 97.45 | 2376 |
| aq-mode 3 + sao=0 | 95.96 | 97.72 | 2389 |
| psy-rd 1.0 / psy-rdoq 1.0 | 95.43 | 96.98 | 1911 |
| psy-rd 2.0 / psy-rdoq 2.0 | 95.59 | 97.34 | 2089 |

`sao=0` is free (+0.15 / +0.22 for +1 % / 0 % bits) and is now set on both HEVC
presets. `aq-mode 3` is only worth it where the bitrate is fixed (Web H.265,
two-pass ABR); the CRF preset (Express H.265) uses the default mode.

## 8-bit versus 10-bit HEVC

The bundled FFmpeg build's libx265 is **8-bit only**: its encoder option list
reports `yuv420p yuvj420p yuv422p yuvj422p yuv444p yuvj444p gbrp gray`, and
asking for `-pix_fmt yuv420p10le -profile:v main10` makes FFmpeg print
*"Incompatible pixel format ... auto-selecting format yuv420p"* and produce a
Main-profile file. Rather than advertise depth the build cannot deliver,
`utils.supports_ten_bit_hevc()` reads the encoder's pixel formats once and the
planner asks for 10-bit only when it is really available.

Measured on the bundled 8-bit encoder (preset `slow`, 1080p):

| CRF | sintel | jelly | kbps sintel |
|---|---|---|---|
| 17 | 96.96 | 99.46 | 4160 |
| 20 | 96.22 | 98.29 | 2903 |
| 23 | 95.13 | 96.38 | 1938 |
| 27 | 92.96 | 92.35 | 1073 |

Against the 10-bit numbers above, 8-bit costs 0.25–0.8 VMAF at the same CRF.
High, Balanced and Compact still clear their targets, so only Archive carries an
8-bit correction (`QUALITY_INTENTS["archive"]["x265_crf_8bit"] = 16`, measured
97.2 against 96.96 at CRF 17).

## Sampled source characteristics

Every load samples eight evenly spaced points, takes two adjacent frames at
each, and measures:

- **detail** - mean edge energy of a 320x180 grey copy (grey levels, 0-255);
- **motion** - mean difference between the two adjacent frames.

Measured references (6 s each):

| clip | detail | motion | what it is |
|---|---|---|---|
| Sintel excerpt | 4.3 | 3.5 | CG film, soft gradients |
| Jellyfish | 15.2 | 4.7 | dense high-frequency detail |
| Motion graphics | 8.9 | 3.0 | flat colour fields, moving shapes |
| Screen recording | 3.1 | 0.3 | mostly static UI on a flat background |

The two numbers separate static content from moving content and flat content
from detailed content. They do **not** identify genre: the CG film and the
motion-graphics clip differ by 0.5 in detail and 0.5 in motion, which is inside
the variation between shots. That is why the app reports them as measurements
and still derives the *source material* class from the container bitrate.

## Sharpening after downscale

720p delivery, x264 CRF 19, CAS after the Lanczos rescale:

| CAS | sintel | jelly | kbps sintel |
|---|---|---|---|
| off | 95.41 | 97.18 | 2017 |
| 0.15 | 96.57 | 98.97 | 2419 |
| 0.2 | 96.58 | 99.05 | 2425 |
| 0.4 | 96.89 | 99.33 | 2499 |

Sharpening does not cost VMAF here — it *recovers* the high frequencies the
encoder smoothed, so the delivered frame is closer to the downscaled reference.
The guided ladder uses 0.15 for Archive/High, 0.2 for Balanced and 0.25 for
Compact; 0.15 already collects most of the gain for ~20 % more bits.

## Throughput

`planner._THROUGHPUT_MPPS` was replaced with measured megapixels per second at
1080p24 (mean of both references, all cores, single process). The old table was
5–7x pessimistic, which made the first estimate of any job far too long.
`estimate()` still replaces these numbers with measured history once a job
finishes, so the table only matters for the very first encode.

## Reproducing

`scripts/vmaf_tune.py` runs the sweeps against local references and prints the
same tables. It needs an FFmpeg with `libvmaf`, `libx264` and `libx265`; the
bundled build has all three.
