# Architecture — Pink Robin Encoder

Windows desktop GUI (customtkinter) fronting a tailored FFmpeg build.

## Component map

```
src/bootstrap.py      Per-monitor-v2 DPI awareness (import before any GUI module)
src/app.py            App (CTk root): state, workspace mode, UI pump, orchestration
src/planner.py        Plan: guided answers/presets -> codec, filters, bitrates, estimates
src/gui_panels.py     View: top bar, Simple workspace, Advanced workspace, rail, queue
src/gui_callbacks.py  Controller: user events -> tasks / state changes
src/gui_tasks.py      Background work (threads): load, develop batch, mux, audio, stills
src/gui_updaters.py   Main-thread UI updates (queued), preview compositing, estimates
src/encoding.py       Plan -> filter graphs -> FFmpeg argv -> multi-pass execution
src/analysis.py       ffprobe info, cropdetect, stills, color palettes
src/utils.py          Paths, settings, subprocess runner with progress parsing
src/config.py         Identity, quality/speed/resolution tables, presets, theme
src/validators.py     Input validation / security boundary for all user input
src/a11y.py           Focus rings + status announcements (WCAG effort)
src/ui_runtime.py     Time-budgeted UI queue, coalescer, toasts, window polish
src/ui_components.py  Dialogs (input, completion, update)
src/qc_tool.py        VMAF comparison window (libvmaf, required)
src/logger_setup.py   File+console logging, PRE_JSON_LOGS=1 for JSON lines
```

## Two workspaces

`App.mode` is `"simple"` or `"advanced"`. Both are created once and packed into
the same left rail; `set_mode` only swaps which one is packed, so state, preview
and queue survive a switch.

- **Simple** collects five answers (quality intent, speed budget, delivery size,
  constant quality or target size, and codec) and calls
  `planner.build_guided_plan(facts, ...)`. The plan chooses the codec
  (HEVC at 10-bit/≥1440p, H.264 otherwise), CRF, encoder preset, denoise and
  sharpening, audio bitrate and channel handling.
- **Advanced** selects presets from `config.STANDARD_PRESETS` and passes them
  through `planner.plan_from_preset(...)`, which merges the preset's tuning
  block with the source material's.

Both paths return the same immutable `planner.Plan`. Nothing downstream ever
parses a preset id.

Every constant the planner uses for quality was measured with VMAF rather than
guessed: `config.CRF_HEIGHT_OFFSETS`, `config.ABR_RESOLUTION_EXPONENT`,
`config.ABR_COMPLEXITY_FACTOR`, the intent ladders and the per-preset encoder
parameters. `docs/TUNING.md` records the tables and the method, and
`scripts/vmaf_tune.py` re-runs them. Encoder depth is probed once at startup
(`utils.supports_ten_bit_hevc()`), so a plan never asks for 10-bit HEVC that the
bundled libx265 cannot produce.

## Threading model

- Tk main thread owns ALL widgets. Background threads NEVER touch widgets;
  they `app.ui_update_queue.put(callable)` and `ui_runtime._process_ui_queue`
  drains a time budget (~8 ms) per frame, so input stays responsive no matter
  how much a worker emits.
- Slider and selector changes call `app.request_*_refresh()`, which coalesces
  into a single recomputation on the next frame. Estimates are computed
  synchronously by `planner.estimate` (pure arithmetic); no thread pool, no
  futures, no `as_completed` on the main thread.
- FFmpeg runs via `utils.run_process` (Popen + reader threads + progress
  callback). The child gets `CREATE_NEW_PROCESS_GROUP`; cancellation sends
  `CTRL_BREAK_EVENT`, waits 1 s, then `kill()`s.

## Data flow (develop)

1. `develop_callback` snapshots the workspace into job dicts
   (`gui_tasks.create_job_from_current_state`) — guided jobs carry a serialized
   `plan`, advanced jobs carry preset ids that `_expand_jobs` turns into one
   encode each.
2. `_pre_flight_checks` validates metadata via `validators.py`.
3. `run_development_batch_task` runs `encoding.run_job` per encode; progress
   callbacks carry batch-level ETA.
4. Preview stills are generated after the batch, so nothing competes with the
   encoder for CPU while it starts.
5. Completion shows `CompletionDialog`.

## Encode start latency

There is no pre-encode analysis pass. `run_job` probes nothing it does not
already have (`input_file_info` came from import), builds the argv and starts
FFmpeg immediately; measured time to first encoded frame on a 30 s 1080p source
is under a second on the development machine. Keyframes come from x264/x265's
`scenecut` plus an explicit `keyint`, which is faster and more accurate than a
detector pass.

## FFmpeg contract

`tests/test_ffmpeg_usage_contract.py` scans `src/` and enforces the minimal
build defined in `scripts/build_ffmpeg_windows.sh`:
bundled = {libx264, libx265, libfdk-aac, soxr, vmaf, png, mjpeg, prores_ks,
crop/cropdetect/scale/setsar/format/setpts/hqdn3d/cas/aformat/pan/aresample/
libvmaf};
banned = {vpx, mp3lame, opus, vorbis, theora, zimg, openjpeg, ass, ...}.
Add a filter/codec ⇒ update the test AND the build script together.

Filter order is crop → denoise → scale → sharpen → format, so denoising sees
full-resolution detail and sharpening repairs the rescale, not the source.

## Build & release

- FFmpeg: `scripts/build_ffmpeg_windows.sh` (MSYS2 MinGW64, also in CI:
  `.github/workflows/build-app.yml` → `ffmpeg-windows` artifact).
- App: `python build.py` (Nuitka onefile → `dist/PinkRobinEncoder.exe`, then
  Inno Setup 6 wraps it as `dist/PinkRobinEncoder-<version>-setup.exe`). The
  portable `.7z` archive is no longer published. Entry:
  `.github/workflows/build-app.yml`, which caches the FFmpeg bundle and builds
  only on tags or manual dispatch.
- Checks: `python scripts/dev_check.py` (compile + ruff/mypy/bandit/pytest);
  `tests/test_pipeline_e2e.py` encodes a generated clip end to end when
  `ffmpeg` is on `PATH`.

## Key decisions (ADRs)

- `docs/adr/0001-no-fallbacks.md` — required deps, fail fast.
- `docs/adr/0002-custom-ffmpeg.md` — minimal tailored build.
- `docs/adr/0003-nuitka-github-builds.md` — Nuitka + GitHub-built artifacts.
