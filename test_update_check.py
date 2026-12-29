# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Release lookup tests. No network, credentials or GUI."""
import http.client
import queue
import unittest
from unittest.mock import patch

import update_check as updates


class UpdateTests(unittest.TestCase):
    def test_versions_compare_as_numbers(self):
        tag = updates.PROJECT_URL + '/releases/tag/'
        for latest, current, result in [
                ('V1.10.0','V1.9.99','V1.10.0'),('v2.0.0','V1.99.99','V2.0.0'),
                ('1.2.11','V1.2.9','V1.2.11'),('V1.2.3','v1.2.3',''),
                ('V1.0.4','V1.0.5',''),('V2.0.0-rc1','V1.2.3',None),
                ('nightly','V1.2.3',None),('V2.0.0','dev',None)]:
            with self.subTest(latest=latest,current=current):
                self.assertEqual(updates.available_version(tag+latest,current),result)
        self.assertEqual(updates.available_version(updates.TAG_PATH+'v2.1.0','V2.0.9'),'V2.1.0')

    def test_invalid_locations_are_never_opened(self):
        for link in [None,'','/login','//example.org'+updates.TAG_PATH+'V2.0.0',
                     'https://github.com.example.org'+updates.TAG_PATH+'V2.0.0',
                     'https://github.com/other/LabPrinterWiFi/releases/tag/V2.0.0',
                     updates.TAG_PATH+'V2.0.0?next=bad',updates.TAG_PATH+'V2.0.0/download',
                     'http://github.com'+updates.TAG_PATH+'V2.0.0']:
            self.assertIsNone(updates.available_version(link,'V1.2.3'))

    def test_only_one_head_request(self):
        with patch.object(http.client,'HTTPSConnection') as connect:
            c=connect.return_value
            response=c.getresponse.return_value
            response.status=302
            response.getheader.return_value=updates.TAG_PATH+'V1.9.0'
            self.assertEqual(updates.check('V1.8.8'),'V1.9.0')
            connect.assert_called_once_with('github.com',timeout=6)
            c.request.assert_called_once_with('HEAD','/yangyang1-lab/LabPrinterWiFi/releases/latest',
                headers={'User-Agent':'LabPrinterWiFi','Cache-Control':'no-cache'})
            response.read.assert_not_called()
            c.close.assert_called_once()

    def test_silent_failures(self):
        for cause in [TimeoutError(),http.client.BadStatusLine('bad'),403,404,429,503,200]:
            events=queue.Queue()
            with patch.object(http.client,'HTTPSConnection') as connect:
                c=connect.return_value
                if isinstance(cause,int):
                    c.getresponse.return_value.status=cause
                else:
                    c.getresponse.side_effect=cause
                updates.worker(events,'V1.0.0')
                self.assertEqual(events.get_nowait(),('release_check',None))
                c.close.assert_called_once()
