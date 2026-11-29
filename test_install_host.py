import io
import json
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import install_host


class InstallHostTests(unittest.TestCase):
    OFFICIAL_ORIGIN = "chrome-extension://nngceckbapebfimnlniiiahkandclblb/"
    OTHER_ORIGIN = "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)

        self.dia_app = root / "Dia.app"
        self.write_app_info(self.dia_app, "company.thebrowser.dia")
        self.dia_data = root / "Dia"
        extension = (
            self.dia_data / "User Data" / "Default" / "Extensions"
            / "nngceckbapebfimnlniiiahkandclblb" / "1"
        )
        extension.mkdir(parents=True)
        (extension / "manifest.json").write_text(
            json.dumps({"name": "Bitwarden Password Manager"}), encoding="utf-8"
        )

        bitwarden = root / "Bitwarden.app"
        self.write_app_info(bitwarden, "com.bitwarden.desktop")
        proxy = bitwarden / "Contents" / "MacOS" / "desktop_proxy"
        proxy.parent.mkdir()
        proxy.touch()
        proxy.chmod(0o755)
        self.source = root / "chrome.json"
        self.chrome_manifest = {
            "name": "com.8bit.bitwarden",
            "description": "Bitwarden desktop integration",
            "path": str(proxy),
            "type": "stdio",
            "allowed_origins": [self.OTHER_ORIGIN],
        }
        self.source.write_text(json.dumps(self.chrome_manifest), encoding="utf-8")
        self.target = self.dia_data / "NativeMessagingHosts" / "com.8bit.bitwarden.json"

    @staticmethod
    def write_app_info(app, identifier):
        info = app / "Contents" / "Info.plist"
        info.parent.mkdir(parents=True)
        info.write_bytes(plistlib.dumps({"CFBundleIdentifier": identifier}))

    def run_installer(self, *args):
        argv = [
            "install_host.py", "--dia-app", str(self.dia_app),
            "--dia-data", str(self.dia_data), "--chrome-manifest", str(self.source),
            *args,
        ]
        signature = "Identifier=com.bitwarden.desktop\nTeamIdentifier=LTZ2PFU5D6\n"
        codesign = subprocess.CompletedProcess(["codesign"], 0, stdout="", stderr=signature)
        with (
            patch("sys.argv", argv),
            patch("install_host.subprocess.run", return_value=codesign),
            redirect_stdout(io.StringIO()) as output,
        ):
            install_host.main()
        return output.getvalue()

    def backups(self):
        return list(self.target.parent.glob(f"{self.target.name}.backup-*"))

    def test_apply_limits_dia_to_official_origin(self):
        chrome_bytes = self.source.read_bytes()
        self.target.parent.mkdir()
        self.target.write_bytes(chrome_bytes)

        self.run_installer("--apply")

        expected = dict(self.chrome_manifest, allowed_origins=[self.OFFICIAL_ORIGIN])
        self.assertEqual(json.loads(self.target.read_bytes()), expected)
        self.assertEqual(self.source.read_bytes(), chrome_bytes)
        backups = self.backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), chrome_bytes)

    def test_apply_backs_up_and_repairs_damaged_target(self):
        self.target.parent.mkdir()
        for damaged in (b'{"name":', b"\xff", b"[]"):
            with self.subTest(damaged=damaged):
                self.target.write_bytes(damaged)
                previous_backups = set(self.backups())

                self.assertIn("installation needed", self.run_installer())
                self.assertEqual(self.target.read_bytes(), damaged)
                self.assertEqual(set(self.backups()), previous_backups)

                self.run_installer("--apply")
                new_backups = set(self.backups()) - previous_backups
                self.assertEqual(len(new_backups), 1)
                self.assertEqual(new_backups.pop().read_bytes(), damaged)
                expected = dict(self.chrome_manifest, allowed_origins=[self.OFFICIAL_ORIGIN])
                self.assertEqual(json.loads(self.target.read_bytes()), expected)

                updated_backups = set(self.backups())
                self.assertIn("already correct", self.run_installer("--apply"))
                self.assertEqual(set(self.backups()), updated_backups)


if __name__ == "__main__":
    unittest.main()
