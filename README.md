# ![Type Assist — Local voice dictation](docs/type-assist-banner.png)

Type Assist types English speech into the focused text field on KDE Plasma Wayland. Speech recognition runs locally on your GPU.

## Install on Arch Linux

[Download the graphical installer for Arch Linux (x86_64)](https://github.com/hirusha-adi/type-assist/releases/latest/download/type-assist-installer-linux-x86_64.tar.gz)

1. In Dolphin, right-click the downloaded archive and choose **Extract → Extract Here**.
2. Open the **Type Assist Setup** folder, double-click **Install Type Assist**, and choose **Install**. If it lists missing Arch packages, Plasma will ask for administrator approval to install them.
3. Click **Launch Type Assist**. On a new installation, go to **Installation → Download model**. When the model is ready, focus a text field and press **Windows+Ctrl+Shift+Pause** to dictate.

This release targets x86_64 Arch with KDE Plasma Wayland, KWin 6.8 or later, Qt 6.12 or later, and a working Vulkan driver for your GPU. Setup uses the internet to download the speech runtime and model. The installer adds the launcher, tray, and shortcut to your account. The tray starts automatically when you sign in. You can delete the extracted folder afterward. Run the installer again to update the app and keep your model and settings.

## Dictation

Focus a text field, press **Windows+Ctrl+Shift+Pause**, and speak. KDE calls the Windows key **Meta**. Words appear at the cursor as you speak. A short pause finishes the phrase, and pressing the shortcut again stops dictation and types any remaining words. Keep the intended field focused until the final words appear.

Open **Type Assist** from the KDE application launcher, KRunner, or a terminal with `type-assist`. Opening it again brings back the same window. The sidebar keeps **Start** and **Stop** within reach on every page. Click **Start**, focus the field you want to dictate into, and speak. The window stays open while you dictate. Click **Stop** to finish. When you return from your editor to press it, Type Assist asks KWin to send the final words to that editor. You can also stop with the shortcut in your editor or from the tray menu.

Choose **Test dictation** above the Start and Stop buttons to try the selected microphone. The same Parakeet model streams your words into a private preview, even if you switch to another app. **Stop test** finishes the phrase. Closing the preview releases the microphone. Test phrases are excluded from the session and word counts.

Minimizing or closing the window sends it to the system tray and keeps dictation available. Click the icon to bring the window back. To quit the whole app, right-click the icon and choose **Exit**. This stops listening, lets the last words finish typing and releases the GPU worker. Reopen Type Assist from the launcher when you want it again.

The tray uses the same speech bubble as the launcher. A violet bubble with a **T** and cursor means dictation is ready. The bubble turns mint and shows three sound bars while listening. An ellipsis means the last words are being typed, a dash means the service is offline or connecting, and an exclamation mark indicates a problem. Hover over the icon for the current state.

The sidebar shows the dictation worker’s VRAM usage above **Test dictation**. The meter shows the share of GPU memory used by Type Assist when the driver reports both numbers. **Dictation** shows words typed, sessions and service uptime. The counts reset when the service restarts. On NVIDIA GPUs, VRAM is measured for the dictation worker once a second while the window is open. The reading drops to zero when the model unloads. If the driver cannot report usage, the window shows **Unavailable**.

## Model and settings

**Speech Model** shows the recognition engine, language and weight format. On first launch, **Installation** shows the model download, size and destination. Click **Download model** to fetch NVIDIA Parakeet Unified 0.6B (GGUF Q8_0, about 698 MiB). You can close the window to the tray during the download. The app verifies the SHA-256 checksum before enabling dictation. An existing copy is checked locally and reused. **Verify and repair** checks it again and replaces a damaged file.

Under **Audio**, choose the microphone and how long a pause ends a phrase (300–2000 ms). Under **Performance**, choose how long the idle model stays in VRAM (0–600 seconds). Click **Save settings** on the page you changed. Press **Ctrl+F** to search the settings pages. Audio input and pause changes apply to your next dictation session. Setting the VRAM delay to zero releases the model as soon as dictation finishes. Preferences are saved in `$XDG_CONFIG_HOME/type-assist/settings.json` (normally `~/.config/type-assist/settings.json`).

If another action owns **Windows+Ctrl+Shift+Pause**, choose a binding for **Type Assist** in **System Settings → Keyboard → Shortcuts**. You can use the same settings to change the shortcut later.

On the standard PC layout, holding Ctrl turns Pause into Break. The installer uses `xkbcli` to detect this and adds a per-user keyboard mapping for the dictation shortcut. If the installer asks you to sign out of Plasma, sign back in once to load the mapping. In the meantime, `type-assist toggle` starts and stops dictation.

## How it works

- The shortcut opens the default microphone through PipeWire's PulseAudio interface. WebRTC voice activity detection keeps 200 ms of audio from before speech starts, so a quiet onset can still be recognized. Once speech starts, the app feeds new audio to the GPU in 160 ms chunks.
- NVIDIA's **Parakeet Unified English 0.6B** runs locally with Q8 weights. Its streaming decoder carries context across chunks and uses 320 ms of upcoming audio to help recognize words and punctuation. The model stays warm between phrases and unloads after 90 seconds of idle time by default. [Model card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) · [Native streaming implementation](https://github.com/handy-computer/transcribe.cpp/blob/v0.6.0/docs/models/parakeet-unified-en-0.6b.md#streaming)
- KWin types newly committed words as they become available. The latest word stays buffered until the next word begins, leaving room for punctuation. After the configured pause (700 ms by default), or when you stop, the decoder finishes the tail and the app adds a space. Continuous speech starts a fresh decoding window at 20 seconds. The model chooses punctuation from the speech, so a pause can leave a phrase open.
- Native Wayland text fields support Unicode. For apps using KWin's keyboard-event fallback, including XWayland apps, the active keyboard layout can limit which characters appear. The clipboard stays available for normal use. [kwin-type](https://git.zx2c4.com/kwin-type/about/)
- Audio and transcripts stay in memory. Dictation works offline after installation. Stopping dictation releases the microphone while any queued phrases finish typing.

In a real-time replay of a 7.44-second English recording on an RTX 5060 with a warm driver cache, the first words appeared about 1.6 seconds from the start of the audio. The app returned to idle about 0.16 seconds after stop. A separate run of 25 consecutive phrases of roughly 20 seconds each peaked at 1.68 GiB of GPU memory. The first use after installation or a driver update can take longer while the GPU builds its shader cache. After installing the model, `type-assist device --warmup` can prepare that cache in advance.

## CLI

```sh
type-assist
type-assist toggle
type-assist start
type-assist stop
type-assist status
type-assist stats
type-assist device
```

`status` reports `setup`, `checking-model`, `idle`, `recording`, `finishing`, or the latest error. `stats` prints service statistics, installation progress, GPU details and settings as JSON. Use `type-assist download` to verify or repair the installed model. The executable lives at `~/.local/bin/type-assist`. If your shell cannot find it, invoke the full path or add `~/.local/bin` to `PATH`.

For a managed deployment, `TYPE_ASSIST_SOURCE` provides the initial microphone selection until the user saves settings. List source names with `pactl list short sources` and set the environment variable with `systemctl --user edit type-assist.service`.

```ini
[Service]
Environment=TYPE_ASSIST_SOURCE=your_pulse_source_name
```

Apply the change with `systemctl --user restart type-assist.service`. Service errors are available in `journalctl --user -u type-assist.service -b`.

## Development

From a source checkout on Arch, run `./install.sh` to build and install for your account. To build the graphical installer for distribution, run `scripts/build-installer` on x86_64 Arch with the Qt and KDE development libraries, CMake, Make, a C/C++ compiler, pkgconf, uv, and the Arch licenses package installed. The archive is written to `dist/type-assist-installer-linux-x86_64.tar.gz`.

```sh
uv venv .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python -m unittest discover -s tests
```

To debug in the foreground, stop the installed service with `systemctl --user stop type-assist.service` and run `.venv/bin/python -m type_assist serve`. The normal shortcut and CLI then control the foreground process. Restart the installed service after exiting the foreground process.
