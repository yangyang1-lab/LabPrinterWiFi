# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""V1.5.1 离线模拟测试，不连接打印机、不修改任何真实网卡。"""
import contextlib
import ctypes
import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import HP_Printer_WiFi_V1_5_1 as app


GOOD = [{'ip': '192.168.88.14', 'prefix': 24, 'state': 'Preferred'}]
APIPA = [{'ip': '169.254.10.33', 'prefix': 16, 'state': 'Preferred'}]
LINKED = app.Connection(1, app.DIRECT_SSID, app.DIRECT_SSID, 1)


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class PollTests(unittest.TestCase):
    def run_poll(self, ip, allow=True, renew=(True, '续租结果'), get=None,
                 reconnect_error=None, link=LINKED, index=9, manual=False, dhcp=('enabled', 'WLAN'), dhcp_error=None, temporary_dhcp=None):
        clock = Clock()
        logs = []
        wlan = Mock()
        wlan.current.return_value = link
        root = object()
        mark = Mock()
        ip_func = Mock(side_effect=lambda *a, **k: ip(clock.now))
        renew_fn = Mock(return_value=renew)
        dhcp_fn = Mock(return_value=dhcp, side_effect=dhcp_error)
        stages=[]
        reconnect = Mock(side_effect=reconnect_error)
        http = Mock(side_effect=get, return_value=root)
        err = None
        result = None
        with patch.object(app, 'time', clock), patch.object(app, 'read_direct_ipv4', ip_func), \
                patch.object(app, 'read_direct_dhcp', dhcp_fn), \
                patch.object(app, 'renew_direct_dhcp', renew_fn), \
                patch.object(app, 'reconnect_direct_for_dhcp', reconnect), \
                patch.object(app, 'read_printer', http):
            try:
                if manual:
                    result = app.wait_control(logs.append, timeout=25, progress=stages.append)
                else:
                    result = app.wait_control(logs.append, wlan=wlan, iface=object(), index=index,
                                              mark_reconnect=mark if allow else None, progress=stages.append, temporary_dhcp=temporary_dhcp)
            except (app.ControlChannelError, RuntimeError) as e:
                err = e
            finally:
                app._control_route.source = None
        return SimpleNamespace(result=result, root=root, err=err, logs=logs, renew=renew_fn,
                               reconnect=reconnect, http=http, clock=clock, dhcp=dhcp_fn, stages=stages)

    def test_healthy(self):
        t = self.run_poll(lambda _: GOOD)
        self.assertIs(t.result, t.root)
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_normal_dhcp_delay(self):
        t = self.run_poll(lambda now: GOOD if now >= 9 else [])
        self.assertIs(t.result, t.root)
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_apipa_renewal_success(self):
        t = self.run_poll(lambda now: GOOD if now >= 30 else APIPA)
        self.assertIs(t.result, t.root)
        t.renew.assert_called_once()
        t.reconnect.assert_not_called()
        self.assertTrue(any('APIPA' in x for x in t.logs))

    def test_renewal_failed_then_reconnect_success(self):
        t = self.run_poll(lambda now: GOOD if now >= 54 else APIPA,
                          renew=(True, 'Windows 拒绝续租'))
        self.assertIs(t.result, t.root)
        t.renew.assert_called_once()
        t.reconnect.assert_called_once()

    def test_no_ip_persistently(self):
        t = self.run_poll(lambda _: [])
        self.assertIsInstance(t.err, app.ControlChannelError)
        t.renew.assert_called_once()
        t.reconnect.assert_called_once()
        t.http.assert_not_called()
        self.assertLessEqual(t.clock.now, app.DHCP_REPAIR_LIMIT)
        self.assertIn('未发送打印机 WiFi 切换指令', str(t.err))

    def test_static_configuration(self):
        t = self.run_poll(lambda _: APIPA, renew=(False, '所选 WLAN 未启用 DHCP'))
        t.renew.assert_called_once()
        t.reconnect.assert_not_called()
        t.http.assert_not_called()
        self.assertIn('未启用 DHCP', str(t.err))

    def test_reconnect_failure(self):
        t = self.run_poll(lambda _: APIPA, reconnect_error=RuntimeError('模拟重连失败'))
        self.assertIsInstance(t.err, app.ControlChannelError)
        self.assertIn('无线重连未成功', str(t.err))
        t.reconnect.assert_called_once()
        t.http.assert_not_called()

    def test_http_failure_with_good_ip(self):
        t = self.run_poll(lambda _: GOOD, get=OSError('HTTP 不可达'))
        self.assertIn('HTTP 通信失败', str(t.err))
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_identity_mismatch_never_repaired(self):
        t = self.run_poll(lambda _: GOOD, get=RuntimeError('设备身份与本实验室打印机不一致'))
        self.assertIn('设备身份', str(t.err))
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_disconnected_no_renew(self):
        t = self.run_poll(lambda _: APIPA, link=app.Connection(4))
        self.assertIn('尚未保持', str(t.err))
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()
        t.http.assert_not_called()

    def test_no_index(self):
        t = self.run_poll(lambda _: APIPA, index=None)
        self.assertIs(t.result, t.root)
        t.renew.assert_not_called()

    def test_repair_disabled(self):
        t = self.run_poll(lambda _: APIPA, allow=False)
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()
        t.http.assert_not_called()

    def test_manual_mode(self):
        t = self.run_poll(lambda _: APIPA, manual=True)
        self.assertIs(t.result, t.root)
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_ip_query_unavailable(self):
        def fail(_):
            raise OSError('模拟查询失败')
        t = self.run_poll(fail)
        self.assertIs(t.result, t.root)
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()


    def test_16_second_dhcp_does_not_trigger_repair(self):
        t = self.run_poll(lambda now: GOOD if now >= 16 else APIPA)
        self.assertIs(t.result, t.root)
        t.dhcp.assert_not_called()
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()

    def test_confirmed_dhcp_disabled_returns_guidance_early(self):
        t = self.run_poll(lambda _: APIPA, dhcp=('disabled', 'Wi-Fi 2'))
        self.assertIsInstance(t.err, app.DHCPConfigurationError)
        t.dhcp.assert_called_once()
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()
        t.http.assert_not_called()
        self.assertIn('Wi-Fi 2（接口 9）', str(t.err))
        self.assertIn('ncpa.cpl', str(t.err))
        self.assertIn('自动获得 IP 地址', str(t.err))
        self.assertLess(t.clock.now, app.CONTROL_TIMEOUT)
        feedback=app.completion_feedback('dhcp_error',str(t.err))
        self.assertEqual(feedback.severity,'warning')
        self.assertIn('自动获取 IP',feedback.title)

    def test_valid_ip_appears_during_dhcp_check(self):
        count=0
        def ip(now):
            nonlocal count
            if now >= 24:
                count += 1
            return GOOD if count>=2 else APIPA
        t=self.run_poll(ip,dhcp=('disabled','WLAN'))
        t.dhcp.assert_called_once()
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()
        self.assertIs(t.result,t.root)

    def test_unknown_dhcp_probe_keeps_verified_renewal(self):
        t=self.run_poll(lambda now: GOOD if now>=30 else APIPA,
                        dhcp_error=OSError('DHCP query unavailable'))
        self.assertIs(t.result,t.root)
        t.dhcp.assert_called_once()
        t.renew.assert_called_once()
        t.reconnect.assert_not_called()

    def test_ip_read_timeout_keeps_last_confirmed_address(self):
        def ip(now):
            if now>=3:
                raise subprocess.TimeoutExpired('PowerShell',6)
            return APIPA
        t=self.run_poll(ip,get=OSError('HTTP unavailable'))
        self.assertIn('169.254.10.33',str(t.err))
        self.assertIn('最后一次 IPv4 状态读取未确认',str(t.err))
        t.renew.assert_not_called()

    def test_status_progress_reports_get_retries(self):
        t=self.run_poll(lambda _: GOOD,get=[TimeoutError(),ConnectionResetError(),object()])
        self.assertIsNone(t.err)
        self.assertTrue(any('等待重试' in m for m in t.stages))
        t.renew.assert_not_called()

    def test_manual_no_dhcp_probe(self):
        t=self.run_poll(lambda _: APIPA,manual=True)
        t.dhcp.assert_not_called()
        t.renew.assert_not_called()
        t.reconnect.assert_not_called()


    def test_opt_in_disabled_dhcp_enables_only_once(self):
        temp=Mock()
        temp.enable.return_value=None
        t=self.run_poll(lambda now: GOOD if temp.enable.called else APIPA,
                        dhcp=('disabled','WLAN'),temporary_dhcp=temp)
        self.assertIs(t.result,t.root)
        temp.enable.assert_called_once()
        t.renew.assert_not_called()
        self.assertTrue(any('临时开启 DHCP' in m for m in t.stages))

    def test_opt_in_permission_failure_stops_before_http(self):
        temp=Mock()
        temp.enable.side_effect=RuntimeError('需要管理员权限')
        t=self.run_poll(lambda _: APIPA,dhcp=('disabled','WLAN'),temporary_dhcp=temp)
        self.assertIsInstance(t.err,app.DHCPConfigurationError)
        self.assertIn('管理员权限',str(t.err))
        t.http.assert_not_called()
        t.renew.assert_not_called()

    def test_no_repeat_enable_if_still_disabled(self):
        temp=Mock()
        t=self.run_poll(lambda _: APIPA,dhcp=('disabled','WLAN'),temporary_dhcp=temp)
        temp.enable.assert_called_once()
        self.assertIsInstance(t.err,app.DHCPConfigurationError)

    def test_healthy_ip_never_enables_dhcp(self):
        temp=Mock()
        t=self.run_poll(lambda _: GOOD,dhcp=('disabled','WLAN'),temporary_dhcp=temp)
        self.assertIs(t.result,t.root)
        temp.enable.assert_not_called()

    def test_off_subnet_static_after_failed_get(self):
        temp=Mock()
        off=[{'ip':'192.168.50.40','prefix':24,'state':'Preferred'}]
        def get(*_):
            if not temp.enable.called:
                raise TimeoutError()
            return 'ok'
        t=self.run_poll(lambda _: GOOD if temp.enable.called else off,
                        dhcp=('disabled','WLAN'),temporary_dhcp=temp,get=get)
        self.assertEqual(t.result,'ok')
        temp.enable.assert_called_once()
        self.assertGreaterEqual(t.clock.now,app.DHCP_GRACE)

    def test_off_subnet_reachable_is_never_modified(self):
        temp=Mock()
        off=[{'ip':'192.168.50.40','prefix':24,'state':'Preferred'}]
        t=self.run_poll(lambda _:off,dhcp=('disabled','WLAN'),temporary_dhcp=temp)
        self.assertIs(t.result,t.root)
        temp.enable.assert_not_called()


class RepairActionTests(unittest.TestCase):
    def setUp(self):
        self.wlan = Mock()
        self.wlan.current.return_value = LINKED
        self.iface = SimpleNamespace(guid=app.GUID(1,2,3,(ctypes.c_ubyte*8)(*range(8))))

    def run_renew(self, payload=None, failure=None, idx=9):
        with patch.object(app, 'interface_index', return_value=idx), \
             patch.object(app.subprocess, 'run') as run:
            if failure:
                run.side_effect = failure
            else:
                run.return_value = SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode())
            result = app.renew_direct_dhcp(self.wlan,self.iface,9,lambda _: None)
            return result, run

    def test_targeted_renew(self):
        result, run = self.run_renew({'state':'renew','code':0})
        self.assertTrue(result[0])
        args = run.call_args.args[0]
        script = args[-1]
        self.assertIn('InterfaceIndex = 9', script)
        self.assertIn('00000001-0002-0003-0001-020304050607', script)
        self.assertIn('RenewDHCPLease', script)
        self.assertNotIn('RenewDHCPLeaseAll', script)
        self.assertNotIn('ReleaseDHCPLease', script)
        self.assertNotIn('EnableDHCP', script)
        self.assertNotIn('EnableStatic', script)

    def test_static_and_mismatch(self):
        for state in ('static','mismatch'):
            result, _ = self.run_renew({'state':state})
            self.assertFalse(result[0])

    def test_changed_index(self):
        result, run = self.run_renew(idx=10)
        self.assertFalse(result[0])
        run.assert_not_called()

    def test_renew_timeout_allows_wlan_reconnect(self):
        result, _ = self.run_renew(failure=subprocess.TimeoutExpired('powershell',20))
        self.assertTrue(result[0])

    def test_reconnect_same_interface_same_profile(self):
        clock=Clock(); events=[]
        self.wlan.disconnect.side_effect=lambda _: (events.append('disconnect'),
                                  setattr(self.wlan.current,'return_value',app.Connection(4)))
        self.wlan.connect.side_effect=lambda *a: (events.append('connect'),
                                     setattr(self.wlan.current,'return_value',LINKED))
        with patch.object(app,'interface_index',return_value=9), patch.object(app,'time',clock):
            app.reconnect_direct_for_dhcp(self.wlan,self.iface,9,lambda _:None,lambda:events.append('mark'))
        self.assertEqual(events,['mark','disconnect','connect'])
        self.wlan.connect.assert_called_once_with(self.iface,LINKED.profile,1)
        self.wlan.set_radio.assert_not_called()

    def test_reconnect_not_when_link_changed(self):
        self.wlan.current.return_value = app.Connection(1,'other','other')
        mark=Mock()
        with patch.object(app,'interface_index',return_value=9):
            with self.assertRaises(RuntimeError):
                app.reconnect_direct_for_dhcp(self.wlan,self.iface,9,lambda _:None,mark)
        mark.assert_not_called()
        self.wlan.disconnect.assert_not_called()


    def test_dhcp_read_only_targeted(self):
        payload={'index':9,'alias':'Wi-Fi','dhcp':'Disabled'}
        with patch.object(app.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode())) as run:
            self.assertEqual(app.read_direct_dhcp(9),('disabled','Wi-Fi'))
            script=run.call_args.args[0][-1]
            self.assertIn('Get-NetIPInterface -InterfaceIndex 9 -AddressFamily IPv4',script)
            for command in ('Set-NetIPInterface','EnableDHCP','RenewDHCPLease','Remove-NetIPAddress'):
                self.assertNotIn(command,script)

    def test_dhcp_read_rejects_wrong_index(self):
        payload={'index':10,'alias':'Ethernet','dhcp':'Disabled'}
        with patch.object(app.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode())):
            with self.assertRaises(ValueError):
                app.read_direct_dhcp(9)

    def test_scan_busy_one_retry_then_visible(self):
        self.wlan.scan_direct.side_effect=[app.WLANError(170,'busy'),None]
        self.wlan.available_direct.return_value=[(90,True,0,7,4)]
        clock=Clock(); logs=[]; stages=[]
        with patch.object(app,'time',clock):
            result=app.preflight_direct(self.wlan,self.iface,None,logs.append,stages.append)
        self.assertEqual(result,'visible')
        self.assertEqual(self.wlan.scan_direct.call_count,2)
        self.assertGreaterEqual(clock.now,2)
        self.assertTrue(any('暂忙' in m for m in stages))

    def test_scan_busy_twice_then_continue(self):
        self.wlan.scan_direct.side_effect=app.WLANError(170,'busy')
        clock=Clock()
        with patch.object(app,'time',clock):
            result=app.preflight_direct(self.wlan,self.iface,None,lambda _:None)
        self.assertEqual(result,'unknown')
        self.assertEqual(self.wlan.scan_direct.call_count,2)
        self.wlan.available_direct.assert_not_called()

    def test_scan_other_error_no_retry(self):
        self.wlan.scan_direct.side_effect=app.WLANError(5,'denied')
        with patch.object(app,'time',Clock()):
            result=app.preflight_direct(self.wlan,self.iface,None,lambda _:None)
        self.assertEqual(result,'unknown')
        self.wlan.scan_direct.assert_called_once()


class SessionTests(unittest.TestCase):
    def session_case(self, original, repair, fail=False):
        wlan = Mock()
        events = []
        iface = object()
        @contextlib.contextmanager
        def route(*a):
            yield 9
        def wait(*a, **k):
            if repair:
                k['mark_reconnect']()
            if fail:
                raise app.ControlChannelError('模拟失败')
            return object()
        with patch.object(app,'WLAN',return_value=contextlib.nullcontext(wlan)), \
             patch.object(app,'select_control_interface',return_value=(iface,original)), \
             patch.object(app,'get_radio',return_value=[]), patch.object(app,'radio_kind',return_value='on'), \
             patch.object(app,'ensure_direct_profile'), patch.object(app,'connect_direct') as connect, \
             patch.object(app,'direct_route',route), patch.object(app,'wait_control',side_effect=wait), \
             patch.object(app,'restore_local') as restore:
            try:
                with app.control_session(True,lambda _:None,lambda _:None,report_release=events.append):
                    pass
            except app.ControlChannelError:
                self.assertTrue(fail)
            return restore,connect,events

    def test_temporary_connection_restored(self):
        original = app.Connection(1,'other','other')
        restore, connect, events = self.session_case(original,True,True)
        restore.assert_called_once()
        connect.assert_called_once()
        self.assertEqual(events,['released'])

    def test_original_direct_kept_after_repair(self):
        restore, connect, events = self.session_case(LINKED,True,True)
        restore.assert_called_once()
        connect.assert_not_called()
        self.assertEqual(events,['kept'])

    def test_original_direct_no_unnecessary_restore(self):
        restore, connect, events = self.session_case(LINKED,False)
        restore.assert_not_called()
        connect.assert_not_called()
        self.assertEqual(events,['kept'])

    def test_radio_initialization_wait_and_restore(self):
        wlan=Mock(); clock=Clock()
        original=app.Connection(4)
        iface=object(); stages=[]
        @contextlib.contextmanager
        def route(*_):
            yield 9
        with patch.object(app,'time',clock), \
             patch.object(app,'WLAN',return_value=contextlib.nullcontext(wlan)), \
             patch.object(app,'select_control_interface',return_value=(iface,original)), \
             patch.object(app,'get_radio',return_value=[(0,app.RADIO_OFF,app.RADIO_ON)]), \
             patch.object(app,'radio_kind',return_value='software_off'), \
             patch.object(app,'wait_radio'),patch.object(app,'wait_local'), \
             patch.object(app,'ensure_direct_profile'),patch.object(app,'connect_direct'), \
             patch.object(app,'direct_route',route),patch.object(app,'wait_control',return_value=object()), \
             patch.object(app,'restore_radio') as restore:
            with app.control_session(True,lambda _:None,lambda _:None,allow_radio=True,progress=stages.append):
                pass
        self.assertGreaterEqual(clock.now,1.5)
        self.assertIn('等待无线网卡初始化',stages)
        self.assertIn('正在恢复本机操作前的 WiFi 状态',stages)
        restore.assert_called_once()


class ProgressAndSwitchTests(unittest.TestCase):
    def test_elapsed_ui_during_work(self):
        screen=SimpleNamespace(busy=True,operation_started=1,operation_stage='initial',
                               operation_elapsed=-1,result_text=Mock(),schedule_layout=Mock())
        clock=Clock(); clock.now=6.5
        with patch.object(app,'time',clock):
            app.App.update_operation_progress(screen,'正在等待 IP')
            screen.result_text.set.assert_called_once_with('正在等待 IP · 已用时 5 秒')
            app.App.update_operation_progress(screen)
            self.assertEqual(screen.result_text.set.call_count,1)
            clock.now=7.2
            app.App.update_operation_progress(screen)
            screen.result_text.set.assert_called_with('正在等待 IP · 已用时 6 秒')
            screen.busy=False
            app.App.update_operation_progress(screen,'不应覆盖完成状态')
            self.assertEqual(screen.result_text.set.call_count,2)

    def test_switch_retries_only_get_and_reports_progress(self):
        def row(ssid,connected):
            return {'ssid':ssid,'connected':'true' if connected else 'false',
                    'bssid':'02:00:00:00:00:05' if connected else '02:00:00:00:00:01'}
        before=[row('old',True)]; pending=[row('new',False)]; done=[row('new',True)]
        stages=[]; clock=Clock()
        old_idx=getattr(app._control_route,'index',None)
        app._control_route.index=None
        try:
            with patch.object(app,'time',clock), \
                 patch.object(app,'read_printer',side_effect=[before,pending,TimeoutError(),ConnectionResetError(),done]), \
                 patch.object(app,'infrastructure_rows',side_effect=lambda r:r), \
                 patch.object(app,'request',return_value=(200,b'')) as request:
                result=app.perform_switch('new','WPA2',b'example',lambda _:None,lambda _:None,stages.append)
        finally:
            app._control_route.index=old_idx
        self.assertEqual(result,'connected')
        request.assert_called_once_with('PUT',app.ACTIVE,b'example')
        self.assertTrue(any('只读重试' in m for m in stages))

    def test_switch_put_response_lost_never_repeats(self):
        before=[{'ssid':'old','connected':'true','bssid':'02:00:00:00:00:05'}]
        done=[{'ssid':'new','connected':'true','bssid':'02:00:00:00:00:05'}]
        with patch.object(app,'time',Clock()), \
             patch.object(app,'read_printer',side_effect=[before,done]), \
             patch.object(app,'infrastructure_rows',side_effect=lambda r:r), \
             patch.object(app,'request',side_effect=TimeoutError()) as request:
            result=app.perform_switch('new','WPA2',b'example',lambda _:None,lambda _:None)
        self.assertEqual(result,'uncertain')
        request.assert_called_once_with('PUT',app.ACTIVE,b'example')



class TemporaryDHCPTests(unittest.TestCase):
    def setUp(self):
        import copy
        import tempfile
        from pathlib import Path
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path=Path(self.folder.name)/'dhcp_pending.json'
        self.wlan=Mock(); self.wlan.current.return_value=LINKED
        self.iface=object()
        self.guid='00000001-0002-0003-0001-020304050607'
        self.addr={'ip':'192.168.50.40','prefix':24,'origin':'manual','suffix':'manual','skip':False}
        self.route={'prefix':'0.0.0.0/0','hop':'192.168.50.1','metric':10,'protocol':'netmgmt'}
        store={'dhcp':'disabled','autoMetric':'enabled','metric':None,
               'ips':[self.addr],'routes':[self.route]}
        self.original={'index':9,'guid':self.guid,'alias':'WLAN','active':copy.deepcopy(store),
                       'persistent':copy.deepcopy(store),'dns':['1.1.1.1']}
        self.enabled=copy.deepcopy(self.original)
        self.enabled['active']['dhcp']='enabled'
        self.enabled['active']['ips']=[{'ip':'192.168.88.103','prefix':24,'origin':'dhcp','suffix':'dhcp','skip':False}]
        self.enabled['active']['routes']=[]
        self.copy=copy.deepcopy

    @contextlib.contextmanager
    def mocked_actions(self, snapshots, admin=True, command_error=None):
        with patch.object(app,'is_windows_admin',return_value=admin), \
             patch.object(app,'pending_dhcp_backup',return_value=self.path), \
             patch.object(app,'interface_index',return_value=9), \
             patch.object(app,'wlan_guid_text',return_value=self.guid), \
             patch.object(app,'read_temporary_dhcp_config',side_effect=snapshots) as read, \
             patch.object(app,'temporary_dhcp_command',side_effect=command_error) as command:
            yield read,command

    def test_snapshot_read_only_preserves_scope(self):
        payload=self.copy(self.original)
        for store in ('active','persistent'):
            payload[store]['autoMetric']='Enabled'
            payload[store]['metric']=10
            payload[store]['dhcp']='Disabled'
        with patch.object(app,'run_dhcp_ps',return_value=json.dumps(payload)) as run:
            observed=app.read_temporary_dhcp_config(9,self.guid)
        self.assertEqual(observed,self.original)
        script=run.call_args.args[0]
        self.assertIn('Get-NetIPInterface -InterfaceIndex $idx',script)
        self.assertIn('Get-NetIPAddress -InterfaceIndex $idx',script)
        self.assertIn('Get-NetRoute -InterfaceIndex $idx',script)
        self.assertNotIn('Set-NetIPInterface',script)
        self.assertNotIn('Remove-NetIPAddress',script)
        self.assertIn('PersistentStore',script)

    def test_unknown_dhcp_no_temporary_write(self):
        temp=Mock()
        # Unknown status cannot trigger the opt-in write.
        t=PollTests().run_poll(lambda now: GOOD if now>=30 else APIPA,
                               dhcp=('unknown',''),temporary_dhcp=temp)
        self.assertIs(t.result,t.root)
        temp.enable.assert_not_called()
        t.renew.assert_called_once()

    def test_simple_restore_plan(self):
        plan=app.static_dhcp_restore_plan(self.original)
        self.assertEqual(plan['address'],self.addr)
        self.assertEqual(plan['gateway'],self.route)

    def test_no_manual_ip_apipa_is_volatile(self):
        config=self.copy(self.original)
        config['active']['ips']=[{'ip':'169.254.10.20','prefix':16,'origin':'wellknown','suffix':'link','skip':False}]
        config['persistent']['ips']=[]
        config['active']['routes']=config['persistent']['routes']=[]
        plan=app.static_dhcp_restore_plan(config)
        self.assertIsNone(plan['address'])
        self.assertIsNone(plan['gateway'])
        changed=self.copy(config)
        changed['active']['ips'][0]['ip']='169.254.10.21'
        self.assertTrue(app.verify_original_dhcp_config(config,changed,plan))

    def test_complex_multiple_addresses_rejected(self):
        config=self.copy(self.original)
        x=self.copy(self.addr);x['ip']='192.168.50.41'
        config['active']['ips'].append(x)
        config['persistent']['ips'].append(x)
        with self.assertRaises(RuntimeError):
            app.static_dhcp_restore_plan(config)

    def test_custom_routes_rejected(self):
        config=self.copy(self.original)
        route={'prefix':'10.0.0.0/8','hop':'192.168.50.1','metric':10,'protocol':'netmgmt'}
        config['active']['routes'].append(route)
        config['persistent']['routes'].append(route)
        with self.assertRaises(RuntimeError):
            app.static_dhcp_restore_plan(config)

    def test_active_persistent_mismatch_rejected(self):
        config=self.copy(self.original)
        config['persistent']['ips'][0]['ip']='192.168.50.41'
        with self.assertRaises(RuntimeError):
            app.static_dhcp_restore_plan(config)

    def test_nonadmin_uac_only_for_required_change(self):
        temp=app.TemporaryDHCP()
        helper=Mock()
        def start(original,plan,recheck,log):
            self.assertTrue(self.path.exists())
            recheck()
        helper.start.side_effect=start
        with self.mocked_actions([self.original,self.original,self.original,self.enabled,self.original],admin=False) as (read,command), \
             patch.object(app,'UacDhcpSession',return_value=helper):
            temp.enable(self.wlan,self.iface,9,lambda _:None)
            temp.restore(lambda _:None)
            command.assert_not_called()
        helper.start.assert_called_once()
        helper.finish.assert_called_once()
        self.assertFalse(self.path.exists())

    def test_uac_cancel_no_write_and_clean_record(self):
        temp=app.TemporaryDHCP()
        helper=Mock()
        helper.start.side_effect=RuntimeError('用户取消了 Windows 管理员权限申请，未修改 DHCP。')
        with self.mocked_actions([self.original,self.original,self.original],admin=False) as (_,command), \
             patch.object(app,'UacDhcpSession',return_value=helper):
            with self.assertRaisesRegex(RuntimeError,'取消'):
                temp.enable(self.wlan,self.iface,9,lambda _:None)
            temp.restore(lambda _:None)
            command.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_uac_helper_restore_failure_retains_backup(self):
        temp=app.TemporaryDHCP()
        helper=Mock()
        helper.finish.side_effect=RuntimeError('恢复未确认')
        with self.mocked_actions([self.original,self.original,self.enabled,self.enabled],admin=False) as (_,command), \
             patch.object(app,'UacDhcpSession',return_value=helper):
            temp.enable(self.wlan,self.iface,9,lambda _:None)
            with self.assertRaisesRegex(RuntimeError,'未核实'):
                temp.restore(lambda _:None)
            command.assert_not_called()
        self.assertTrue(self.path.exists())

    def test_uac_script_fixed_scope_and_length(self):
        import base64
        script=app.elevated_dhcp_script(self.original,app.static_dhcp_restore_plan(self.original),12345,b'x'*32)
        self.assertLess(len(base64.b64encode(script.encode('utf-16le')))+300,30000)
        self.assertIn('store=active',script)
        self.assertNotIn('store=persistent',script.lower())
        self.assertNotIn('Invoke-Expression',script)
        self.assertIn("$stream.ReadByte() -ne 71",script)
        self.assertIn('finally',script)
        self.assertIn('420000',script)
        self.assertIn(self.guid,script)
        self.assertIn('SamePersistent',script)

    def test_uac_handshake_restore_on_same_connection(self):
        import re, base64, threading, socket
        session=app.UacDhcpSession()
        steps=[]; workers=[]
        def launch(script):
            token=base64.b64decode(re.search(r"\$token = \[Convert\]::FromBase64String\('([^']+)'\)",script).group(1))
            port=int(re.search(r"Connect\('127\.0\.0\.1',(\d+)\)",script).group(1))
            def fake():
                with socket.create_connection(('127.0.0.1',port),timeout=3) as conn:
                    conn.sendall(token)
                    steps.append(conn.recv(1))
                    conn.sendall(b'E')
                    steps.append(conn.recv(1))
                    conn.sendall(b'S')
            worker=threading.Thread(target=fake,daemon=True);workers.append(worker);worker.start()
        with patch.object(app,'launch_elevated_dhcp',side_effect=launch) as run:
            recheck=Mock()
            session.start(self.original,app.static_dhcp_restore_plan(self.original),recheck,lambda _:None)
            recheck.assert_called_once()
            session.finish(lambda _:None)
            run.assert_called_once()
        for worker in workers: worker.join(4)
        self.assertEqual(steps,[b'G',b'R'])
        self.assertIsNone(session.sock)

    def test_backup_precedes_mutation_and_restore_verified(self):
        temp=app.TemporaryDHCP()
        actions=[]
        def action(config,kind,plan=None):
            self.assertTrue(self.path.exists())
            record=json.loads(self.path.read_text(encoding='utf-8'))
            self.assertEqual(record['config'],self.original)
            actions.append(kind)
        with self.mocked_actions([self.original,self.original,self.enabled,self.enabled,self.original],command_error=action):
            temp.enable(self.wlan,self.iface,9,lambda _:None)
            self.assertTrue(temp.attempted)
            temp.restore(lambda _:None)
        self.assertEqual(actions,['enable','restore'])
        self.assertFalse(temp.attempted)
        self.assertFalse(self.path.exists())

    def test_existing_backup_not_overwritten(self):
        self.path.write_text('previous',encoding='utf-8')
        temp=app.TemporaryDHCP()
        with self.mocked_actions([self.original]) as (_, command):
            with self.assertRaisesRegex(RuntimeError,'恢复记录'):
                temp.enable(self.wlan,self.iface,9,lambda _:None)
            command.assert_not_called()
        self.assertEqual(self.path.read_text(encoding='utf-8'),'previous')

    def test_partial_enable_failure_still_restores(self):
        temp=app.TemporaryDHCP()
        with self.mocked_actions([self.original,self.original,self.enabled,self.original],
                                 command_error=[TimeoutError(),None]) as (_,command):
            with self.assertRaises(TimeoutError):
                temp.enable(self.wlan,self.iface,9,lambda _:None)
            self.assertTrue(temp.attempted)
            self.assertTrue(self.path.exists())
            temp.restore(lambda _:None)
            self.assertEqual(command.call_count,2)
        self.assertFalse(self.path.exists())

    def test_changed_persistent_stops_restore_keeps_backup(self):
        temp=app.TemporaryDHCP()
        changed=self.copy(self.enabled)
        changed['persistent']['ips'][0]['ip']='192.168.50.41'
        with self.mocked_actions([self.original,self.original,self.enabled,changed]) as (_,command):
            temp.enable(self.wlan,self.iface,9,lambda _:None)
            with self.assertRaisesRegex(RuntimeError,'持久'):
                temp.restore(lambda _:None)
            self.assertEqual(command.call_count,1)
        self.assertTrue(self.path.exists())

    def test_changed_manual_route_stops_restore(self):
        temp=app.TemporaryDHCP()
        changed=self.copy(self.enabled)
        changed['active']['routes']=[{'prefix':'10.0.0.0/8','hop':'192.168.88.1','metric':2,'protocol':'netmgmt'}]
        with self.mocked_actions([self.original,self.original,self.enabled,changed]) as (_,command):
            temp.enable(self.wlan,self.iface,9,lambda _:None)
            with self.assertRaisesRegex(RuntimeError,'自定义路由'):
                temp.restore(lambda _:None)
            self.assertEqual(command.call_count,1)
        self.assertTrue(self.path.exists())

    def test_backup_then_external_change_no_mutation(self):
        temp=app.TemporaryDHCP()
        changed=self.copy(self.original); changed['dns']=['8.8.8.8']
        with self.mocked_actions([self.original,changed]) as (_,command):
            with self.assertRaisesRegex(RuntimeError,'备份后'):
                temp.enable(self.wlan,self.iface,9,lambda _:None)
            command.assert_not_called()
        self.assertFalse(temp.attempted)
        self.assertTrue(self.path.exists())

    def test_dns_mismatch_does_not_claim_recovered(self):
        cfg=self.copy(self.original)
        cfg['dns']=['8.8.8.8']
        self.assertFalse(app.verify_original_dhcp_config(self.original,cfg,app.static_dhcp_restore_plan(self.original)))

    def test_enable_and_restore_commands_are_active_only(self):
        with patch.object(app,'run_dhcp_ps') as run:
            app.temporary_dhcp_command(self.original,'enable')
            app.temporary_dhcp_command(self.original,'restore',app.static_dhcp_restore_plan(self.original))
        enable,restore=[c.args[0] for c in run.call_args_list]
        for script in (enable,restore):
            self.assertIn('store=active',script)
            self.assertIn('name=$idx',script)
            self.assertIn(self.guid,script)
            self.assertNotIn('store=persistent',script.lower())
            self.assertNotIn('set dnsservers',script.lower())
            self.assertNotIn('Set-DnsClientServerAddress',script)
        self.assertIn('source=dhcp',enable)
        self.assertIn('address=192.168.50.40 mask=255.255.255.0 gateway=192.168.50.1 gwmetric=10',restore)

    def test_restore_without_static_address_is_scoped(self):
        no_static=self.copy(self.original)
        no_static['active']['ips']=no_static['persistent']['ips']=[]
        no_static['active']['routes']=no_static['persistent']['routes']=[]
        with patch.object(app,'run_dhcp_ps') as run:
            app.temporary_dhcp_command(no_static,'restore',app.static_dhcp_restore_plan(no_static))
        script=run.call_args.args[0]
        self.assertIn('Set-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore ActiveStore -Dhcp Disabled',script)
        self.assertIn('Remove-NetIPAddress -InterfaceIndex $idx',script)
        self.assertIn('-PrefixOrigin Dhcp -PolicyStore ActiveStore',script)
        self.assertIn('Remove-NetRoute -InterfaceIndex $idx',script)
        self.assertIn('-Protocol Dhcp -PolicyStore ActiveStore',script)

    def test_control_session_restores_dhcp_on_success_and_failure(self):
        for fail in (False,True):
            wlan=Mock(); order=[]; iface=object()
            original=app.Connection(1,'other','other')
            temp=Mock(attempted=True)
            temp.restore.side_effect=lambda *_:order.append('dhcp')
            @contextlib.contextmanager
            def route(*_):
                yield 9
            def wait(*_,**kwargs):
                self.assertIs(kwargs['temporary_dhcp'],temp)
                if fail:
                    raise app.ControlChannelError('模拟失败')
                return object()
            with patch.object(app,'TemporaryDHCP',return_value=temp), \
                 patch.object(app,'WLAN',return_value=contextlib.nullcontext(wlan)), \
                 patch.object(app,'select_control_interface',return_value=(iface,original)), \
                 patch.object(app,'get_radio',return_value=[]),patch.object(app,'radio_kind',return_value='on'), \
                 patch.object(app,'ensure_direct_profile'),patch.object(app,'connect_direct'), \
                 patch.object(app,'direct_route',route),patch.object(app,'wait_control',side_effect=wait), \
                 patch.object(app,'restore_local',side_effect=lambda *_:order.append('wifi')):
                try:
                    with app.control_session(True,lambda _:None,lambda _:None,allow_dhcp=True):
                        order.append('work')
                except app.ControlChannelError:
                    self.assertTrue(fail)
            self.assertEqual(order, ['dhcp','wifi'] if fail else ['work','dhcp','wifi'])

    def test_restore_failure_preserves_wifi_restore_and_warning(self):
        wlan=Mock(); events=[]; notices=[]
        original=app.Connection(1,'other','other')
        temp=Mock(attempted=True,backup=self.path)
        temp.restore.side_effect=RuntimeError('模拟恢复失败')
        @contextlib.contextmanager
        def route(*_):
            yield 9
        with patch.object(app,'TemporaryDHCP',return_value=temp), \
             patch.object(app,'WLAN',return_value=contextlib.nullcontext(wlan)), \
             patch.object(app,'select_control_interface',return_value=(object(),original)), \
             patch.object(app,'get_radio',return_value=[]),patch.object(app,'radio_kind',return_value='on'), \
             patch.object(app,'ensure_direct_profile'),patch.object(app,'connect_direct'), \
             patch.object(app,'direct_route',route),patch.object(app,'wait_control',return_value=object()), \
             patch.object(app,'restore_local') as restore:
            with app.control_session(True,lambda _:None,notices.append,allow_dhcp=True,report_release=events.append):
                pass
            restore.assert_called_once()
        self.assertEqual(events,['unconfirmed'])
        self.assertIn('IPv4 恢复未确认',notices[-1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
