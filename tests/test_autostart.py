"""Unit tests for cross-platform launch-at-startup (autostart) support."""
import copy
import json
import os
import plistlib
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ORIG_APPDATA = os.environ.get("APPDATA")
_ORIG_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")
_TEST_PROFILE = tempfile.mkdtemp(prefix="flowbench-autostart-tests-")
os.environ["APPDATA"] = os.path.join(_TEST_PROFILE, "APPDATA")
os.environ["LOCALAPPDATA"] = os.path.join(_TEST_PROFILE, "LOCALAPPDATA")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)

from app.qt_lifetime import register_qt_cleanup

register_qt_cleanup()

from PySide6.QtWidgets import QApplication

import main
from app.services import autostart
from app.services.settings import AppSettings, settings


def tearDownModule():
    if _ORIG_APPDATA is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _ORIG_APPDATA
    if _ORIG_LOCALAPPDATA is None:
        os.environ.pop("LOCALAPPDATA", None)
    else:
        os.environ["LOCALAPPDATA"] = _ORIG_LOCALAPPDATA
    shutil.rmtree(_TEST_PROFILE, ignore_errors=True)


class _FakeWinreg:
    """In-memory fake of stdlib winreg so tests never touch the host registry."""

    HKEY_CURRENT_USER = 1
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1
    REG_BINARY = 3

    def __init__(self):
        self.store = {}  # (hive, subkey_lower) -> {name: (value, reg_type)}

    class _Handle:
        def __init__(self, reg, key):
            self._reg = reg
            self._key = key

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    def CreateKeyEx(self, hive, subkey, _reserved=0, _access=0):
        k = (hive, subkey.lower())
        self.store.setdefault(k, {})
        return self._Handle(self, k)

    def OpenKey(self, hive, subkey, _reserved=0, _access=0):
        k = (hive, subkey.lower())
        if k not in self.store:
            raise FileNotFoundError(subkey)
        return self._Handle(self, k)

    def SetValueEx(self, handle, name, _reserved, reg_type, value):
        self.store.setdefault(handle._key, {})[name] = (value, reg_type)

    def QueryValueEx(self, handle, name):
        bucket = self.store.get(handle._key, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        return bucket[name]

    def DeleteValue(self, handle, name):
        bucket = self.store.get(handle._key, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        del bucket[name]


class AutostartServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = copy.deepcopy(settings._data)

    def tearDown(self):
        settings._data.clear()
        settings._data.update(self._saved_settings)

    def test_command_builder_handles_frozen_and_source_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Flow Bench"
            root.mkdir()
            exe = root / "FlowBench.exe"
            exe.write_bytes(b"")
            cmd = autostart.build_windows_command(frozen=True, executable=str(exe))
            self.assertEqual(cmd, f'"{exe}" --autostart')

            py_dir = root / "py"
            py_dir.mkdir()
            py_exe = py_dir / "python.exe"
            pyw_exe = py_dir / "pythonw.exe"
            script = root / "main.py"
            py_exe.write_bytes(b"")
            pyw_exe.write_bytes(b"")
            script.write_text("", encoding="utf-8")

            with patch.object(autostart.sys, "platform", "win32"):
                cmd_src = autostart.build_windows_command(
                    frozen=False, executable=str(py_exe), main_script=script
                )
            self.assertEqual(cmd_src, f'"{pyw_exe}" "{script}" --autostart')

            pyw_exe.unlink()
            with patch.object(autostart.sys, "platform", "win32"):
                cmd_fallback = autostart.build_windows_command(
                    frozen=False, executable=str(py_exe), main_script=script
                )
            self.assertEqual(cmd_fallback, f'"{py_exe}" "{script}" --autostart')

    def test_windows_registry_enable_disable_and_task_manager_override(self):
        fake = _FakeWinreg()
        with patch.dict(sys.modules, {"winreg": fake}), \
             patch.object(autostart.sys, "platform", "win32"):
            self.assertFalse(autostart.is_enabled())

            ok, err = autostart.set_enabled(True)
            self.assertTrue(ok, err)
            self.assertTrue(autostart.is_enabled())
            run_bucket = fake.store[(fake.HKEY_CURRENT_USER, autostart.WIN_RUN_KEY.lower())]
            self.assertIn("--autostart", run_bucket[autostart.APP_NAME][0])

            # Simulate user disabling FlowBench in Windows Task Manager -> Startup Apps.
            approved_key = (fake.HKEY_CURRENT_USER, autostart.WIN_STARTUP_APPROVED_KEY.lower())
            fake.store[approved_key] = {
                autostart.APP_NAME: (bytes([0x03]) + b"\x00" * 11, fake.REG_BINARY)
            }
            self.assertFalse(autostart.is_enabled())

            # Re-enabling inside FlowBench clears the Task Manager disabled override.
            ok, err = autostart.set_enabled(True)
            self.assertTrue(ok, err)
            self.assertTrue(autostart.is_enabled())
            self.assertNotIn(autostart.APP_NAME, fake.store.get(approved_key, {}))

            ok, err = autostart.set_enabled(False)
            self.assertTrue(ok, err)
            self.assertFalse(autostart.is_enabled())
            # Disabling again when already absent stays idempotent.
            ok, err = autostart.set_enabled(False)
            self.assertTrue(ok, err)

    def test_sync_if_enabled_only_refreshes_frozen_builds(self):
        fake = _FakeWinreg()
        run_key = (fake.HKEY_CURRENT_USER, autostart.WIN_RUN_KEY.lower())
        fake.store[run_key] = {autostart.APP_NAME: ('"C:\\Old\\FlowBench.exe" --autostart', fake.REG_SZ)}
        with patch.dict(sys.modules, {"winreg": fake}), \
             patch.object(autostart.sys, "platform", "win32"):
            # Source run must never overwrite an existing installed binary entry.
            with patch.object(autostart.sys, "frozen", False, create=True):
                autostart.sync_if_enabled(True)
            self.assertEqual(fake.store[run_key][autostart.APP_NAME][0], '"C:\\Old\\FlowBench.exe" --autostart')

            # Frozen build refreshes the path to its current location.
            with patch.object(autostart.sys, "frozen", True, create=True), \
                 patch.object(autostart.sys, "executable", r"C:\New\FlowBench.exe"):
                autostart.sync_if_enabled(True)
            self.assertEqual(
                fake.store[run_key][autostart.APP_NAME][0],
                f'"{os.path.abspath(r"C:\New\FlowBench.exe")}" --autostart',
            )

    def test_linux_and_macos_autostart_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}), \
                 patch.object(autostart.sys, "platform", "linux"):
                self.assertFalse(autostart.is_enabled())
                ok, err = autostart.set_enabled(True)
                self.assertTrue(ok, err)
                self.assertTrue(autostart.is_enabled())
                desktop = xdg / "autostart" / autostart.LINUX_DESKTOP_NAME
                text = desktop.read_text(encoding="utf-8")
                self.assertIn("[Desktop Entry]", text)
                self.assertIn("--autostart", text)
                ok, err = autostart.set_enabled(False)
                self.assertTrue(ok, err)
                self.assertFalse(desktop.exists())

            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            with patch.object(Path, "home", return_value=fake_home), \
                 patch.object(autostart.sys, "platform", "darwin"):
                self.assertFalse(autostart.is_enabled())
                ok, err = autostart.set_enabled(True)
                self.assertTrue(ok, err)
                self.assertTrue(autostart.is_enabled())
                plist_path = fake_home / "Library" / "LaunchAgents" / f"{autostart.MAC_PLIST_LABEL}.plist"
                with open(plist_path, "rb") as fh:
                    parsed = plistlib.load(fh)
                self.assertEqual(parsed["Label"], autostart.MAC_PLIST_LABEL)
                self.assertTrue(parsed["RunAtLoad"])
                self.assertIn("--autostart", parsed["ProgramArguments"])
                ok, err = autostart.set_enabled(False)
                self.assertTrue(ok, err)
                self.assertFalse(plist_path.exists())

    def test_should_start_minimized_to_tray_conditions(self):
        with patch("PySide6.QtWidgets.QSystemTrayIcon.isSystemTrayAvailable", return_value=True):
            settings._data["minimize_to_tray"] = True
            settings._data["disclaimer_accepted"] = True
            self.assertTrue(main._should_start_minimized_to_tray(["--autostart"]))
            self.assertFalse(main._should_start_minimized_to_tray([]))
            self.assertFalse(main._should_start_minimized_to_tray(["--autostart", "--page", "stress"]))

            settings._data["minimize_to_tray"] = False
            self.assertFalse(main._should_start_minimized_to_tray(["--autostart"]))

            settings._data["minimize_to_tray"] = True
            settings._data["disclaimer_accepted"] = False
            self.assertFalse(main._should_start_minimized_to_tray(["--autostart"]))

        with patch("PySide6.QtWidgets.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            settings._data["minimize_to_tray"] = True
            settings._data["disclaimer_accepted"] = True
            self.assertFalse(main._should_start_minimized_to_tray(["--autostart"]))

    def test_settings_view_autostart_toggle_and_error_rollback(self):
        from app.ui.settings_view import SettingsView

        os_state = {"enabled": False}
        fail_next = {"os": False}

        def fake_is_enabled():
            return os_state["enabled"]

        def fake_set_enabled(flag):
            if fail_next["os"]:
                return False, "access denied"
            os_state["enabled"] = bool(flag)
            return True, ""

        with patch("app.ui.settings_view.autostart.is_supported", return_value=True), \
             patch("app.ui.settings_view.autostart.is_enabled", side_effect=fake_is_enabled), \
             patch("app.ui.settings_view.autostart.set_enabled", side_effect=fake_set_enabled):
            view = SettingsView()
            try:
                self.assertFalse(view.autoStartSwitch.isChecked())

                # Enable succeeds and persists setting.
                view._autostart_changed(True)
                self.assertTrue(os_state["enabled"])
                self.assertTrue(settings.launch_at_startup)

                # Disable succeeds and persists setting.
                view._autostart_changed(False)
                self.assertFalse(os_state["enabled"])
                self.assertFalse(settings.launch_at_startup)

                # OS write failure rolls back switch without changing setting.
                fail_next["os"] = True
                view.autoStartSwitch.setChecked(True)
                self.assertFalse(os_state["enabled"])
                self.assertFalse(view.autoStartSwitch.isChecked())
                self.assertFalse(settings.launch_at_startup)

                # Settings persistence failure rolls back OS state too.
                fail_next["os"] = False
                with patch("app.ui.settings_view.settings.set", return_value=False):
                    view._autostart_changed(True)
                self.assertFalse(os_state["enabled"])
                self.assertFalse(view.autoStartSwitch.isChecked())
            finally:
                view.deleteLater()
                self.app.processEvents()

    def test_settings_sanitizes_launch_at_startup_and_excludes_from_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APPDATA": tmp}):
                cfg_dir = Path(tmp) / "FlowBench"
                cfg_dir.mkdir(parents=True)
                (cfg_dir / "settings.json").write_text(
                    json.dumps({"launch_at_startup": "yes", "_lang_migrated": True}),
                    encoding="utf-8",
                )
                s = AppSettings()
                self.assertFalse(s.launch_at_startup)
                self.assertNotIn("launch_at_startup", s.safe_snapshot())

    def test_uninstaller_clears_autostart_entry(self):
        from flowbench_installer import core, session

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "FlowBench"
            target.mkdir()
            (target / core.APP_EXE).write_bytes(b"MZ")
            (target / core.MARKER_NAME).write_text(
                json.dumps({"version": "1.2.21", "shortcuts": []}), encoding="utf-8"
            )

            called = []
            fake_plat = types.SimpleNamespace(
                wait_for_exit=lambda _pid, _t: True,
                shortcut_paths=lambda: {},
                remove_files=lambda _paths: None,
                registered_install_dir=lambda: target,
                delete_uninstall_entry=lambda: called.append("uninstall"),
                delete_autostart_entry=lambda: called.append("autostart"),
                notify_shell=lambda: None,
                running_instances=lambda _exes: [],
            )
            un = session.UninstallSession(target, platform=fake_plat)
            warnings = un.run()
            self.assertEqual(warnings, [])
            self.assertEqual(called, ["uninstall", "autostart"])


if __name__ == "__main__":
    unittest.main()
