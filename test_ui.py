# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline tests for the Windows Tk UI. No WLAN, credential store or clipboard operations."""
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch, Mock

import HP_Printer_WiFi_V1_6_0 as app


def network(ssid, channel='6'):
    return dict(ssid=ssid, signal='86', channel=channel,
                mode='Infrastructure', encryption=['WPA2'])


def widgets(parent, cls):
    for widget in parent.winfo_children():
        if isinstance(widget, cls):
            yield widget
        yield from widgets(widget, cls)


@unittest.skipUnless(tk.TkVersion >= 9 and app.os.name == 'nt', 'Windows with Tk 9')
class DesktopTests(unittest.TestCase):
    def setUp(self):
        for name in ('initialize_direct', 'probe_tick', 'request_probe'):
            self.enterContext(patch.object(app.App, name))
        for name in ('WLAN', 'request'):
            self.enterContext(patch.object(app, name, side_effect=AssertionError(name)))
        self.enterContext(patch.object(app, 'CredentialStore', return_value=Mock(read=Mock(return_value=None))))
        self.enterContext(patch.object(app, 'pending_dhcp_backup', side_effect=RuntimeError))
        self.enterContext(patch.object(app.sys, 'stdout', None))

    def window(self, scale=1.0, width=1120, height=852):
        def dpi(root):
            root.tk.call('tk','scaling',scale*96/72)
            return scale

        root = tk.Tk()
        root.withdraw()
        root.attributes('-alpha',0.0)
        errors = []
        root.report_callback_exception = lambda kind, err, tb: errors.append(err)
        self.addCleanup(self.assertEqual, errors, [])
        with patch.object(app,'configure_dpi',dpi), patch.object(app,'workarea',return_value=(3000,2100)):
            view = app.App(root)
        def cleanup():
            view.busy=False
            view.close()
        self.addCleanup(cleanup)
        root.geometry(f'{round(width*scale)}x{round(height*scale)}')
        root.deiconify()
        root.update()
        return view

    def mock_scan_window(self,purpose='scan'):
        import tempfile,os,time
        import scan_ui
        from test_scan import DEVICE,SOURCES,fake_page
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=folder))
        appview=self.window()
        def call(key,**kwargs):
            if key=='scanners':return {'devices':[DEVICE]}
            if key=='scanOptions':return {'sources':SOURCES}
            if key=='scan':return fake_page(key,**kwargs)
            raise AssertionError(key)
        worker=self.enterContext(patch.object(scan_ui.fp,'run_worker',side_effect=call))
        panel=appview.scan_window=scan_ui.ScanWindow(appview,offline=True,purpose=purpose)
        panel.win.attributes('-alpha',0.0)
        panel.win.deiconify()
        panel.folder.set(folder)
        def wait():
            limit=time.monotonic()+7
            while panel.pending and time.monotonic()<limit:
                panel.win.update()
                time.sleep(.02)
            self.assertFalse(panel.pending)
            panel.win.update()
        def cleanup():
            panel.clear_batch()
            panel.close()
        self.addCleanup(cleanup)
        panel.reload()
        wait()
        self.assertEqual([c.args[0] for c in worker.call_args_list],['scanners','scanOptions'])
        return panel,wait,worker

    def test_scan_placement_tracks_source_and_window_width(self):
        panel,_,worker=self.mock_scan_window()
        canvas=panel.canvas
        box=panel.fields['source']
        panel.win.geometry('765x624')
        panel.win.update()
        for i,source,other,marks in [
                (0,'Flatbed','Feeder',('定位角','背面','文字面朝下','左上角')),
                (1,'Feeder','Flatbed',('进纸口','页首','页脚','正面朝上','顶端先进')),
                (0,'Flatbed','Feeder',('定位角','左上角'))]:
            if box.current()!=i:
                box.current(i)
                box.event_generate('<<ComboboxSelected>>')
                panel.win.update()
            self.assertEqual(panel.preview_title.cget('text'),'放纸示意')
            self.assertFalse(panel.guide_btn.winfo_manager())
            items=canvas.find_withtag(source)
            self.assertFalse(canvas.find_withtag(other))
            self.assertEqual(sum(canvas.type(c)=='image' for c in items),1)
            labels=''.join(canvas.itemcget(c,'text') for c in items if canvas.type(c)=='text')
            for mark in marks:
                self.assertIn(mark,labels)
            x1,y1,x2,y2=canvas.bbox('placement')
            self.assertTrue(0<=x1<x2<=canvas.winfo_width())
            self.assertTrue(0<=y1<y2<=canvas.winfo_height())
        self.assertEqual(worker.call_count,2)

    def test_review_and_append_feeder_pages(self):
        from pypdf import PdfReader
        import preferences
        d,wait,worker=self.mock_scan_window()
        preferences.set_history(True)
        d.fields['source'].current(1)
        d.set_source()
        d.review.set(True)
        d.main.invoke()
        wait()
        self.assertIsNone(d.saved)
        self.assertTrue(d.toolbar.winfo_manager())
        d.edit(90)
        wait()
        d.edit('left')
        wait()
        d.more.invoke()
        wait()
        self.assertEqual(len(d.batch.pages),4)
        d.compress.set(True)
        d.main.invoke()
        wait()
        reader=PdfReader(d.saved)
        self.assertEqual(len(reader.pages),4)
        self.assertGreater(reader.pages[0].mediabox.width,reader.pages[0].mediabox.height)
        self.assertEqual(preferences.history()[1][0][2],d.saved.name)
        self.assertEqual(worker.call_count,4)

    def test_card_scan_requires_two_manual_acquisitions(self):
        d,wait,worker=self.mock_scan_window('card')
        self.assertEqual(d.values['source'],['Flatbed'])
        with patch('toolbox.Cards') as layout:
            d.main.invoke()
            wait()
            self.assertEqual(d.main.cget('text'),'扫描反面')
            layout.assert_not_called()
            d.main.invoke()
            wait()
            layout.assert_called_once()
            self.assertEqual(len(layout.call_args.args[2]),2)
            self.assertIsNone(d.saved)
            self.assertEqual(worker.call_count,4)

    def test_copy_needs_confirmation_and_cleans_temp(self):
        import file_print as fp
        import print_ui
        from test_print import CAPS
        from pathlib import Path
        d,wait,worker=self.mock_scan_window('copy')
        d.folder.set('invalid')
        with patch.object(print_ui.PrintWindow,'reload'),patch.object(fp,'submit') as submit, \
                patch.object(print_ui.PrintWindow,'load_file') as load:
            d.main.invoke()
            wait()
            view=d.app.print_window
            self.assertTrue(view.copy_job)
            self.addCleanup(lambda:None if view.closed else view.close())
            path=Path(load.call_args.args[0])
            self.assertTrue(path.is_file())
            self.assertEqual(view.print_btn.cget('text'),'确认复印')
            self.assertIsNone(d.saved)
            view.name.set(fp.M477)
            view.prefs={'printer':fp.M477,'copies':8,'duplex':'TwoSidedLongEdge','order':'Reverse'}
            view.set_caps(CAPS)
            self.assertEqual(view.settings()['copies'],1)
            self.assertEqual(view.settings()['order'],'Forward')
            submit.assert_not_called()
            view.close()
            self.assertFalse(path.exists())
            self.assertIs(d.win.grab_current(),d.win)

    def test_scan_feeder_pdf_from_button(self):
        panel,wait,worker=self.mock_scan_window()
        self.assertEqual(panel.options()['dpi'],300)
        panel.fields['dpi'].current(2)
        panel.fields['source'].current(1)
        panel.set_source()
        self.assertEqual(panel.options()['dpi'],300)
        panel.both.set(True)
        panel.main.invoke()
        panel.start_scan()
        wait()
        self.assertEqual(worker.call_count,3)
        self.assertTrue(worker.call_args.kwargs['both'])
        self.assertEqual(len(panel.previews),2)
        self.assertTrue(panel.saved.is_file())
        self.assertIsNone(panel.batch)
        self.assertIn(b'/Count 2',panel.saved.read_bytes())
        panel.turn(1)
        self.assertEqual(panel.index.cget('text'),'2 / 2')
        pages=panel.previews.copy()
        content=panel.saved.read_bytes()
        self.assertFalse(panel.canvas.find_withtag('placement'))
        panel.guide_btn.invoke()
        self.assertTrue(panel.canvas.find_withtag('Feeder'))
        self.assertEqual(panel.guide_btn.cget('text'),'返回预览')
        panel.turn(-1)
        panel.guide_btn.invoke()
        self.assertEqual(panel.index.cget('text'),'2 / 2')
        panel.fields['source'].current(0)
        panel.fields['source'].event_generate('<<ComboboxSelected>>')
        panel.win.update()
        self.assertTrue(panel.canvas.find_withtag('Flatbed'))
        panel.guide_btn.invoke()
        self.assertEqual(panel.index.cget('text'),'2 / 2')
        self.assertFalse(panel.canvas.find_withtag('placement'))
        self.assertEqual(panel.previews,pages)
        self.assertEqual(panel.saved.read_bytes(),content)
        self.assertEqual(worker.call_count,3)

    def test_glass_add_and_save(self):
        panel,wait,worker=self.mock_scan_window()
        panel.multi.set(True)
        panel.main.invoke()
        wait()
        self.assertFalse(panel.saved)
        self.assertEqual(panel.main.cget('text'),'保存 PDF')
        self.assertTrue(panel.fields['source'].instate(['disabled']))
        panel.guide_btn.invoke()
        self.assertTrue(panel.canvas.find_withtag('Flatbed'))
        panel.more.invoke()
        wait()
        self.assertEqual(len(panel.batch.pages),2)
        self.assertFalse(panel.canvas.find_withtag('placement'))
        self.assertEqual(panel.index.cget('text'),'2 / 2')
        panel.main.invoke()
        wait()
        self.assertTrue(panel.saved.is_file())
        self.assertEqual([c.args[0] for c in worker.call_args_list],['scanners','scanOptions','scan','scan'])
        self.assertNotIn('scannerId',__import__('scan_pdf').read_settings())

    def test_scanner_no_device_or_bad_destination_does_not_acquire(self):
        panel,wait,worker=self.mock_scan_window()
        panel.filename.set('bad/name')
        panel.main.invoke()
        self.assertEqual(worker.call_count,2)
        self.assertFalse(panel.batch)
        with patch.object(__import__('file_print'),'run_worker',return_value={'devices':[]}):
            panel.reload()
            wait()
        self.assertTrue(panel.main.instate(['disabled']))
        self.assertIn('未找到',panel.notice.cget('text'))
        self.assertFalse(panel.canvas.find_withtag('placement'))

    def test_device_window_readings_and_offline_label(self):
        import time
        import device_status as ds
        from device_ui import DeviceWindow
        v=self.window(scale=1.5)
        dialog=v.device_window=DeviceWindow(v,v.root,offline=True)
        self.addCleanup(dialog.close)
        dialog.win.attributes('-alpha',0.0)
        dialog.win.deiconify()
        sample=ds.Snapshot(ds.QueueInfo(0),{'Y':ds.Supply(1)},'局域网','就绪','无告警',updated='11:35:17')
        dialog.show(sample)
        v.root.update()
        self.assertEqual(dialog.bars['Y'][1].cget('text'),'1%')
        self.assertIn('黄色',dialog.notice.cget('text'))
        self.assertEqual(dialog.bars['C'][1].cget('text'),'—')
        self.assertGreater(dialog.bars['K'][0].winfo_width(),v.px(280))
        self.assertIn('在线',dialog.badge.cget('text'))
        offline=ds.Snapshot(ds.QueueInfo(2),{},note='未连接')
        dialog.show(offline)
        self.assertEqual(dialog.values[3].cget('text'),'2 个')
        self.assertEqual(dialog.values[1].cget('text'),'—')
        self.assertIn('非实时',dialog.model.cget('text'))
        self.assertIn('11:35:17',dialog.model.cget('text'))
        with patch.object(time,'monotonic',return_value=v.last_supplies[0]+601):
            dialog.show(offline)
        self.assertEqual(dialog.bars['Y'][1].cget('text'),'—')
        self.assertNotIn('非实时',dialog.model.cget('text'))

    def test_device_popup_refresh_and_close(self):
        import device_status as ds
        import time
        v=self.window()
        v.read_device_snapshot=Mock(return_value=ds.Snapshot(ds.QueueInfo(0),{}))
        v.device_btn.invoke()
        d=v.device_window
        self.addCleanup(d.close)
        d.refresh()
        until=time.monotonic()+2
        while d.reading and time.monotonic()<until:
            v.root.update()
            time.sleep(.01)
        self.assertFalse(d.reading)
        v.read_device_snapshot.assert_called_once()
        self.assertTrue(d.timer)
        d.close()
        v.root.update()
        self.assertTrue(d.stop.is_set())
        self.assertIsNone(v.device_window)
        self.assertFalse(d.win.winfo_exists())

    def test_device_popup_from_print_restores_grab(self):
        import device_status as ds
        import file_print as fp
        from print_ui import PrintWindow
        v=self.window()
        v.read_device_snapshot=Mock(return_value=ds.Snapshot(ds.QueueInfo(0),{}))
        panel=v.print_window=PrintWindow(v,offline=True)
        self.addCleanup(panel.close)
        panel.win.attributes('-alpha',0.0)
        panel.win.geometry('880x580')
        panel.win.deiconify()
        panel.win.grab_set()
        panel.name.set('other queue')
        panel.controls()
        self.assertTrue(panel.device_btn.instate(['disabled']))
        panel.name.set(fp.M477)
        panel.controls()
        panel.win.update()
        self.assertTrue(panel.device_btn.instate(['!disabled']))
        self.assertGreater(panel.devices.winfo_width(),150)
        panel.device_btn.invoke()
        self.addCleanup(v.device_window.close)
        self.assertEqual(v.root.grab_current(),v.device_window.win)
        v.device_window.close()
        self.assertEqual(v.root.grab_current(),panel.win)

    def test_project_link_opens_exact_url_or_displays_it(self):
        import printer_ui
        url='https://github.com/yangyang1-lab/LabPrinterWiFi'
        with patch.object(printer_ui.os,'startfile') as launch, \
                patch.object(printer_ui.messagebox,'showwarning') as warning:
            view=self.window(scale=1.5,width=880,height=540)
            button=view.project_btn
            view.result_text.set('正在检查打印机连接，请等待当前操作完成。'*3)
            view.probe_time.set('本机状态更新 12:34:56')
            view.root.update()
            self.assertTrue(button.winfo_ismapped())
            self.assertEqual(button.cget('text'),'GitHub地址')
            self.assertGreaterEqual(button.winfo_width(),button.winfo_reqwidth())
            self.assertLessEqual(view.result_label.winfo_x()+view.result_label.winfo_width(),button.winfo_x())
            self.assertGreater(view.result_label.winfo_width(),view.px(150))
            launch.assert_not_called()
            button.invoke()
            launch.assert_called_once_with(url)
            warning.assert_not_called()
            launch.side_effect=OSError('no default browser')
            button.invoke()
            self.assertIn(url,warning.call_args.args[1])

    def test_update_badge_click_and_status(self):
        import printer_ui
        view=self.window(scale=1.5,width=880,height=540)
        self.assertIsNone(view.update_job)
        self.assertFalse(view.update_btn.winfo_ismapped())
        with patch.object(printer_ui.os,'startfile') as launch:
            original=view.result_text.get()
            view.apply_release('V9.1.2')
            view.root.update()
            button=view.update_btn
            self.assertTrue(button.winfo_ismapped())
            self.assertGreaterEqual(button.winfo_width(),button.winfo_reqwidth())
            self.assertGreaterEqual(button.winfo_x(),view.project_btn.winfo_x()+view.project_btn.winfo_width())
            view.show_update_tip()
            self.assertIn('V9.1.2',view.update_tip.winfo_children()[0].cget('text'))
            launch.assert_not_called()
            button.invoke()
            self.assertIsNone(view.update_tip)
            launch.assert_called_once_with('https://github.com/yangyang1-lab/LabPrinterWiFi/releases/latest')
            view.project_btn.invoke()
            self.assertEqual(launch.call_args.args[0],'https://github.com/yangyang1-lab/LabPrinterWiFi')
            view.apply_release(None)
            self.assertTrue(button.winfo_manager())
            view.apply_release('')
            view.root.update()
            self.assertFalse(button.winfo_ismapped())
            self.assertEqual(view.result_text.get(),original)

    def test_background_update_reaches_main_thread(self):
        import time, threading, update_check
        view=self.window()
        main=threading.get_ident()
        seen=[]
        def check(version):
            seen.append((version,threading.get_ident()))
            return 'V9.2.0'
        with patch.object(update_check,'check',side_effect=check):
            view.busy=True
            view.check_release()
            self.assertFalse(seen)
            view.root.after_cancel(view.update_job)
            view.busy=False
            view.check_release()
            end=time.monotonic()+3
            while not view.new_version and time.monotonic()<end:
                view.root.update()
                time.sleep(.02)
            self.assertEqual(view.new_version,'V9.2.0')
            self.assertEqual(len(seen),1)
            self.assertEqual(seen[0][0],app.APP_VERSION)
            self.assertNotEqual(seen[0][1],main)
            self.assertTrue(view.update_job)

    def test_default_window_and_empty_scan(self):
        v = self.window()
        self.assertTrue(v.allow_radio.get())
        self.assertEqual(v.root.title(),'实验室打印机助手 V1.6.0')
        self.assertTrue(v.print_btn.instate(['!disabled']))
        self.assertTrue(v.empty.winfo_ismapped())
        self.assertTrue(v.switch_btn.instate(['disabled']))
        self.assertTrue(v.mode_box.instate(['disabled']))
        v.fill_rows([])
        self.assertIn('未发现',v.empty_title.cget('text'))
        self.assertEqual(v.canvas.yview(),(0.,1.))

    def test_selection_and_credential_separation(self):
        v = self.window()
        v.fill_rows([network('Sample A'),network('Sample B'),network('Incompatible','36')])
        v.tree.selection_set('0')
        v.root.update()
        self.assertFalse(v.empty.winfo_ismapped())
        self.assertEqual(v.target_text.get(),'Sample A')
        self.assertTrue(v.switch_btn.instate(['!disabled']))
        v.password.set('example only')
        v.show_btn.invoke()
        self.assertEqual(v.entry.cget('show'),'')
        v.tree.selection_set('1')
        v.root.update()
        self.assertFalse(v.reveal.get())
        self.assertEqual(v.password.get(),'')
        v.tree.selection_set('2')
        v.root.update()
        self.assertTrue(v.switch_btn.instate(['disabled']))
        v.fill_rows([])
        v.root.update()
        self.assertTrue(v.empty.winfo_ismapped())

    def test_status_highlight_uses_real_id(self):
        v = self.window()
        v.fill_rows([network('Lab 1'),network('Lab 2')])
        v.update_printer_display('Lab 2  ·  已关联')
        self.assertIn('current',v.tree.item('1','tags'))
        self.assertIn('已关联',v.tree.item('1','text'))
        v.original_ssid='Lab 1'
        v.select_local()
        self.assertEqual(v.selected()['ssid'],'Lab 1')
        v.update_printer_display('Lab 1  ·  已关联')
        self.assertNotIn('current',v.tree.item('1','tags'))
        self.assertEqual(v.target_text.get(),'Lab 1')

    def test_setup_from_settings_uses_local_storage_only(self):
        import file_print, printer_setup
        v = self.window()
        v.open_settings()
        win = v.settings_window
        win.attributes('-alpha',0.0)
        for name in ('HOST','BASE','REFERER','DIRECT_SSID','EXPECTED_MAC',
                     'DIRECT_PASSWORD','DIRECT_RETRY_PROFILE'):
            self.enterContext(patch.object(app, name, getattr(app, name)))
        self.enterContext(patch.object(file_print,'M477',file_print.M477))
        with patch.object(printer_setup,'save') as save, patch.object(app,'DirectStore') as vault:
            next(b for b in widgets(win,ttk.Button) if b.cget('text')=='配置打印机').invoke()
            form=next(widgets(win,tk.Toplevel))
            form.attributes('-alpha',0.0)
            boxes=list(widgets(form,ttk.Entry))
            self.assertEqual(len(boxes),5)
            self.assertTrue(boxes[-1].cget('show'))
            for box,value in zip(boxes,['DIRECT-Test','02:00:00:00:00:01','192.168.88.9',
                                         'M477 demo queue','example-only']):
                box.insert(0,value)
            next(b for b in widgets(form,ttk.Button) if b.cget('text')=='保存并启用').invoke()
            save.assert_called_once_with(v.profile,'example-only',vault.return_value)
            self.assertEqual(v.profile.mac,'020000000001')
            self.assertEqual(v.host,'192.168.88.9')
            self.assertEqual(file_print.M477,'M477 demo queue')
            self.assertFalse(v.rows)
            self.assertEqual(win.grab_current(),win)
        next(b for b in widgets(win,ttk.Button) if b.cget('text')=='应用设置').invoke()

    def test_settings_cancel_and_apply(self):
        v = self.window()
        self.assertEqual([i.get() for i in (v.auto,v.allow_radio,v.allow_dhcp,v.allow_temp_profile)],
                         [True,True,True,True])
        for label in ('取消','应用设置'):
            v.open_settings()
            win=v.settings_window
            win.attributes('-alpha',0.0)
            checks=list(widgets(win,ttk.Checkbutton))
            self.assertEqual(len(checks),4)
            checks[0].invoke()
            self.assertTrue(all(c.instate(['disabled']) for c in checks[1:]))
            next(b for b in widgets(win,ttk.Button) if b.cget('text')==label).invoke()
            self.assertEqual(v.auto.get(),label=='取消')
            self.assertIsNone(v.settings_window)

    def test_temporarily_locked_while_busy(self):
        v = self.window()
        v.busy=True
        v.update_controls()
        v.open_settings()
        self.assertIsNone(v.settings_window)
        for w in (v.switch_btn,v.query_btn,v.refresh_btn,v.settings_btn,v.entry,v.mode_box,v.print_btn):
            self.assertTrue(w.instate(['disabled']))

    def test_print_dialog_profile_and_page_reset(self):
        import base64
        from print_ui import PrintWindow
        from test_print import CAPS
        import file_print as fp
        v=self.window()
        dialog=PrintWindow(v,offline=True)
        v.print_window=dialog
        dialog.name.set(fp.M477)
        dialog.set_caps(CAPS)
        self.assertTrue(dialog.print_btn.instate(['disabled']))
        self.assertEqual(dialog.settings()['mode'],'GDI')
        dialog.fields['mode'].current(1)
        self.assertEqual(dialog.choices['duplex'],['OneSided','TwoSidedShortEdge','TwoSidedLongEdge'])
        dialog.fields['duplex'].current(2)
        dialog.fields['quality'].current(1)
        with patch.object(fp,'save_preferences') as save:
            self.assertTrue(dialog.save())
            saved=save.call_args.args[0]
            self.assertEqual(saved['mode'],'XPS')
            self.assertEqual(saved['quality'],'Draft')
            self.assertEqual(saved['duplex'],'TwoSidedLongEdge')
            self.assertNotIn('range',saved)
        dialog.set_caps(CAPS)
        self.assertEqual(dialog.settings(),saved)
        dialog.range.set('2')
        with patch.object(dialog,'start') as start:
            dialog.load_file('sample.pdf')
            self.assertEqual(dialog.range.get(),'')
            show=start.call_args.args[2]
            show(('sample.pdf',{'count':3,'image':base64.b64encode(v.logo.data(format='png'))}))
            dialog.controls()
            self.assertTrue(dialog.print_btn.instate(['!disabled']))
            dialog.range.set('1,3')
            dialog.print_file()
            self.assertEqual(start.call_args.args[0],'job')
            with patch.object(fp,'submit') as submit:
                start.call_args.args[1]()
                submit.assert_called_once_with('sample.pdf',saved,[1,3])
        dialog.close()
        self.assertIsNone(v.print_window)

    def test_pcl_duplex_mode_change_and_validate(self):
        from print_ui import PrintWindow
        from test_print import CAPS
        import file_print as fp
        v=self.window()
        d=v.print_window=PrintWindow(v,offline=True)
        self.addCleanup(d.close)
        pcl='HP Color LaserJet Pro MFP M477 PCL 6'
        d.name.set(pcl)
        d.prefs=dict(printer=pcl,mode='GDI',duplex='',copies=1,source='Manual')
        d.set_caps(dict(CAPS,printer=pcl,driver=pcl,duplex=[],gdiDuplex=list(fp.SIDES),source=['Manual']))
        self.assertEqual(d.settings()['duplex'],'OneSided')
        self.assertEqual(d.settings()['source'],'Manual')
        self.assertIn('手动送纸',d.message.get())
        d.reset_defaults()
        self.assertEqual(d.settings()['source'],'')
        d.fields['duplex'].current(2)
        settings=d.settings()
        self.assertTrue(settings['nativeDuplex'])
        self.assertEqual(settings['duplex'],'TwoSidedLongEdge')
        with patch.object(d,'start') as run, patch.object(fp,'validate_settings') as validate, patch.object(fp,'submit') as send:
            d.verify_current()
            key,work,done,_=run.call_args.args
            self.assertEqual(key,'verify')
            work()
            validate.assert_called_once_with(settings)
            with self.assertRaises(fp.PrintError):
                done({'duplex':'OneSided'})
            send.assert_not_called()
        d.fields['mode'].current(1)
        d.mode_changed()
        self.assertEqual(d.choices['duplex'],[''])
        self.assertNotIn('nativeDuplex',d.settings())
        self.assertIn('GDI',d.message.get())
        d.fields['mode'].current(0)
        d.mode_changed()
        self.assertEqual(d.choices['duplex'],list(fp.SIDES))
        d.set_caps(dict(CAPS,printer=pcl))
        self.assertNotIn('nativeDuplex',d.settings())

    def test_duplex_unknown_not_assumed_single(self):
        from print_ui import PrintWindow
        from test_print import CAPS
        v=self.window()
        d=v.print_window=PrintWindow(v,offline=True)
        self.addCleanup(d.close)
        d.name.set(CAPS['printer'])
        d.set_caps(dict(CAPS,duplex=[],gdiDuplex=[],duplexFlag=0))
        d.total=4
        with patch.object(d.strip,'configure_job'):
            d.changed()
        self.assertIn('单双面跟随驱动',d.summary.get())
        self.assertNotIn('预计',d.summary.get())
        self.assertNotIn('单面',d.summary.get())

    def test_print_maximize_zoom_and_defaults(self):
        import file_print as fp
        from print_ui import PrintWindow
        from test_print import CAPS,default
        v=self.window()
        def hidden(*args,**kwargs):
            win=toplevel(*args,**kwargs)
            win.attributes('-alpha',0.0)
            return win
        toplevel=tk.Toplevel
        with patch.object(tk,'Toplevel',side_effect=hidden), patch.object(fp,'read_preferences',return_value={}), \
             patch.object(PrintWindow,'reload'),patch.object(fp,'submit',side_effect=AssertionError('print')):
            d=v.print_window=PrintWindow(v)
            try:
                v.root.update()
                self.assertEqual(d.win.state(),'zoomed')
                d.name.set(fp.M477)
                d.set_caps(CAPS)
                self.assertEqual(d.settings(),default())
                d.colors['Color'].invoke()
                d.fields['orientation'].current(1)
                self.assertEqual(d.settings()['color'],'Color')
                d.restore_btn.invoke()
                self.assertEqual(d.settings(),default())
                d.source='mock.pdf'
                d.page,d.total=1,5
                d.range.set('1,3')
                d.controls()
                normal=d.bounds()
                d.plus.invoke()
                self.assertGreater(d.bounds()[0],normal[0])
                d.fit_width.invoke()
                self.assertEqual(d.bounds()[1],100000)
                d.fit_page.invoke()
                self.assertEqual(d.bounds(),normal)
                d.toggle_full()
                v.root.update()
                self.assertTrue(d.full)
                self.assertFalse(d.right.winfo_ismapped())
                self.assertGreater(d.bounds()[0],normal[0])
                d.toggle_full()
                v.root.update()
                self.assertEqual(d.win.state(),'zoomed')
                self.assertTrue(d.right.winfo_ismapped())
                self.assertEqual(d.range.get(),'1,3')
                self.assertEqual(d.settings(),default())
            finally:
                d.close()

    def test_print_cancellation_is_visible_and_does_not_save(self):
        from print_ui import PrintWindow
        from test_print import CAPS
        import file_print as fp
        v=self.window()
        d=PrintWindow(v,offline=True)
        v.print_window=d
        d.name.set(fp.M477)
        d.set_caps(CAPS)
        d.source='private-sample.pdf'
        d.total=5
        d.pending['job']=(Mock(), '处理中')
        d.controls()
        self.assertTrue(d.fields['mode'].instate(['disabled']))
        message='GDI · 创建打印任务，Windows 返回“已取消” (0x800704C7)。未提交打印。'
        d.results.put(('job',None,message))
        d.win.after_cancel(d.timer)
        with patch('print_ui.messagebox.showwarning') as warning, patch.object(fp,'save_preferences') as save:
            d.poll()
            warning.assert_called_once_with('文件打印',message,parent=d.win)
            save.assert_not_called()
        self.assertEqual(d.message.get(),message)
        self.assertTrue(d.print_btn.instate(['!disabled']))
        self.assertTrue(d.fields['mode'].instate(['readonly']))
        self.assertIn(message,v.logbox.get('1.0','end'))
        self.assertNotIn(d.source,v.logbox.get('1.0','end'))
        d.close()

    def make_print_window(self,scale=1.0):
        import file_print as fp
        from print_ui import PrintWindow
        from test_print import CAPS
        v=self.window(scale)
        view=v.print_window=PrintWindow(v,offline=True)
        view.win.attributes('-alpha',0)
        view.win.deiconify()
        view.name.set(fp.M477)
        view.set_caps(CAPS)
        v.root.update()
        self.addCleanup(lambda:None if view.closed else view.close())
        return view

    def pump_preview(self,d,condition):
        import time
        timeout=time.monotonic()+5
        while time.monotonic()<timeout:
            d.win.update()
            if condition():
                return
            time.sleep(.01)
        self.fail(f'Preview timed out. Pending {list(d.pending)}, page {d.page}')

    def test_preset_buttons_and_range(self):
        from test_print import CAPS
        import tempfile,os,preferences
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=folder))
        d=self.make_print_window()
        d.range.set('1,3')
        d.apply_preset(list(preferences.templates(CAPS,'GDI'))[1][1])
        self.assertEqual(d.settings()['duplex'],'TwoSidedLongEdge')
        self.assertEqual(d.range.get(),'1,3')
        with patch('print_ui.simpledialog.askstring',return_value='Reports'):
            d.edit_preset()
        item=preferences.presets(CAPS['printer'])['Reports']
        self.assertEqual(item['duplex'],'TwoSidedLongEdge')
        self.assertNotIn('range',item)
        d.set_caps(dict(CAPS,duplex=['OneSided']))
        d.apply_preset(item)
        self.assertEqual(d.settings()['duplex'],'OneSided')
        self.assertIn('不再支持',d.message.get())

    def test_tools_history_and_pdf_widgets(self):
        import toolbox,preferences,os,tempfile
        from pathlib import Path
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=folder))
        v=self.window(width=880,height=600)
        self.assertGreaterEqual(v.print_btn.winfo_width(),v.print_btn.winfo_reqwidth())
        box=toolbox.Toolbox(v)
        box.win.attributes('-alpha',0.0)
        dlg=toolbox.History(v,box.win)
        dlg.win.attributes('-alpha',0.0)
        dlg.flag.set(True)
        dlg.toggle()
        self.assertTrue(preferences.history()[0])
        dlg.close()
        self.assertIs(box.win.grab_current(),box.win)
        pdf=toolbox.PdfTools(v,box.win)
        pdf.win.attributes('-alpha',0.0)
        pdf.items=[(Path('first.pdf'),'',0),(Path('second.pdf'),'',0)]
        pdf.render(1)
        v.root.update()
        pdf.pages.set('4,1-2')
        pdf.angle.set('90°')
        pdf.move(-1)
        v.root.update()
        self.assertEqual(pdf.items[0],(Path('second.pdf'),'4,1-2',90))
        self.assertEqual(pdf.items[1][1:3],('',0))
        pdf.close()
        box.close()

    def test_print_settings_fixed_on_short_and_tall_displays(self):
        import file_print as fp
        for scale in (1.0,1.5):
            d=self.make_print_window(scale)
            self.assertEqual(list(widgets(d.right,ttk.Scrollbar)),[])
            self.assertEqual(list(widgets(d.right,tk.Canvas)),[])
            for height in (480,660,905,480):
                d.win.geometry(f'{round(930*scale)}x{round(height*scale)}+0+0')
                d.win.update()
                with self.subTest(scale=scale,height=height):
                    before=d.settings()
                    self.assertEqual(before['printer'],fp.M477)
                    for key in d.labels:
                        control=d.fields[key]
                        self.assertTrue(control.winfo_ismapped(),key)
                        self.assertLessEqual(control.winfo_rooty()+control.winfo_height(),
                                             d.rule.winfo_rooty(),key)
                        self.assertLessEqual(control.winfo_rootx()+control.winfo_width(),
                                             d.right.winfo_rootx()+d.right.winfo_width(),key)
                        control.event_generate('<MouseWheel>',delta=-120)
                    d.win.update()
                    self.assertEqual(before,d.settings())
            d.close()

    def test_import_popup_closed_on_failure_before_warning(self):
        import file_print as fp
        d=self.make_print_window()
        d.win.grab_set()
        def warn(*args,**kwargs):
            self.assertIsNone(d.wait_window)
            self.assertEqual(d.win.grab_current(),d.win)
            self.assertIsNone(d.folder)
        with patch.object(fp,'prepare',side_effect=fp.PrintError('无法读取样例')), \
             patch('print_ui.messagebox.showwarning',side_effect=warn) as warning:
            d.load_file('sample.xlsx')
            self.assertIn('Office',d.wait_text.get())
            self.assertEqual(d.win.grab_current(),d.wait_window)
            self.pump_preview(d,lambda: not d.pending)
            warning.assert_called_once()
            self.assertTrue(d.choose.instate(['!disabled']))
            self.assertTrue(d.print_btn.instate(['disabled']))

    def test_continuous_preview_no_duplicate_import_or_print(self):
        import file_print as fp
        from pathlib import Path
        d=self.make_print_window()
        d.win.grab_set()
        sample=d.app.logo.data(format='png')
        def page(path,n,bounds,plan=None):
            return dict(count=9,image=sample,aspect=.71,bounds=bounds,plan=plan)
        def prepare(path,folder,bounds,on_preview,plan=None):
            on_preview()
            return Path(folder)/'mock.pdf',page(path,1,bounds,plan)
        with patch.object(fp,'prepare',side_effect=prepare) as prepare_mock, \
             patch.object(fp,'preview_page',side_effect=page) as preview_mock, \
             patch.object(fp,'submit',side_effect=AssertionError('print')):
            d.load_file('sample.pdf')
            popup=d.wait_window
            self.assertIsNotNone(popup)
            d.load_file('duplicate.pdf')
            self.pump_preview(d,lambda:not d.pending and d.strip.request is None)
            prepare_mock.assert_called_once()
            self.assertFalse(popup.winfo_exists())
            self.assertIsNone(d.wait_window)
            self.assertEqual(d.win.grab_current(),d.win)
            self.assertEqual(set(d.strip.images),{1,2,3})
            d.range.set('1-9')
            d.next.invoke()
            d.win.update()
            self.assertEqual(d.page,2)
            self.assertEqual(sum(c.args[1]==2 for c in preview_mock.call_args_list),1)
            d.prev.invoke()
            d.win.update()
            for _ in range(4):
                d.preview.event_generate('<MouseWheel>',delta=-120)
            self.pump_preview(d,lambda:d.strip.wheel_id is None)
            self.assertEqual(d.page,2)
            self.assertLess(d.preview.canvasy(0),d.strip.tops[1])
            self.assertGreater(d.preview.canvasy(d.preview.winfo_height()),d.strip.tops[1])
            d.preview.event_generate('<MouseWheel>',delta=-9600)
            self.pump_preview(d,lambda:d.strip.wheel_id is None and d.strip.request is None)
            self.assertEqual(d.page,9)
            self.assertIn(9,d.strip.images)
            self.assertLessEqual(len(d.strip.images),5)
            d.preview.event_generate('<MouseWheel>',delta=9600)
            self.pump_preview(d,lambda:d.strip.wheel_id is None and d.strip.request is None)
            self.assertEqual(d.page,1)
            self.assertEqual(d.range.get(),'1-9')
            self.assertIsNone(d.wait_window)
            self.assertFalse(d.pending)

    def test_print_order_duplex_and_live_plan(self):
        from pathlib import Path
        import file_print as fp
        d=self.make_print_window()
        image=d.app.logo.data(format='png')
        def fake_page(path,n,bounds,plan):
            return dict(count=5,image=image,bounds=bounds,plan=plan,aspect=plan[0][0]/plan[0][1])
        with patch.object(fp,'preview_page',side_effect=fake_page),patch.object(fp,'submit') as submit:
            d.source=Path('mock.pdf')
            plan=fp.preview_plan(d.caps,d.settings())
            d.show_page(fake_page(d.source,1,d.bounds(),plan),1)
            d.changed()
            self.assertEqual(d.strip.plan[1],'Grayscale')
            self.assertLess(d.page_size[0],d.page_size[1])
            d.fields['orientation'].current(1)
            d.fields['order'].current(1)
            d.fields['duplex'].current(2)
            d.colors['Color'].invoke()
            d.range.set('1,3-5')
            d.copies.set('2')
            self.pump_preview(d,lambda:d.strip.request is None)
            self.assertEqual(d.strip.plan[1],'Color')
            self.assertGreater(d.page_size[0],d.page_size[1])
            self.assertEqual(d.strip.order,(5,4,3,1))
            self.assertIn('预计 4 张',d.summary.get())
            d.flip(1)
            self.assertIn('原稿第 4 页',d.page_note.get())
            self.assertIn('背面',d.page_note.get())
            d.range.set('4,6')
            self.assertTrue(d.print_btn.instate(['disabled']))
            d.range.set('1-3')
            d.reset_defaults()
            self.assertEqual(d.strip.order,(1,2,3))
            self.assertEqual(d.strip.plan,plan)
            submit.assert_not_called()

    def test_help_buttons_open_local_guide(self):
        import local_help
        d=self.make_print_window()
        with patch.object(local_help.os,'startfile') as open_file:
            d.app.help_btn.invoke()
            d.help_btn.invoke()
            self.assertEqual(open_file.call_count,2)
            self.assertEqual(open_file.call_args.args[0],str(local_help.guide_path()))
            self.assertEqual(local_help.guide_path().suffix,'.html')

    def test_switch_files_during_prefetch(self):
        from pathlib import Path
        from threading import Event
        import file_print as fp
        d=self.make_print_window()
        sample=d.app.logo.data(format='png')
        entered=Event()
        allow=Event()
        def slow(path,n,bounds,plan=None):
            entered.set()
            allow.wait(4)
            return dict(count=2,image=sample,aspect=1.5,bounds=bounds)
        def prepare(path,folder,bounds,on_preview,plan=None):
            total=2 if path=='old.pdf' else 1
            return Path(folder)/path,dict(count=total,image=sample,aspect=.75,bounds=bounds,plan=plan)
        with patch.object(fp,'prepare',side_effect=prepare), patch.object(fp,'preview_page',side_effect=slow):
            try:
                d.load_file('old.pdf')
                self.pump_preview(d,entered.is_set)
                old=Path(d.folder.name)
                d.load_file('new.pdf')
                self.pump_preview(d,lambda:not d.pending)
                self.assertEqual(d.total,1)
                self.assertTrue(old.exists())
            finally:
                allow.set()
            self.pump_preview(d,lambda:not old.exists())
            self.assertEqual(d.source.name,'new.pdf')
            self.assertEqual(d.strip.aspects,[.75])
            self.assertEqual(set(d.strip.images),{1})

    def test_recent_log_matches_full_log(self):
        v = self.window()
        v.write_log('扫描完成\n第二行')
        v.open_log()
        v.log_window.attributes('-alpha',0.0)
        v.write_log('警告：示例')
        self.assertEqual(v.logbox.get('1.0','end'),v.log_view.get('1.0','end'))
        self.assertTrue(v.logbox.tag_ranges('warn'))
        self.assertTrue(v.logbox.tag_ranges('stamp'))
        v.close_log()

    def test_count_snapshot_stale_state(self):
        v = self.window()
        snapshot=app.DirectCount(1,'12:00:00',clients=(('192.168.88.2','02:00:00:00:00:02'),),
                                 local_ip='192.168.88.2')
        v.update_direct_count(snapshot)
        v.finish_direct_count('released')
        self.assertEqual(v.direct_count_text.get(),'0 / 5')
        self.assertIn('估计',v.direct_heading.cget('text'))
        v.mark_direct_count_unavailable()
        self.assertIn('上次',v.direct_count_detail.get())
        self.assertTrue(v.direct_details_btn.instate(['!disabled']))

    def test_compact_layout(self):
        v = self.window(1,900,650)
        self.assertTrue(v.compact)
        self.assertLess(v.switch_btn.winfo_rooty()+v.switch_btn.winfo_height(),v.progress.winfo_rooty())
        self.assertEqual(v.canvas.xview(),(0.,1.))
        self.assertLess(v.canvas.yview()[1],1.)
        v.canvas.yview_moveto(1)
        v.root.update()
        self.assertLess(v.logbox.winfo_rooty()+v.logbox.winfo_height(),v.progress.winfo_rooty())

    def test_scaling_and_long_ssid(self):
        for scale in (1,1.25,1.5,2):
            with self.subTest(scale=scale):
                v = self.window(scale, 900, 830)
                name='W'*32
                v.fill_rows([network(name)])
                v.update_printer_display(name+'  ·  未关联 / 未确认')
                v.tree.selection_set('0')
                v.root.update()
                line=v.hero.bbox(v.printer_line)
                self.assertLessEqual(line[2],v.query_btn.winfo_x())
                self.assertLess(line[3],v.hero.bbox(v.printer_note)[1])
                self.assertEqual(v.target_text.get(),name)
                self.assertTrue(v.refresh_btn.winfo_ismapped())
                self.assertEqual(v.canvas.xview(),(0.,1.))
                v.root.withdraw()


if __name__ == '__main__':
    unittest.main(verbosity=2)
