# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Release checks use a temporary directory and never call a remote."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import publish_source as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marker = self.root / 'enable'
        self.enterContext(patch.object(release, 'MARKER', self.marker))

    def test_disabled_without_local_opt_in(self):
        with patch.object(release, 'git', side_effect=AssertionError):
            release.publish('V1.2.3', None)

    def test_same_or_older_version_cannot_push(self):
        self.marker.write_text(release.PROJECT)
        def local(*args):
            if args[0]=='branch':
                return 'main'
            if args[0]=='remote':
                return release.REMOTE
            if args[0]=='rev-parse':
                return 'base'
            if args[0]=='ls-tree':
                return 'HP_Printer_WiFi_V1_2_10.py'
            raise AssertionError(args)
        with patch.object(release, 'git', side_effect=local), patch('builtins.print'):
            release.publish('V1.2.10', None)
            release.publish('V1.2.9', None)

    def test_refuses_unexpected_remote(self):
        self.marker.write_text(release.PROJECT)
        with patch.object(release, 'git', side_effect=['main','another-remote']):
            with self.assertRaises(RuntimeError):
                release.publish('V1.2.3', None)

    def test_blocks_local_settings_and_binaries(self):
        for name in ['LICENSE','build_versioned.py','printer_setup.py','LabPrinterWiFi_V1.2.3_Help.html']:
            (self.root/name).touch()
        main = self.root/'HP_Printer_WiFi_V1_2_3.py'
        content = "APP_VERSION='V1.2.3'\nEXPECTED_MAC=''\nDIRECT_SSID='DIRECT-EXAMPLE'\nDIRECT_PASSWORD="
        main.write_text(content+"'fake-value'")
        with self.assertRaises(RuntimeError):
            release.check_source(self.root, 'V1.2.3')
        main.write_text(content+"None")
        release.check_source(self.root, 'V1.2.3')
        (self.root/'printer.exe').touch()
        with self.assertRaises(RuntimeError):
            release.check_source(self.root, 'V1.2.3')
