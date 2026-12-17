# Voicebook Tools

Current app version: `1.0.0`

Native macOS audio utility for:

- drag-and-drop batch import of audio files
- renaming exported files
- editing each exported file's title tag independently of its name
- creating an editable Studio One project with Auto Cut in the offline build
- loudness matching with Adobe Audition-like defaults
- MP3 export with configurable bitrate, including `64 kbps`
- mono or stereo export
- built-in file analyzer for codec, duration, sample rate, channels, bitrate, integrated LUFS and true peak
- saving and reusing loudness presets
- saving and reopening the current project

## File names and titles

Use the index and name fields to set the exported file name. The **Title** field below
them accepts spaces, punctuation and accents. For example, index `00`, name
`egy_erkezes` and title `1. fejezet: Érkezés` produce `00_egy_erkezes.mp3` with that
title in the player. A matching index already present in the name is used only once.
Clearing the override restores the source tag if present, or a readable version of the
name without the added index. Saving the project preserves custom titles.

## Offline Auto Cut build

On an Apple Silicon Mac with Swift and uv available, build from a clean checkout
with the tracked base bundle, FFmpeg tools, locked Python dependencies and trained models.

```bash
./scripts/offline-installer.sh
# To evaluate the alternative model trained with nine Önharckép recordings
./scripts/offline-installer.sh models/Model-4/model.json
```

The first build needs internet access unless uv and Whisper are cached.
The [model inventory](models/README.md) explains how to supply an offline snapshot.
The finished app does not need Python, uv, Git LFS or a network connection.

Open `dist/AutoCut/Voicebook-Tools-Offline.dmg` and drag Voicebook Tools to Applications.
This local build is ad hoc signed. The base app's notarization does not extend to it.
Choose files or a folder, open **Auto Cut**, review the order and select a searchable
PDF. The list remains scrollable while editing is locked during processing.
Choose **Book folder** and review the suggested book title and destination before
clicking **Create .song**. Importing files from `RX` defaults to its parent folder.
An existing project is preserved. Choose a different title for an intentional second export.

```text
Woman Down - Bukott nő/
  RX/
  Serpent Tongue/
  Woman Down - Bukott nő/
    Woman Down - Bukott nő.song
    Voicebook/
      Woman Down - Bukott nő.edl.json
      Hangoskonyv.macropage
      Woman Down - Bukott nő.work/
      Fajlnevek.csv
```

Auto Cut keeps the original audio, manuscript and existing Serpent Tongue projects
in place. Keep the originals available. Voicebook contains the original edit
decisions, file mapping, macro page and any Whisper transcripts needed for later
comparison with the corrected song. Successful jobs discard the progress file.
Studio One may create its own Cache and History folders. Files with standard names are referenced directly. Files
requiring conversion or a new name are stored in Media. For example,
`01_els%C5%91_fejezet.wav` becomes `01_elso_fejezet.wav`. Voicebook/Fajlnevek.csv
maps each input to its Studio One source. A conflicting media name gets a suffix.
The desktop launch option `--auto-cut-folder INPUT BOOK_FOLDER` uses this layout.
An explicit output ending in `.song` preserves the old exact-path behavior.

### Checking the edited narration against a PDF

When a searchable PDF is supplied, desktop Auto Cut and the auto-cut command
transcribe the planned Studio One events again before publishing the project.
The local Whisper model reads overlapping audio windows with the planned
timing, silence and crossfades. The check runs across file boundaries and can
substantially increase runtime. It does not need a full-length audio copy.

For a suspected omission, Auto Cut checks the corresponding original audio.
It can undo a cut when a single source passage matches the missing text between
the same two surrounding words and the cut removed just that passage.
A second check must confirm the restored words. If the batch fails validation,
the previous plan is retained. Review **Hiány?** markers by page and opening
words in Studio One. Printed matter outside the narration, different editions
and recognition errors can also trigger a marker. A clean check cannot certify
word-for-word completeness. Short substitutions still use the pickup checks.

The project EDL records the postcheck counts, restored cuts and source windows
for review. Token counts are alignment diagnostics and do not measure the
percentage of the book that is audible.

### Tempo and faster review in Studio One 7

Exports set the project and every pool clip to 120 BPM. Audio tracks use
Timestretch. Events, crossfades and markers use musical time. The WAVs and
the edit decision list retain their original samples and seconds.

For 120% review set the transport to 144 BPM. Restore **120 BPM** before
mixdown, timing checks or training. Changing the tempo changes project timing.

The offline disk image includes an optional **Studio One Tempo** folder.
Copy both .studioonemacro files to the Studio One user Macros folder and
restart Studio One. Import Hangoskonyv-Tempo.macropage from the Arrangement
macro toolbar gear. Select **Hangoskönyv tempó**. The two buttons send 24
increment or decrement commands. These are relative changes for a single
constant tempo. Check the transport display after each click. Avoid repeated
clicks, tempo automation and older songs with tracks that lack tempo follow.

### Studio One 7 macro toolbar

Auto Cut opens the Arrangement macro toolbar in exported songs. Studio One
remembers the selected page in the user profile. In any song, click
**Macros (Arrangement)** next to **Q**, then choose **Hangoskönyv** on the
left. If missing, open the gear menu → **Import…** and choose
`Voicebook/Hangoskonyv.macropage` in the project folder. Import once per Studio One profile.

Drag a loop on the timeline ruler. **− Rövidítés** deletes the loop interval
across tracks, including any audio inside it. Select only silence. **+ Hosszabbítás**
inserts the same duration at the loop start. Later events and markers move
together. **Vissza** and **Újra** undo and redo the last action.

## Requirements

- macOS 14+
- Xcode 26.1+ or Swift 6.3+

`./scripts/build-app.sh` downloads its own static `ffmpeg`/`ffprobe` binaries and embeds them in the `.app`, so nothing extra needs to be installed on the build machine or the target Mac to use the packaged app.

`ffmpeg`/`ffprobe` from Homebrew are only needed if running via `swift run` in dev mode (no `.app` bundle to embed tools in, so [ToolLocator](Sources/voicebook-tools/ToolLocator.swift) falls back to `/opt/homebrew/bin`):

```bash
brew install ffmpeg
```

## Run

Open the package in Xcode and run the `voicebook-tools` target, or use:

```bash
swift run
```

## Build `.app`

To build a standalone macOS app bundle:

```bash
chmod +x scripts/build-app.sh
./scripts/build-app.sh
```

To build with a custom bundle build number:

```bash
APP_BUILD_VERSION=2 ./scripts/build-app.sh
```

The generated app will be placed at:

```bash
dist/Voicebook Tools.app
```

The generated `.app` already contains `ffmpeg`, `ffprobe`, and the required Homebrew dynamic libraries, so the target Mac does not need a separate install.

### Code signing and notarization

`build-app.sh` signs the app with a Developer ID Application certificate (hardened runtime + secure timestamp) and notarizes it with Apple, so it launches on other Macs without a Gatekeeper "unidentified developer" warning.

Defaults (override via env vars if needed):

- `DEVELOPER_ID_IDENTITY` — defaults to `Developer ID Application: Márton Ferenczi (Y8272MS92K)`
- `TEAM_ID` — defaults to `Y8272MS92K`
- `NOTARY_PROFILE` — defaults to `voicebook-notary`
- `SKIP_NOTARIZE=1` — skip notarization (signs only; useful for local test builds)

One-time setup for notarization, if the `voicebook-notary` keychain profile does not exist yet on the build machine:

1. Generate an app-specific password at [appleid.apple.com](https://appleid.apple.com) (Sign-In and Security → App-Specific Passwords).
2. Store it as a keychain profile:

   ```bash
   xcrun notarytool store-credentials "voicebook-notary" \
     --apple-id "your-apple-id@example.com" \
     --team-id "Y8272MS92K" \
     --password "xxxx-xxxx-xxxx-xxxx"
   ```

Notarization submission can take a few minutes; the script waits for the result and staples the ticket to the app automatically.

## Loudness Defaults

The default preset matches the values from the Adobe Audition screenshot:

- Match to: `ITU-R BS.1770-3 Loudness`
- Target Loudness: `-21 LUFS`
- Tolerance: `0.5 LU`
- Max True Peak: `-3 dBTP`
- Use True Peak Limiting: enabled
- Look-Ahead Time: `12 ms`
- Release Time: `200 ms`

## Loudness Processing

- Export uses a two-pass loudness workflow to get closer to Adobe Audition Match Loudness behavior.
- `Tolerance` is treated as a loudness acceptance window around the target LUFS, not as an LRA target.
- If a file is already within tolerance, the app skips extra loudness correction and only applies true-peak limiting when enabled.
- True-peak limiting uses `ffmpeg`'s `alimiter`, driven by the configured `Look-Ahead Time` and `Release Time`. When the limiter is enabled, `loudnorm`'s own true-peak ceiling is relaxed so peaks are limited once (by the limiter) instead of twice.
- The export restores the source sample rate after `loudnorm` (which internally works at 192 kHz); MP3 output clamps to the nearest encoder-supported rate.

## Export Behavior

- Files are exported several at a time in parallel (up to 4, based on CPU core count).
- A failing file does not stop the batch; failures are collected and shown together at the end.
- A running export can be cancelled from the progress banner; partial output files are removed.
- Output name collisions get a numeric suffix (`name-2.mp3`) instead of silently overwriting.
- Cached loudness measurements are reused only if the source file has not changed since analysis (tracked via modification date).
- The progress bar tracks within-file progress from ffmpeg, not just the file count.

## Notes

- Export keeps the original file extension and chooses a reasonable codec for that format.
- You can also force export to `MP3` or `WAV`; MP3 uses `libmp3lame` and supports low bitrates.
- Default export is `MP3`, `64 kbps`, `Mono`.
- Loudness presets now store both loudness settings and export settings.
- The analyzer reads technical properties with bundled `ffprobe` and measures whole-file loudness with bundled `ffmpeg loudnorm`. If a bundled tool is missing or unresponsive, the app falls back to a Homebrew/system install.
- Presets are stored in `~/Library/Application Support/VoicebookTools/loudness-presets.json`.
- Project save uses JSON content with a `.voicebookproject` filename convention.
