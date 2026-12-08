<p align="center">
  <img src="https://raw.githubusercontent.com/benkhodabandeh/PinkRobinEncoder/main/.github/pinkrobinencoder.banner.png" alt="Pink Robin Encoder" width="760">
</p>

<p align="center">
  <strong>A Windows video encoder that is simple to use and produces reliable results.</strong><br>
  Pick a few options, press Start, and get a smaller MP4 that still looks good.
</p>

<p align="center">
  <a href="https://github.com/benkhodabandeh/PinkRobinEncoder/releases"><img alt="Releases" src="https://img.shields.io/github/v/release/benkhodabandeh/PinkRobinEncoder?style=for-the-badge"></a>
  <img alt="Version" src="https://img.shields.io/badge/version-v2.0%20Beta-FF4B91?style=for-the-badge">
  <img alt="Windows 11" src="https://img.shields.io/badge/Windows-0078D4?style=for-the-badge&logo=windows11&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-GPL--3.0-2F7D32?style=for-the-badge">
</p>

---

<p align="center">
  <img src="https://raw.githubusercontent.com/benkhodabandeh/PinkRobinEncoder/main/.github/pinkrobinencodergui.jpg" alt="The main window in Simple mode" width="760">
</p>

---

## What it does

Pink Robin Encoder takes a video you already have and writes a smaller MP4 from it.
It handles the technical choices for you: which codec to use, what quality setting,
what resolution, and how the audio should be prepared.

You do not need to install FFmpeg or install anything else. Everything the app needs
ships inside it.

- **Simple mode** asks five questions and builds the settings from your answers.
- **Advanced mode** gives you presets and full control when you want it.
- **Every encode is estimated first** - expected size, time and bitrate are shown
  before you start.
- **Jobs can be queued** and run one after another while you do something else.

## Install

1. Open the [Releases](https://github.com/benkhodabandeh/PinkRobinEncoder/releases) page.
2. Download `PinkRobinEncoder-<version>-setup.exe`.
3. Run the file and follow the wizard.

The installer is per user, so Windows does not ask for an administrator password.
It adds a Start menu shortcut, an optional desktop shortcut, and an uninstaller
that removes everything again.

> **Windows SmartScreen:** the installer is not code-signed, so the first run may
> show "Windows protected your PC". Choose **More info** then **Run anyway**.

## Using the app

### Simple mode

Five questions, then Start:

| Question | Options |
|---|---|
| Quality | Archive, High, Balanced, Compact |
| Time available | No limit, Balanced, Fast |
| Delivery | Source size, 720p, 1080p, 4K |
| File size | Constant quality, or an exact size in MB |
| Codec | Auto, H.264, H.265 |

The plan card shows exactly what will be encoded - codec, quality setting,
resolution, audio and the estimated result - so there are no surprises.

### Advanced mode

Choose one or more presets, then adjust quality, delivery size, time budget, crop,
metadata and audio. The same preview, queue and progress bar are used in both modes,
so switching never loses your work.

### Preview and queue

- The preview shows sample frames taken across the file, with the frame time.
  **New frame** takes another one from a different point.
- **Add to Queue** lines jobs up; **Start Encode** runs everything in the queue.
- When an encode finishes, the app opens a summary with the output folder.

### Quality check (QC)

The QC tool compares a source and an encoded file and reports a VMAF score, so you
can confirm the result yourself instead of trusting a label.

## Presets (Advanced)

| Preset | Codec | Best for |
|---|---|---|
| Studio H.264 | H.264 | A high-quality master file that plays anywhere |
| Web H.264 | H.264 | Online delivery with a predictable size |
| Web H.265 | H.265 | Smaller files for devices that support HEVC |
| Express H.264 | H.264 | A quick H.264 export |
| Express H.265 | H.265 | A quick HEVC export |
| Social Vertical | H.264 | Vertical video for social platforms |
| Target Size | H.264 | An exact file size, for example for an upload limit |

## What is new in 2.0

- **Two workspaces** - Simple for everyday use, Advanced for full control.
- **Faster start** - encoding begins immediately, without a separate analysis pass.
- **Clearer results** - 720p, 1080p and 4K deliveries that keep the source aspect
  ratio, in landscape and portrait.
- **Better picture and sound** - careful scaling, noise reduction and sharpening
  order, plus proper surround-to-stereo mixing.
- **Tuned settings** - every preset and quality level was measured on real footage
  instead of copied from guesswork.
- **Source analysis** - the app samples the video and describes how detailed and how
  busy it is.
- **Improved interface** - consistent spacing, a compact queue, steady progress, and
  a footer with the version and a project link.
- **Installer only** - releases are now a normal Windows setup package.

The full list is in [CHANGELOG.md](CHANGELOG.md).

## System requirements

- Windows 10 or Windows 11, 64-bit
- A reasonably modern processor. Encoding time depends on the preset and the source.
- About 300 MB of disk space for the application
- No separate FFmpeg, Python or codec installation

## Troubleshooting

**Where are my files saved?**
Encodes and still frames go to the destination folder shown in the top bar. By
default that is the folder of the source video. Use **Destination** to change it.

**Something went wrong.**
The log is in `Documents\PinkRobinEncoder_Logs`. It records the exact FFmpeg command
and its messages, which is what a bug report needs.

**Temporary files.**
Working files live in `%LOCALAPPDATA%\Pink_Robin_Encoder_Temp` and are cleaned up when
the app closes normally.

**How do I remove it?**
Settings > Apps > Pink Robin Encoder > Uninstall, or the shortcut in the Start menu
folder.

## Build from source

For developers who want to run or modify the code. Regular users should use the
installer above.

```powershell
git clone https://github.com/benkhodabandeh/PinkRobinEncoder.git
cd PinkRobinEncoder
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt -r requirements-dev.txt
python scripts\fetch_ffmpeg_bundle.py
python build.py
```

The build is Nuitka-compiled and Windows-only. It produces
`dist/PinkRobinEncoder.exe` and, when Inno Setup 6 is installed,
`dist/PinkRobinEncoder-2.0-beta-setup.exe`.

The app uses a tailored FFmpeg build in `bin/`. Those binaries are not stored in the
repository; `scripts/build_ffmpeg_windows.sh` rebuilds them and the release workflow
caches them.

Quality checks:

```powershell
python scripts/dev_check.py
```

Architecture and design notes live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
The measured tuning tables are in [docs/TUNING.md](docs/TUNING.md).

## License and third-party components

The Pink Robin Encoder source code is licensed under the GNU GPL v3. The bundled
FFmpeg build and codec libraries keep their own licenses; see
[licenses/ACKNOWLEDGMENTS.md](licenses/ACKNOWLEDGMENTS.md) and `LICENSE`.

## Author

Benyamin Khodabandeh - [github.com/benkhodabandeh](https://github.com/benkhodabandeh)
