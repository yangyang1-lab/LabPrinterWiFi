# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""No Windows credentials, spooler, HTTP requests or WiFi changes during these tests."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import HP_Printer_WiFi_V1_5_2 as app
import file_print
import printer_setup as setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder))
        self.vault = Mock()
        self.vault.read.return_value = None
        self.device = setup.Printer('DIRECT-Example', '02000000000a', '192.168.88.9', 'HP M477 Example')

    def test_separate_secret_storage(self):
        self.assertIsNone(setup.load())
        key = 'example-credential'
        setup.save(self.device, key, self.vault)
        self.assertEqual(setup.load(), self.device)
        raw = setup.location().read_text('utf8')
        self.assertNotIn(key, raw)
        self.assertEqual(set(json.loads(raw)), {'ssid','mac','host','queue'})
        self.vault.save.assert_called_once_with(self.device.credential, key)
        self.assertNotEqual(app.CredentialStore.target(self.device.credential),
                            app.DirectStore.target(self.device.credential))

    def test_bad_profile_or_key(self):
        for field, value in [('mac','000000000000'), ('mac','abc'), ('mac','ffffffffffff'),
                             ('ssid','Some Router'), ('ssid','DIRECT-'+'字'*10),('host','8.8.8.8'),
                             ('host','127.0.0.1'), ('host','http://192.168.88.1'), ('queue','')]:
            with self.assertRaises(ValueError):
                replace(self.device, **{field:value})
        with self.assertRaises(ValueError):
            setup.save(self.device,'short',self.vault)
        self.assertFalse(self.vault.save.called)
        self.assertFalse(setup.location().exists())
        setup.location().parent.mkdir()
        setup.location().write_text('{"ssid":null}')
        with self.assertRaises(RuntimeError):
            setup.load()

    def test_save_failure_preserves_old_binding(self):
        setup.save(self.device, 'original-value', self.vault)
        self.vault.read.return_value = 'original-value'
        with patch.object(setup.os,'replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                setup.save(replace(self.device, host='192.168.88.11'), 'changed-value', self.vault)
        self.assertEqual(setup.load(), self.device)
        self.vault.save.assert_called_with(self.device.credential, 'original-value')
        self.assertEqual(list(setup.location().parent.iterdir()), [setup.location()])

    def test_missing_profile_does_not_contact_devices(self):
        view = Mock()
        with patch.object(app,'EXPECTED_MAC',''), patch.object(app,'DIRECT_PASSWORD',None), \
                patch.object(app,'WLAN',side_effect=AssertionError), \
                patch('device_status.read_queue',return_value=Mock()), \
                patch('device_status.collect',side_effect=AssertionError):
            app.App.initialize_direct(view)
            app.App.refresh(view)
            view.launch.assert_not_called()
            view.configure_device.assert_called_once_with()
            self.assertIn('配置打印机',app.read_device_snapshot(lambda:False).note)
            with self.assertRaises(RuntimeError):
                app.direct_profile_xml()

    def test_bound_name_address_and_xml(self):
        for name in ('HOST','BASE','REFERER','DIRECT_SSID','EXPECTED_MAC',
                     'DIRECT_PASSWORD','DIRECT_RETRY_PROFILE'):
            self.enterContext(patch.object(app, name, getattr(app, name)))
        self.enterContext(patch.object(file_print,'M477',file_print.M477))
        app.bind_device(self.device, 'demo-test<&>')
        self.assertEqual(file_print.M477, self.device.queue)
        self.assertTrue(app.REFERER.startswith('http://'+self.device.host+'/'))
        self.assertEqual(app.EXPECTED_MAC,self.device.mac)
        self.assertIn('<name>DIRECT-Example</name>',app.direct_profile_xml())
        self.assertIn('demo-test&lt;&amp;&gt;',app.direct_profile_xml())
