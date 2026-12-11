import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from type_assist.session import Session
from type_assist.settings import Settings, settings_path


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.config)}))

    def test_fresh_and_corrupt_config_fall_back_to_the_launch_source(self):
        path = settings_path()
        self.assertEqual(path, self.config / "type-assist/settings.json")
        self.assertEqual(Settings.load(path, "usb-mic"), Settings(source="usb-mic"))
        self.assertFalse(path.exists())
        path.parent.mkdir()
        path.write_text("broken", encoding="utf-8")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(Settings.load(path, None), Settings())

    def test_invalid_update_never_replaces_the_last_saved_settings(self):
        session = Session(Mock(), None)
        saved = {"source": "usb-mic", "pause_ms": 1000, "idle_seconds": 60}
        session.configure(saved)
        for data in (None, {}, {**saved, "extra": 1}, {**saved, "source": 1},
                     {**saved, "source": "usb\x00mic"}, {**saved, "pause_ms": 301},
                     {**saved, "pause_ms": 298}, {**saved, "pause_ms": 2020},
                     {**saved, "idle_seconds": True}, {**saved, "idle_seconds": 1.5},
                     {**saved, "idle_seconds": -1}, {**saved, "idle_seconds": 601}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                session.configure(data)
        with patch("type_assist.settings.os.replace", side_effect=OSError("disk error")):
            with self.assertRaisesRegex(RuntimeError, "save"):
                session.configure({**saved, "source": ""})
        self.assertEqual(session.settings_snapshot(), saved)
        self.assertEqual(json.loads(settings_path().read_text(encoding="utf-8")), saved)
        self.assertEqual(list(settings_path().parent.iterdir()), [settings_path()])
