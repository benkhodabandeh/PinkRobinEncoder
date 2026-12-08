# Changelog

## v2.0 Beta (2026-12-08)
- Interface: spacing and density pass across the guided panels, the preview rail,
  the queue and the footer; cards share one vertical rhythm, the preview sits in a
  tighter group with its frame bar and estimates, and an empty queue now hugs its
  content instead of reserving a tall panel
- Fixed: the progress bar stuttered and stepped backwards. FFmpeg's stderr stats
  line (which also contains `key=value` text) was being parsed as progress data;
  stdout and stderr are now read separately, progress is taken from media time, and
  the bar eases toward the newest position and never moves backwards
- Fixed: the estimated time flickered between neighbouring values; it is smoothed
- Guided mode: a fifth answer, **Codec** (Auto / H.264 / H.265), so the delivery
  format is a choice instead of a side effect of the resolution
- Advanced: a **Time budget** slider in Delivery, mirroring the guided mode and
  driving the same measured presets
- Source analysis: eight points across the file are sampled for spatial detail
  and motion; the numbers and their plain-language label appear with the source
  details (`docs/TUNING.md` records the reference values)
- Footer: designer credit, copyright, version chip and a project link; the
  progress rail only appears while something is running
- Fixed: **New frame** now samples a different part of the file, says which
  timestamp it grabbed, and reports failure instead of doing nothing quietly
- Fixed: loading a video with no audio track crashed the UI updater
- Interface: preset buttons are outlined cards with a clear selected state,
  Cancel looks inert while idle, the queue has a proper empty state, and the
  status line breathes while a task prepares
- Release: GitHub Actions publishes an Inno Setup installer; the portable
  archive is retired, the FFmpeg bundle is cached instead of rebuilt on every
  push, and superseded runs are cancelled
- Tuning: every preset, CRF ladder, speed budget and bitrate level was chosen
  from VMAF sweeps over two reference clips (`docs/TUNING.md`)
- Tuning: x264 presets use `aq-mode 2` (+0.36/+0.70 VMAF for 1-6% fewer bits
  than the default); x265 presets use `sao=0`; unproven aq-strength bumps removed
- Tuning: CRF is corrected per delivery size (720p −2 for x264, 4K +2), because
  the same CRF costs ~0.9 VMAF at 720p and gains 1.3-2.2 at 4K
- Tuning: two-pass bitrates scale with output pixels and source complexity;
  the same 3000 kbps measured VMAF 94.7 on one source and 85.6 on another
- Tuning: HEVC "Fast" uses the medium preset plus a 2-CRF compensation, which
  measured within 0.3-0.6 VMAF of slow at 2.6-3x the speed
- Fixed: HEVC presets advertised 10-bit that the bundled 8-bit libx265 cannot
  encode; depth is now probed at startup and the plan states what will happen
- Fixed: HEVC presets forced a 4K upscale of 1080p sources
- Fixed: time estimates assumed throughput 5-7x slower than measured
- Two workspaces: **Simple** (four guided answers, plan built automatically) and
  **Advanced** (preset catalogue, tuning, crop, metadata, mux, audio-only)
- New `planner.py`: one immutable `Plan` object feeds the preview card, the
  estimates and the FFmpeg command, so they can no longer disagree
- Instant encode start: the pre-encode PySceneDetect scan is gone, along with
  the dependency; x264/x265 scene-cut detection drives keyframes instead
- Export resolutions: Source, 720p, 1080p, 4K with aspect-preserving sizing
  for landscape and portrait sources
- Pixel pipeline: crop → denoise → single Lanczos rescale (full chroma
  interpolation) → CAS sharpen → delivery pixel format, plus `setsar=1`
- Audio pipeline: BS.775 `pan` downmix with 3 dB headroom, mono→stereo via
  `aformat`, soxr resampling to 48 kHz, channel-aware bitrate floors
- HEVC in MP4 is tagged `hvc1`; 2-pass x265 passes stats via `-x265-params`
  with a bare filename and a temp working directory (Windows-safe)
- UI latency: per-monitor-v2 DPI awareness via `bootstrap.py`, time-budgeted
  UI queue, coalesced plan/estimate refreshes, cached preview scaling
- Fixed: the estimate bar (size/time/bitrate) never updated because its label
  references were never registered
- Fixed: cancelling an encode could not work, because the child process was
  not created in its own process group; stop now escalates after 1 s
- Metadata keys are validated before they reach the muxer
- Estimates now use the same byte maths as the size-target bitrate solver

## v2026.7.7 (2026-07-07)
- Cross-platform: builds and runs on Windows, Linux, macOS
- Cross-platform: auto-detects FFmpeg audio codec (falls back from libfdk_aac → aac)
- CI: automated builds for all three platforms via GitHub Actions
- CI: release archives (7z) per platform, attached to tagged releases
- Licensing: GPLv3 with full third-party acknowledgments
- Build: cross-platform build.py, single source of truth
- Polish: Linux/macOS font fallback, cleaner build scripts
- Version bump to 2026.7.7

## v2025.8.14 (2025-08-14)
- Initial public release
- Preset-based encoding (The Capo, The Soldier, The Ghost, The Hitman, The Rocket, The Heist, The Job)
- VMAF quality control tool
- Preview still generation with color palette analysis
- Scene detection via PySceneDetect or FFmpeg
- UPX-compressed standalone .exe
