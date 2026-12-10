# Type Assist

English voice dictation for KDE Plasma on Wayland. Focus a text field, press **Windows+Ctrl+Shift+Pause**, and speak. KDE calls the Windows key **Meta**. Text appears at the cursor after each pause. Press the same shortcut to stop and finish the last phrase. Keep the intended field focused until the last words appear.

## Install on Arch Linux

Run the installer from your Plasma session. It installs the app for your user, downloads and verifies the model, registers the shortcut, and starts a systemd user service. The service starts automatically on subsequent graphical logins.

```sh
./install.sh
```

The desktop integration needs KWin 6.8 or newer and libei 1.6 or newer. The installer can use an existing `kwin-type` executable or build its pinned source. On a standard Plasma installation the relevant Arch packages are `python`, `uv`, `libpulse`, `pipewire-pulse`, `libei`, `libxkbcommon`, `dbus`, `gcc` and `pkgconf`. The inference runtime also needs a working Vulkan driver for your GPU, supplied by `nvidia-utils` on this machine.

If another action owns **Windows+Ctrl+Shift+Pause**, choose a binding for **Type Assist** in **System Settings → Keyboard → Shortcuts**. You can use the same settings to change the shortcut later.

On the standard PC layout, holding Ctrl turns Pause into Break. The installer uses `xkbcli` to detect this and adds a per-user keyboard mapping for the dictation shortcut. If the installer asks you to sign out of Plasma, sign back in once to load the mapping. In the meantime, `type-assist toggle` starts and stops dictation.

## How it works

- The shortcut opens the current default microphone through PipeWire's PulseAudio interface. WebRTC voice activity detection identifies phrases locally and retains 200 ms of audio before speech detection. A pause of about 0.6 seconds commits the phrase. Continuous speech is split at 20 seconds.
- NVIDIA's **Parakeet Unified English 0.6B** supplies capitalization and punctuation. The app runs Q8 weights through transcribe.cpp on the GPU. The model loads while you start speaking, stays warm between phrases, and unloads after 90 seconds of idle time. [Model card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) · [Q8 weights and English benchmark](https://huggingface.co/memoravox/parakeet-unified-en-0.6b-gguf)
- KWin inserts each phrase into the focused app and adds a space for the next phrase. Native Wayland text fields support Unicode. For apps using KWin's keyboard-event fallback, including XWayland apps, the active keyboard layout can limit which characters appear. The clipboard stays available for normal use. [kwin-type](https://git.zx2c4.com/kwin-type/about/)
- Audio and transcripts stay in memory. Dictation works offline after installation. Stopping dictation releases the microphone while any queued phrases finish typing.

On an RTX 5060, a warm model transcribed a 7.44-second English sample in 0.10 seconds and a 20-second sample in 0.21 seconds. Peak GPU memory attributed to the dictation process was 797 MiB across these runs. These measurements exclude the pause used to detect the end of a phrase. The installer runs a synthetic phrase to warm the GPU driver's shader cache.

## CLI

```sh
type-assist toggle
type-assist start
type-assist stop
type-assist status
type-assist device
```

`status` reports `idle`, `recording`, `finishing`, or the most recent error. Use `type-assist download` to verify or repair the installed model. The executable lives at `~/.local/bin/type-assist`. If your shell cannot find it, invoke the full path or add `~/.local/bin` to `PATH`.

To select a particular mic, list the sources with `pactl list short sources`, run `systemctl --user edit type-assist.service`, and set its name in the override.

```ini
[Service]
Environment=TYPE_ASSIST_SOURCE=your_pulse_source_name
```

Apply the change with `systemctl --user restart type-assist.service`. Service errors are available in `journalctl --user -u type-assist.service -b`.

## Development

```sh
uv venv .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python -m unittest discover -s tests
```

To debug in the foreground, stop the installed service with `systemctl --user stop type-assist.service` and run `.venv/bin/python -m type_assist serve`. The normal shortcut and CLI then control the foreground process. Restart the installed service after exiting the foreground process.
