# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""V1.6.0 本机关联回归测试。所有 WLAN、网卡查询和网络请求均使用替身。"""
import contextlib
import ctypes as C
import queue
import subprocess
import unittest
from unittest.mock import Mock, patch

import HP_Printer_WiFi_V1_6_0 as app
from test_dhcp_repair import Clock, LINKED


VISIBLE = [(90, True, 0, 7, 4)]
IDLE = app.Connection(4)
TEMP_LINK = app.Connection(1, '', app.DIRECT_SSID, 1, app.WLAN_MODE_TEMPORARY)


class AssociationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(app,'DIRECT_PASSWORD', 'test-only-value'))
        self.clock = Clock()
        self.logs = []
        self.stages = []
        self.events = queue.Queue()
        self.iface = app.IFINFO()
        self.iface.description = 'Test Wi-Fi 6'
        self.wlan = Mock()
        self.wlan.notices.return_value = self.events
        self.wlan.current.return_value = IDLE
        self.wlan.reason_text.return_value = '模拟通知'
        self.wlan.scan_direct.side_effect = self.scan
        self.wlan.available_direct.return_value = VISIBLE * 3
        self.wlan.connect.side_effect = self.fail_profile
        self.wlan.connect_temporary_direct.side_effect = self.join_temp
        self.scan_times = []
        self.enterContext(patch.object(app, 'time', self.clock))
        self.enterContext(patch.object(app, 'interface_index', return_value=9))
        self.driver = self.enterContext(patch.object(app, 'run_dhcp_ps', return_value='6.40.60.210'))
        self.http = self.enterContext(patch.object(app, 'request', side_effect=AssertionError('HTTP before association')))

    def scan(self, iface):
        self.scan_times.append(self.clock.now)
        self.events.put((app.ACM_SCAN_COMPLETE, '', 0))

    def fail_profile(self, iface, profile, bss):
        self.events.put((app.ACM_CONNECTION_ATTEMPT_FAIL, profile, 0x00038002))
        self.events.put((app.ACM_CONNECTION_COMPLETE, profile, 0x0002800B))

    def join_temp(self, iface):
        self.wlan.current.return_value = TEMP_LINK

    def connect(self, allow=True):
        app.connect_direct(self.wlan, self.iface, self.logs.append, timeout=3,
                           progress=self.stages.append, allow_temp_profile=allow)

    def failed(self, allow=True):
        with self.assertRaises(app.DirectAssociationError) as cm:
            self.connect(allow)
        self.http.assert_not_called()
        return str(cm.exception)

    def test_reported_sequence_busy_then_temporary_success(self):
        def scan(iface):
            if self.wlan.scan_direct.call_count == 2:
                raise app.WLANError(170, 'busy')
            self.scan(iface)
        self.wlan.scan_direct.side_effect = scan
        self.connect()
        self.assertEqual(self.scan_times, [0, 4, 8])
        self.assertEqual([c.args[1] for c in self.wlan.connect.call_args_list],
                         [app.DIRECT_SSID, app.DIRECT_RETRY_PROFILE])
        self.wlan.ensure_direct_profile.assert_called_once_with(self.iface, app.DIRECT_RETRY_PROFILE)
        self.wlan.connect_temporary_direct.assert_called_once_with(self.iface)
        self.wlan.disconnect.assert_not_called()
        self.wlan.set_radio.assert_not_called()
        self.driver.assert_called_once()
        text = '\n'.join(self.logs)
        self.assertEqual(text.count('本机发现打印机直连'), 3)
        for value in ('0x00038002', '0x0002800B', '错误 170', 'Test Wi-Fi 6', '6.40.60.210', '第 3 次'):
            self.assertIn(value, text)
        self.assertFalse(app.DIRECT_PASSWORD in text or 'keyMaterial' in text)
        self.assertIn('正在用临时配置修复直连', self.stages)

    def test_normal_success_has_no_diagnostic_delay(self):
        self.wlan.connect.side_effect = lambda *_: setattr(self.wlan.current, 'return_value', LINKED)
        self.connect()
        self.assertEqual(self.clock.now, 0)
        self.driver.assert_not_called()
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_already_direct_skips_everything(self):
        self.wlan.current.return_value = LINKED
        self.connect()
        self.wlan.scan_direct.assert_not_called()
        self.wlan.connect.assert_not_called()
        self.driver.assert_not_called()

    def test_late_success_cancels_retry(self):
        self.wlan.current.side_effect = lambda _: LINKED if self.clock.now >= 1 else IDLE
        self.connect()
        self.wlan.connect.assert_called_once()
        self.wlan.ensure_direct_profile.assert_not_called()
        self.wlan.scan_direct.assert_called_once()

    def test_attempt_failure_alone_does_not_end_association(self):
        def start(_, profile, bss):
            self.events.put((app.ACM_CONNECTION_ATTEMPT_FAIL, profile, 0x38002))
            self.wlan.current.side_effect = lambda _: LINKED if self.clock.now >= 1 else app.Connection(5)
        self.wlan.connect.side_effect = start
        self.connect()
        self.driver.assert_not_called()
        self.wlan.connect.assert_called_once()

    def test_unstable_adapter_stops_after_bounded_wait(self):
        self.wlan.connect.side_effect = lambda *_: setattr(self.wlan.current, 'return_value', app.Connection(5))
        self.assertIn('已尝试 1 次', self.failed())
        self.assertEqual(self.clock.now, 11)
        self.wlan.connect.assert_called_once()

    def test_changed_network_cancels_retry(self):
        self.wlan.current.side_effect = lambda _: app.Connection(1, 'new', 'new') if self.clock.now else IDLE
        self.failed()
        self.wlan.connect.assert_called_once()
        self.wlan.disconnect.assert_not_called()

    def test_opt_out_skips_extra_scan_and_connection(self):
        self.assertIn('已尝试 2 次', self.failed(False))
        self.assertEqual(self.scan_times, [0, 2])
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_other_reason_on_second_attempt_no_extra_retry(self):
        def fail(iface, profile, bss):
            if profile == app.DIRECT_SSID:
                self.fail_profile(iface, profile, bss)
            else:
                self.events.put((app.ACM_CONNECTION_COMPLETE, profile, 0x12345))
                self.fail_profile(iface, app.DIRECT_SSID, bss)
        self.wlan.connect.side_effect = fail
        self.assertIn('0x00012345', self.failed())
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_incompatible_or_missing_target_rejects_extra_attempt(self):
        for rows, hint in [([], '未发现'), ([(80, False, 1, 7, 4)], '不可连接'),
                           ([(88, True, 0, 1, 0)], '兼容性')]:
            with self.subTest(rows=rows):
                self.wlan.available_direct.side_effect = [VISIBLE, VISIBLE, rows]
                self.assertIn(hint, self.failed())
                self.wlan.connect_temporary_direct.assert_not_called()

    def test_scan_failure_does_not_use_cached_results_for_extra_retry(self):
        def scan(iface):
            if self.wlan.scan_direct.call_count == 3:
                self.events.put((app.ACM_SCAN_FAIL, '', 0))
            else:
                self.scan(iface)
        self.wlan.scan_direct.side_effect = scan
        self.failed()
        self.assertEqual(self.wlan.available_direct.call_count, 2)
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_polling_only_timeout(self):
        self.wlan.notices.side_effect = app.WLANError(5, 'no events')
        self.wlan.connect.side_effect = None
        self.assertIn('已尝试 2 次', self.failed())
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_access_denied_stops_immediately(self):
        self.wlan.connect.side_effect = app.WLANError(5, 'denied')
        with self.assertRaises(app.LocalWiFiError):
            self.connect()
        self.wlan.connect.assert_called_once()
        self.wlan.connect_temporary_direct.assert_not_called()

    def test_driver_timeout_nonfatal(self):
        self.driver.side_effect = subprocess.TimeoutExpired('powershell', 4)
        self.connect()
        self.assertTrue(any('驱动版本 未确认' in line for line in self.logs))

    def test_driver_query_read_only_and_sanitized(self):
        self.driver.return_value = 'unexpected\noutput'
        self.connect()
        script = self.driver.call_args.args[0]
        for value in ('InterfaceGuid', '$idx = 9', 'DriverVersion', 'Get-NetAdapter'):
            self.assertIn(value, script)
        self.assertNotIn('unexpected', '\n'.join(self.logs))
        self.assertFalse(any(k in script for k in ['Set-', 'Restart-', 'Disable-', 'Enable-', 'netsh']))

    def test_temporary_failure_restores_original_before_feedback(self):
        self.wlan.connect_temporary_direct.side_effect = lambda i: self.fail_profile(i, app.DIRECT_TEMP_PROFILE, 1)
        with patch.object(app, 'WLAN', return_value=contextlib.nullcontext(self.wlan)), \
             patch.object(app, 'select_control_interface', return_value=(self.iface, IDLE)), \
             patch.object(app, 'get_radio', return_value=[(0, 1, 1)]), \
             patch.object(app, 'wait_control') as wait, patch.object(app, 'restore_local') as restore:
            with self.assertRaises(app.DirectAssociationError) as cm:
                with app.control_session(True, self.logs.append, Mock(), allow_dhcp=True):
                    self.fail('Unexpected control session')
            restore.assert_called_once_with(self.wlan, self.iface, IDLE, self.logs.append)
            wait.assert_not_called()
        self.http.assert_not_called()
        self.wlan.connect_temporary_direct.assert_called_once()
        for value in ('0x00038002', '0x0002800B', '已尝试 3 次', '尚未进入 DHCP', '尚未发送'):
            self.assertIn(value, str(cm.exception))

    def test_manual_mode_never_uses_wlan(self):
        with patch.object(app, 'WLAN') as api, patch.object(app, 'wait_control', return_value='ok'):
            with app.control_session(False, self.logs.append, Mock()) as (root, _):
                self.assertEqual(root, 'ok')
            api.assert_not_called()

    def test_temporary_wlan_parameters(self):
        native = object.__new__(app.WLAN)
        native.lib = Mock()
        native.h = None
        def check(_, guid, param, reserved):
            p = C.cast(param, C.POINTER(app.CONNPARAMS)).contents
            self.assertEqual((p.mode, p.bss, p.flags), (1, 1, 0))
            self.assertTrue(p.profile == app.direct_profile_xml(app.DIRECT_TEMP_PROFILE))
            return 0
        native.lib.WlanConnect.side_effect = check
        native.connect_temporary_direct(self.iface)
        native.lib.WlanConnect.assert_called_once()
        native.lib.WlanSetProfile.assert_not_called()
        self.assertEqual(native._temporary_direct_guid, bytes(self.iface.guid))

    def test_dhcp_reconnection_uses_same_temporary_mode(self):
        self.wlan._temporary_direct_guid = bytes(self.iface.guid)
        self.wlan.current.return_value = TEMP_LINK
        self.wlan.disconnect.side_effect = lambda _: setattr(self.wlan.current, 'return_value', IDLE)
        app.reconnect_direct_for_dhcp(self.wlan, self.iface, 9, self.logs.append, Mock())
        self.wlan.connect_temporary_direct.assert_called_once()
        self.wlan.connect.assert_not_called()

    def test_unowned_temporary_connection_is_not_disconnected(self):
        self.wlan.current.return_value = TEMP_LINK
        with self.assertRaises(RuntimeError):
            app.reconnect_direct_for_dhcp(self.wlan, self.iface, 9, self.logs.append, Mock())
        self.wlan.disconnect.assert_not_called()

    def test_busy_and_transition_reset_stability_timer(self):
        self.wlan.current.side_effect = [IDLE, app.WLANError(170, 'busy'), app.Connection(5),
                                         app.WLANError(5023, 'transition')] + [IDLE] * 5
        ready = app.wait_association_ready(self.wlan, self.iface, self.logs.append, None, 2)
        self.assertEqual(ready, IDLE)
        self.assertEqual(self.clock.now, 4)

    @unittest.skipUnless(hasattr(C, 'WINFUNCTYPE'), 'Windows Native WiFi 回调')
    def test_temporary_notification_blank_profile_filters_other_interfaces_and_ssids(self):
        native = object.__new__(app.WLAN)
        native.lib = Mock()
        native.lib.WlanRegisterNotification.return_value = 0
        native.h = None
        events = native.notices(self.iface)
        row = app.WLAN_CONNECTION_NOTICE(mode=1, reason=0x2800B)
        data = app.WLAN_NOTIFICATION_DATA(app.WLAN_NOTIFICATION_SOURCE_ACM,
                   app.ACM_CONNECTION_COMPLETE, self.iface.guid, C.sizeof(row), C.addressof(row))
        for ssid, guid in [('other', 0), (app.DIRECT_SSID, 1), (app.DIRECT_SSID, 0)]:
            data.guid.data1 = guid
            row.ssid.length = len(ssid)
            row.ssid.data[:len(ssid)] = ssid.encode()
            native._notice_cb(C.pointer(data), None)
        self.assertEqual(events.get_nowait(), (app.ACM_CONNECTION_COMPLETE, app.DIRECT_TEMP_PROFILE, 0x2800B))
        self.assertTrue(events.empty())

    def test_temporary_success_checks_control_then_restores_network(self):
        order = []
        with patch.object(app, 'WLAN', return_value=contextlib.nullcontext(self.wlan)), \
             patch.object(app, 'select_control_interface', return_value=(self.iface, IDLE)), \
             patch.object(app, 'get_radio', return_value=[(0, 1, 1)]), \
             patch.object(app, 'direct_route', return_value=contextlib.nullcontext(9)), \
             patch.object(app, 'wait_control', side_effect=lambda *a, **k: order.append('verify')), \
             patch.object(app, 'restore_local', side_effect=lambda *a: order.append('restore')):
            with app.control_session(True, self.logs.append, Mock(), report_release=order.append):
                self.assertEqual(self.wlan.current(self.iface), TEMP_LINK)
                order.append('work')
        self.assertEqual(order, ['verify', 'work', 'restore', 'released'])

    def test_nonprinter_temporary_network_not_replaced(self):
        original = app.Connection(1, 'other', 'other', 1, app.WLAN_MODE_TEMPORARY)
        with patch.object(app, 'WLAN', return_value=contextlib.nullcontext(self.wlan)), \
             patch.object(app, 'select_control_interface', return_value=(self.iface, original)):
            with self.assertRaisesRegex(RuntimeError, '不能保证恢复'):
                with app.control_session(True, self.logs.append, Mock()):
                    self.fail('Unexpected control session')
        self.wlan.connect.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
