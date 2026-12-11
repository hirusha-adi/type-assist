import argparse
import json
import asyncio
import os
from pathlib import Path
import sys

from .model import default_model_dir, fetch_model


def open_window() -> None:
    app_id = "io.github.hirusha_adi.TypeAssist.Desktop"
    token = os.environ.get("XDG_ACTIVATION_TOKEN")
    platform = ["1", "activation-token", "s", token] if token else ["0"]
    # Wait for Activate to be delivered even when the launching program exits immediately.
    os.execlp("busctl", "busctl", "--user", "--quiet", "call", app_id,
              "/" + app_id.replace(".", "/"), "org.freedesktop.Application", "Activate", "a{sv}", *platform)


def main() -> int:
    parser = argparse.ArgumentParser(description="Local English dictation for KDE Wayland.")
    commands = parser.add_subparsers(dest="command", help="open the desktop app when omitted")
    for name, help_text in (
        ("toggle", "start dictation or finish the current session"),
        ("start", "begin recording from the microphone"),
        ("stop", "stop recording and finish typing pending speech"),
        ("status", "show the recording state or the last error"),
        ("stats", "show live service and GPU statistics as JSON"),
    ):
        commands.add_parser(name, help=help_text)
    device = commands.add_parser("device", help="show the hardware GPU selected for inference")
    report = device.add_mutually_exclusive_group()
    report.add_argument("--json", action="store_true", help="show the selected GPU and its memory capacity as JSON")
    report.add_argument("--warmup", action="store_true",
                        help="run a synthetic phrase to initialize the GPU driver cache")
    download = commands.add_parser("download", help="download and verify the English model")
    daemon = commands.add_parser("serve", help="run the dictation service in the foreground")
    for sub in (device, download, daemon):
        sub.add_argument("--model-dir", type=Path, default=default_model_dir())
    daemon.add_argument("--source", default=os.getenv("TYPE_ASSIST_SOURCE"), help="PulseAudio source name")
    daemon.add_argument("--threads", default=os.getenv("TYPE_ASSIST_THREADS", "1"), type=int,
                        help="number of CPU helper threads for the GPU inference session")
    args = parser.parse_args()

    try:
        if args.command is None:
            open_window()
        elif args.command == "download":
            fetch_model(args.model_dir)
            print(f"Model ready in {args.model_dir}")
        elif args.command == "device":
            from .asr import Recognizer, gpu_device

            device = gpu_device()
            name = f"{device.description} ({device.kind})"
            if args.json:
                print(json.dumps({"name": name, "memory_total": device.memory_total}))
                return 0
            print(name)
            if args.warmup:
                from .audio import CHUNK_FRAMES, FRAME_BYTES

                print("Preparing the GPU for dictation…", flush=True)
                recognizer = Recognizer(args.model_dir)
                # Fill the encoder's sliding context so the driver can cache
                # shaders for sustained speech as well as the first update.
                chunk = b"\x00\x00\x01\x00" * (CHUNK_FRAMES * FRAME_BYTES // 4)
                for _ in range(50):
                    recognizer.feed(chunk, final=False)
                recognizer.feed(b"", final=True)
        elif args.command == "serve":
            from .installation import Installation
            from .service import serve
            from .session import Session
            from .worker import Worker

            if args.threads < 1:
                parser.error("--threads must be positive")
            session = Session(Worker(args.model_dir, args.threads), args.source)
            asyncio.run(serve(session, Installation(args.model_dir)))
        else:
            from .service import request

            response = asyncio.run(request(args.command))
            if args.command in ("start", "toggle") and response in ("setup", "checking-model"):
                open_window()
            if response.startswith("error:"):
                print(response, file=sys.stderr)
                return 1
            print(response)
    except (OSError, RuntimeError, ImportError) as exc:
        print(f"type-assist: {exc}", file=sys.stderr)
        return 1
    return 0
