# Pink Robin Encoder 2.0 Beta

This is the first release of the 2.0 interface. Download the setup file, run it, and
start the app from the Start menu. No administrator rights are needed and nothing
else has to be installed.

## What is new

- **Simple and Advanced workspaces.** Simple asks five questions and builds the
  settings for you. Advanced exposes the presets and every manual control.
- **Choose the codec directly.** Auto, H.264 or H.265, instead of it being decided
  only by the delivery size.
- **Time budget in Advanced.** The same speed choice that Simple mode offers is now
  available next to quality.
- **Source analysis.** The app samples the video and reports how detailed and how
  busy it is, in plain language.
- **Better estimates.** Size, time and bitrate come from the same planner that builds
  the encode, so they no longer disagree with the result.
- **Steady progress.** The progress bar now moves continuously and never steps
  backwards, and the estimated time counts down instead of flickering.
- **Clearer interface.** Consistent spacing in the setup panels, a preview with the
  frame navigation right under it, a compact queue, balanced action buttons, and a
  footer with the version and a project link.
- **Installer releases.** The portable archive is retired; every release is a normal
  Windows setup package with shortcuts and an uninstaller.

## Fixes

- **New frame** now takes a frame from a different part of the file and reports which
  timestamp it used.
- Loading a video without an audio track no longer crashes the interface.
- Progress no longer jumps backwards while encoding.
- HEVC presets no longer claim 10-bit output when the bundled encoder cannot produce it.
- HEVC presets no longer upscale 1080p sources to 4K.

Full details are in [CHANGELOG.md](https://github.com/benkhodabandeh/PinkRobinEncoder/blob/main/CHANGELOG.md).

## Requirements

Windows 10 or 11, 64-bit. If Windows shows "Windows protected your PC", choose
**More info** and then **Run anyway**.
