# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline HP response, Windows status and cancellation tests."""
import http.client
import threading
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch
import queue

import device_status as ds
from device_ui import read_once
import HP_Printer_WiFi_V1_5_2 as app


def cartridge(code, n, kind='toner'):
    return f"""<ConsumableInfo><ConsumableTypeEnum>{kind}</ConsumableTypeEnum>
      <ConsumableLabelCode>{code}</ConsumableLabelCode>
      <ConsumableLifeState><ConsumableState>ok</ConsumableState></ConsumableLifeState>
      <ConsumableSelectibilityNumber>410X</ConsumableSelectibilityNumber>
      <ConsumablePercentageLevelRemaining>{n}</ConsumablePercentageLevelRemaining>
      <PreviousCartridgeData><ConsumablePercentageLevelRemaining>22</ConsumablePercentageLevelRemaining></PreviousCartridgeData>
      </ConsumableInfo>"""


def markup(name, content):
    return f'<{name} xmlns="urn:hp">{content}</{name}>'.encode()


class Pages:
    def __init__(self):
        self.pages = {
            '/IoMgmt/Adapters': markup('Adapters', '<HardwareConfig/>'),
            '/DevMgmt/ProductStatusDyn.xml': markup('ProductStatusDyn',
                '<Status><StatusCategory>ready</StatusCategory></Status><AlertTable>'
                '<Alert><ProductStatusAlertID>genuineHP</ProductStatusAlertID></Alert></AlertTable>'),
            '/DevMgmt/MediaHandlingDyn.xml': markup('MediaHandlingDyn',
                '<InputTray><InputBin>Tray1</InputBin><MediaSizeName>any</MediaSizeName></InputTray>'
                '<InputTray><InputBin>Tray2</InputBin><MediaSizeName>iso_a4_210x297mm</MediaSizeName></InputTray>'),
            '/DevMgmt/ConsumableConfigDyn.xml': markup('ConsumableConfigDyn',
                ''.join(cartridge(code, value) for code, value in zip('CKYM', [73, 100, 1, 0])))}
        self.calls = []

    def connect(self):
        conn = Mock()
        def request(method, path, headers):
            assert method == 'GET' and path in self.pages
            self.calls.append(path)
            answer = self.pages[path]
            if isinstance(answer, Exception):
                raise answer
            conn.getresponse.return_value = Mock(status=200, read=Mock(return_value=answer))
        conn.request.side_effect = request
        return conn

    def sample(self, verify=lambda _:True, stop=lambda:False):
        return ds.query(self.connect, '局域网', verify, ds.QueueInfo(2), stop)


class DeviceTests(unittest.TestCase):
    def test_verified_only_reading(self):
        fixture = Pages()
        sample = fixture.sample()
        self.assertEqual(sample.queue.jobs, 2)
        self.assertEqual((sample.network, sample.state, sample.paper), ('局域网', '就绪', '无告警'))
        self.assertEqual(sample.trays, '1 号 任意 · 2 号 A4')
        self.assertEqual([sample.supplies[c].percent for c in 'KCMY'], [100, 73, 0, 1])
        self.assertEqual(sample.supplies['K'].model, '410X')
        self.assertEqual(sample.supplies['Y'].warning, '余量低')
        self.assertEqual(sample.supplies['M'].warning, '已用尽')
        self.assertEqual(len(fixture.calls), 4)

    def test_missing_unknown_and_other_consumables(self):
        raw = '<root>' + ''.join(cartridge(c,n) for c,n in zip('KCMY', ('-1', '101', 'N/A',''))) + '</root>'
        supplies = ds.supplies_from(ET.fromstring(raw))
        self.assertTrue(all(s.percent is None and not s.warning for s in supplies.values()))
        self.assertEqual(ds.supplies_from(ET.fromstring('<r>'+cartridge('K',65,'drum')+cartridge('X',4)+'</r>')), {})
        self.assertTrue(ds.Supply(10).warning)
        self.assertFalse(ds.Supply(11).warning)

    @patch.object(app, 'EXPECTED_MAC', '020000000001')
    def test_device_has_to_match(self):
        fixture = Pages()
        self.assertIsNone(fixture.sample(app.printer_matches))
        self.assertEqual(fixture.calls, ['/IoMgmt/Adapters'])
        for ssid, mac, accepted in ((app.DIRECT_SSID,app.EXPECTED_MAC,True),
                                     ('elsewhere',app.EXPECTED_MAC,False),
                                     (app.DIRECT_SSID,'000000000000',False)):
            node = ET.fromstring(f'<HardwareConfig><MacAddress>{mac}</MacAddress>'
                                 f'<WifiNetwork><SSID>{ssid.encode().hex()}</SSID></WifiNetwork></HardwareConfig>')
            self.assertEqual(app.printer_matches(node), accepted)

    def test_partial_does_not_hide_other_readings(self):
        for invalid in (b'<html/>', b'<not-a-reply/>', b'<!DOCTYPE a><a/>', b'x'*(ds.LIMIT+1),
                        b'<invalid>', TimeoutError(), http.client.IncompleteRead(b'')):
            with self.subTest(problem=type(invalid)):
                pages = Pages()
                pages.pages['/DevMgmt/ConsumableConfigDyn.xml'] = invalid
                sample = pages.sample()
                self.assertEqual(sample.supplies, {})
                self.assertEqual(sample.state, '就绪')
                self.assertIn('A4',sample.trays)

    def test_paper_alert_and_unknown(self):
        for name, outcome in (('inputTrayEmpty','缺纸'),('paperJam','卡纸'),('paperOut','缺纸'),
                              ('mediaMismatch','纸张不符'),('trayOpen','纸盒打开')):
            fixture = Pages()
            fixture.pages['/DevMgmt/ProductStatusDyn.xml'] = markup('ProductStatusDyn',
                f'<AlertTable><Alert><ProductStatusAlertID>{name}</ProductStatusAlertID>'
                '<Severity>Error</Severity></Alert></AlertTable>')
            sample = fixture.sample()
            self.assertEqual((sample.state,sample.paper), ('需要处理',outcome))
        self.assertEqual(ds.status_from(ET.fromstring('<r/>')), ('',''))

    def test_queue_reporting(self):
        self.assertEqual(ds.decode_queue(0, 0, 0, ''), ds.QueueInfo(0))
        self.assertEqual(ds.decode_queue(1, 0, 3, '').state, '已暂停')
        self.assertEqual(ds.decode_queue(0, 0x400, 1, '').state, '脱机')
        self.assertEqual(ds.decode_queue(0x10,0,1,'').paper, '缺纸')
        self.assertEqual(ds.decode_queue(0x20,0,1,'').paper, '需要手动进纸')
        self.assertEqual(ds.decode_queue(0x800,0,1,'').paper, '出纸槽已满')
        self.assertEqual(ds.decode_queue(0x4000,0,1,'').paper, '')

    def test_address_scope(self):
        for value in ('localhost', '127.0.0.1', 'https://10.0.0.1', '0.0.0.0', '224.0.0.1',
                      '8.8.8.8', '::1', '192.168.0.3/ipp','172.32.0.1'):
            self.assertFalse(ds.local_ip(value))
        for value in ('10.0.0.8','192.168.5.15','172.31.1.9','169.254.4.2'):
            self.assertEqual(ds.local_ip(value),value)

    @patch('device_status.addresses', return_value=['192.168.1.2'])
    @patch('device_status.read_queue', return_value=ds.QueueInfo(0))
    def test_queue_not_proof_of_connectivity(self, *_):
        with patch.object(ds.http.client, 'HTTPConnection', side_effect=TimeoutError):
            missing = ds.collect('fixture', lambda _:True, lambda:None, lambda:False)
            self.assertFalse(missing.network)
            self.assertEqual(missing.queue.jobs, 0)
            self.assertEqual(missing.state, '')
            fixture=Pages()
            direct = ds.collect('fixture', lambda _:True, lambda:fixture.connect, lambda:False)
            self.assertEqual(direct.network,'WiFi Direct')
            self.assertTrue(direct.supplies)

    def test_bound_direct_sample(self):
        fixture=Pages()
        with patch.object(app, '_control_route', Mock(index=None, source=None)), \
                patch.object(app,'DirectHTTPConnection',side_effect=lambda *_:fixture.connect()) as connect:
            self.assertIsNone(app.sample_direct_supplies())
            connect.assert_not_called()
            app._control_route.index=7
            self.assertEqual(app.sample_direct_supplies()['K'].percent,100)
            self.assertEqual(fixture.calls,['/DevMgmt/ConsumableConfigDyn.xml'])
            fixture.pages[fixture.calls[0]]=TimeoutError()
            self.assertIsNone(app.sample_direct_supplies())

    def test_dismiss_stops_follow_up_requests(self):
        fixture=Pages()
        fixture.sample(stop=lambda:len(fixture.calls)>=2)
        self.assertEqual(len(fixture.calls),2)
        stop=threading.Event()
        out=queue.Queue()
        read_once(lambda _:stop.set(),stop,out)
        self.assertTrue(out.empty())


if __name__ == '__main__':
    unittest.main()
