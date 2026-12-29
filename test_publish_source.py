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
        self.enterContext(patch.object(release, 'PENDING', self.root / 'pending'))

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

    def test_retry_reuses_the_verified_binary(self):
        self.enterContext(patch.object(release, 'ROOT', self.root))
        self.enterContext(patch.object(release, 'GitHub'))
        self.enterContext(patch.object(release, 'git', return_value='head refs/heads/main'))
        (self.root/'build').mkdir()
        release.PENDING.write_text('head')
        exe = self.root/'example.exe'
        exe.write_bytes(b'approved')
        digest = release.hashlib.sha256(exe.read_bytes()).hexdigest()
        with patch.object(release, 'upload_release', side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                release.publish_binary('V1.2.3','head',exe,digest)
        exe.write_bytes(b'new timestamp')
        with patch.object(release,'upload_release') as send:
            release.publish_binary('V1.2.3','head',exe,release.hashlib.sha256(exe.read_bytes()).hexdigest())
            self.assertEqual(send.call_args.args[-2:], (b'approved', digest))
        self.assertFalse(release.PENDING.exists())

    def test_release_continues_after_source_push(self):
        self.marker.write_text(release.PROJECT)
        release.PENDING.write_text('head')
        def local(*args):
            return {'branch':'main','remote':release.REMOTE,'rev-parse':'head',
                    'ls-tree':'HP_Printer_WiFi_V1_2_3.py','status':''}[args[0]]
        with patch.object(release,'git',side_effect=local), \
                patch.object(release,'verify_snapshot',return_value='digest'), \
                patch.object(release,'publish_binary') as upload:
            release.publish('V1.2.3', 'approved.exe')
            upload.assert_called_once_with('V1.2.3','head','approved.exe','digest')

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
