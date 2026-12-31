# User Guide

Welcome to HF Model Manager. This desktop application lets you browse, download and manage Hugging Face models, and run local GGUF models through llama.cpp. This guide covers the main screens and workflows.

## Getting Started

### Requirements and Launch

Python 3.12+ and uv are required. On first run, the application creates `settings.json`, `locale/`, `downloads.json` and `logs/` next to the executable (or in the project root during development).

```powershell
uv sync
uv run hf-model-manager
```

### First-time Setup

Open Settings to configure the Hugging Face mirror, model download directory, proxy, HF token and inference engine executable paths, then click Save.

## Navigation

The left sidebar contains:

- **Browse Models**: search and filter models on Hugging Face.
- **Downloads**: manage download tasks and progress.
- **Local Models**: scan, inspect, delete and run downloaded models.
- **Settings**: configure downloads, network, theme, language, close behavior and engines.
- **Documentation**: read this guide and the llama.cpp serve API reference.

`Ctrl+1` through `Ctrl+4` switch between Browse, Downloads, Local Models and Settings; `Ctrl+5` opens Documentation. Data is synchronized across pages in real time.

## Browsing Models

### Search and Filters

The browse page supports keyword, author, task, library, language, tag, parameter count, training dataset, app, gated and inference filters, plus sorting. Quick filters at the top cover All, GGUF, transformers and safetensors.

### Model Cards and Details

Cards show the author, likes, downloads, updated time and tags. Click a card to view a model-card summary, repository file list and file sizes. GGUF files also show quantization and parameter metadata. Models already downloaded or currently downloading are marked accordingly.

## Downloads

The Downloads page lists every task with live progress, speed, ETA, current file and file count. You can pause, resume, cancel, retry or delete tasks, or clear completed ones.

- Downloads support resume after pause or restart.
- Concurrent download count and global speed limit can be changed in Settings and take effect immediately.
- Failed tasks display the reason; temporary network or server errors are retried automatically.

## Local Models

The Local Models page scans the configured download directory and shows model size, completion time, file integrity, GGUF quantization and parameter count. Missing files or size mismatches are flagged.

Each local model card keeps Details and Run Model / Stop Running visible. Open folder, copy path and delete are grouped under More actions. Hovering the action icon for about 140ms opens the menu, which stays open while the pointer is over it.

## Running Models

### Preparation

First configure the engine executable paths in Settings (for example `llama` and `llama-tts`). The application does not bundle these executables.

### Run Dialog

Click Run Model on a local model card and choose:

- **Engine and mode**: `llama.cpp` offers `llama serve` (OpenAI-compatible HTTP server) and `llama-tts` (text-to-speech WAV).
- **Model file**: choose the main GGUF file. Multimodal models automatically match an mmproj file in the same directory, or you can pick another one or choose none.
- **Run parameters**: GPU layers `-ngl`, context length, thread count, device, host and port (serve mode), or prompt, output file and speaker file (tts mode), plus extra arguments.

The Run Parameters card is capped at 400px and scrolls internally when content is taller.

### Device and CPU Mode

The Device (`--device`) list contains detected devices and always offers CPU (no GPU). Selecting CPU hides the GPU layers control and passes `--device none` with `-ngl 0`. Switching back to another device restores the previous GPU layers setting.

### TTS Multiline Splitting

The `llama-tts` mode has a Multiline splitting switch, off by default. When enabled, leading/trailing whitespace is trimmed and consecutive blank lines are merged, then the text is split into one synthesis task per line. Each task runs independently with its own log, and output files get a 1-based index before the extension (for example `voice_1.wav`, `voice_2.wav`).

### Run Status and Logs

After launch, the Model Run Status panel in the sidebar shows state, model, engine/mode, port or output file, and log path, with a button to stop the run. Local model cards show a running badge; multi-task batches aggregate progress (for example Running 2/5).

Stopping a run also stops the llama background service if it was started by this session. A pre-existing shared service is left running, and a shared service is cleaned up only after the last associated run exits. Logs are written to `logs/` next to the application.

## Close Behavior and System Tray

Settings offers Close Button Action:

- **Minimize to system tray** (default): closing the main window hides it to the tray while model tasks keep running.
- **Exit program**: closing the main window exits the application.

Before exiting, the application checks for running or queued inference tasks. If any exist, a confirmation dialog appears. Confirming stops all tasks and background services and exits; cancelling keeps the window open and leaves tasks running.

If no system tray is available, closing falls back to the exit flow. Double-clicking the tray icon restores the main window; its context menu offers Show Main Window and Exit Program, and tray exit uses the same confirmation flow.

## Settings

Settings includes:

- **Hugging Face mirror URL**: uses the mirror by default; leave empty for the official host.
- **Model download directory**: defaults to the Hugging Face cache directory.
- **Concurrent downloads and speed limit**.
- **Proxy**: HTTP/HTTPS and SOCKS are supported; the IP field accepts `user:pass@host`.
- **HF token**: used for Hub API and download authentication; falls back to the environment variable or HF CLI login.
- **Default inference engine and executable paths**.
- **Appearance**: theme (dark/light) and language (Simplified Chinese/English).
- **Close button action**.

Click Save to apply changes immediately. Language files live in `locale/` next to the application and can be edited and reloaded from Settings.

## Documentation

The Documentation entry in the left sidebar organizes built-in documents as a table of contents, including this user guide and the `llama.cpp` serve API reference. The left TOC groups documents, chapters and subsections; clicking an entry jumps to it. Links in documents open in the browser. Everything is available offline.

## Data Files and Logs

These files live next to the application:

- `settings.json`: application settings.
- `locale/zh_CN.json`, `locale/en_US.json`: language files.
- `downloads.json`: download task state; unfinished tasks are kept as paused after restart.
- `logs/`: model run logs.
- `.hf-model-manager.json` in each downloaded model directory: local model manifest and completion info.

## Troubleshooting

### Inference engine not found

Check executable paths in Settings. `llama` may point to the executable or its directory; when empty, the application searches next to itself and on `PATH`.

### Empty search results on a mirror

Some mirrors do not fully support every `/api/models` parameter. Try another mirror or fewer filters.

### Model deletion or run errors

Deleting a running model may make the engine fail to read it. Stop the run in the sidebar first, then delete the model or inspect logs under `logs/`.

### Exit confirmation appears

This means running or queued inference tasks still exist. Confirming stops them and cleans up background services; choose Cancel if you still need the models.
