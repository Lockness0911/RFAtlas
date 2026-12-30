"""Focused BUG-067 uninstall cleanup coverage."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / "Application" / "installer" / "RFAtlasSetup.cs"


class Bug067UninstallTests(unittest.TestCase):
    def setUp(self):
        self.text = SETUP.read_text(encoding="utf-8")

    def test_uninstall_without_retention_removes_installed_state(self):
        self.assertIn("if (!keepUserData)", self.text)
        self.assertIn("DeleteRfAtlasOwnedDirectory(UserDataRoot(), UserDataRoot())", self.text)
        self.assertIn("DeleteRfAtlasOwnedDirectory(InstalledLocalAppRoot(), InstalledLocalAppRoot())", self.text)
        self.assertIn("DeleteRfAtlasOwnedDirectory(InstalledLocalAppFallbackRoot(), InstalledLocalAppFallbackRoot())", self.text)
        self.assertIn('Path.Combine(_programData, "cache")', self.text)
        self.assertIn('Path.Combine(_programData, "setup.log")', self.text)
        self.assertIn('"RF Atlas", "installed"', self.text)

    def test_retention_preserves_user_data_and_settings(self):
        self.assertIn("User data preserved at ", self.text)
        self.assertIn("Installed settings preserved at ", self.text)
        self.assertIn("user data and settings on uninstall", self.text)

    def test_uninstall_removes_only_rf_atlas_owned_paths(self):
        self.assertIn("IsRfAtlasOwnedPath", self.text)
        self.assertIn("Refusing to remove a path outside RF Atlas ownership", self.text)
        self.assertNotIn("Documents\\\\WRDT", self.text)
        self.assertNotIn("--unregister WRDT", self.text)
        self.assertIn("--unregister RFAtlas", self.text)
        self.assertIn("EnsureOwnedDistro()", self.text)
        self.assertNotIn('LocalApplicationData), "RF Atlas", "development"', self.text)
        self.assertNotIn('LocalApplicationData), "RFAtlas", "development"', self.text)

    def test_development_logs_are_not_uninstall_targets(self):
        self.assertNotIn('Development\\RFAtlas\\Logs', self.text)
        self.assertNotIn('Development\\RFAtlas\\Data', self.text)
