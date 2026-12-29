# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline tests, with the final Windows queue write always mocked."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import file_print as fp


CAPS=dict(printer=fp.M477,duplex=['OneSided','TwoSidedLongEdge','TwoSidedShortEdge'],
          color=['Color','Grayscale','Monochrome'],paper=['NorthAmericaLetter','ISOA4'],
          source=['AutoSelect'],media=['Plain','Label'],quality=['Normal','Draft'],copies=999)


def default():
    return dict(printer=fp.M477,**fp.options(CAPS,{})[1])


class FilePrintTests(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,{'LOCALAPPDATA':str(self.tmp)}))

    def test_auto_pick_exact_only(self):
        self.assertEqual(fp.select_queue(['Fax',fp.M477,'HP M477 copy'],{}),fp.M477)
        self.assertFalse(fp.select_queue(['Fax','HP M477 a','HP M477 b'],{}))
        self.assertFalse(fp.select_queue(['Fax'],default()))

    def test_preview_uses_driver_paper_and_margins(self):
        caps=dict(CAPS,sizes={'ISOA4':[800,1100],'ISOA5':[560,800]},
                  sheet=[800,1100,12,17,776,1066])
        sheet,color,quality=fp.preview_plan(caps,default())
        self.assertEqual(sheet,tuple(caps['sheet']))
        self.assertEqual((color,quality),('Grayscale','Normal'))
        view=dict(default(),orientation='Landscape',color='Color',paper='ISOA5',quality='Draft')
        self.assertEqual(fp.preview_plan(caps,view),((800,560,17,12,766,536),'Color','Draft'))

    def test_embedded_offline_guide_and_refresh(self):
        import local_help
        import sys
        source=local_help.guide_path()
        html=source.read_text(encoding='utf-8')
        self.assertNotIn('PadLink',html)
        self.assertNotIn('src="https:',html)
        self.assertIn('0x800704C7',html)
        self.assertEqual(html.count('class="chapter"'),11)
        self.assertIn('href="#tools"',html)
        self.assertIn('id="tools"',html)
        for topic in ('证件排版','扫描后整理','打印预设','按页拆分','本地记录'):
            self.assertIn(topic,html)
        self.assertIn('id="scanning"',html)
        self.assertIn('连续扫描多页',html)
        with patch.object(sys,'frozen',True,create=True):
            cached=local_help.guide_path()
            self.assertTrue(cached.is_relative_to(self.tmp))
            self.assertEqual(cached.read_bytes(),source.read_bytes())
            cached.write_text('old',encoding='utf-8')
            self.assertEqual(local_help.guide_path().read_bytes(),source.read_bytes())

    def test_profile_round_trip_private(self):
        profile=dict(default(),duplex='TwoSidedShortEdge',copies=3,color='Color',order='Reverse',
                     quality='Draft',orientation='Landscape')
        fp.save_preferences(dict(profile,path='Private.docx',pages=[3,2,1],preview='Private'))
        self.assertEqual(fp.read_preferences(),profile)
        self.assertNotIn('Private',fp.preferences_path().read_text(encoding='utf-8'))
        fp.save_preferences(default())
        self.assertEqual(fp.read_preferences(),default())

    def test_bad_preferences(self):
        self.assertEqual(fp.read_preferences(),{})
        path=fp.preferences_path()
        path.parent.mkdir()
        path.write_text('[]')
        with self.assertRaises(fp.PrintError):
            fp.read_preferences()

    def test_legacy_hp_profile_migrates_without_reset(self):
        profile=dict(default(),color='Color',copies=3,duplex='TwoSidedShortEdge',quality='Draft')
        del profile['mode']
        fp.save_preferences(profile)
        saved=fp.read_preferences()
        self.assertNotIn('mode',saved)
        _,values,_,changed=fp.options(CAPS,saved)
        self.assertFalse(changed)
        self.assertEqual(dict(values,printer=fp.M477),dict(profile,mode='GDI'))

    def test_backend_selection_and_memory(self):
        self.assertEqual(fp.default_mode('hp M477fdw (copy)'), 'GDI')
        self.assertEqual(fp.default_mode('Microsoft Print to PDF'),'XPS')
        profile=dict(default(),mode='XPS')
        fp.save_preferences(profile)
        self.assertEqual(fp.options(CAPS,fp.read_preferences())[1]['mode'],'XPS')
        with patch.object(fp,'run_worker') as run:
            fp.submit(self.tmp/'file.png',profile,[1])
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs['mode'],'XPS')

    def test_invalid_mode_never_submits(self):
        with patch.object(fp,'run_worker') as run:
            with self.assertRaises(fp.PrintError):
                fp.submit(self.tmp/'x.pdf',dict(default(),mode='bad'),[1])
            run.assert_not_called()

    def test_cancelled_keeps_stage_and_never_retries(self):
        message='GDI · 创建打印任务，Windows 返回“已取消” (0x800704C7)。未提交打印。'
        with patch.object(fp,'worker_path',return_value=Path(__file__)), patch.object(fp.subprocess,'run') as run:
            run.return_value.stdout=json.dumps({'error':message}).encode()
            run.return_value.returncode=1
            with self.assertRaises(fp.PrintError) as caught:
                fp.submit(self.tmp/'file.png',default(),[1])
            run.assert_called_once()
            self.assertEqual(str(caught.exception),message)
            self.assertEqual(json.loads(run.call_args.kwargs['input'])['mode'],'GDI')

    def test_driver_options(self):
        values,profile,maximum,changed=fp.options(CAPS,{})
        self.assertEqual(maximum,99)
        self.assertEqual(profile['paper'],'ISOA4')
        self.assertEqual(profile['color'],'Grayscale')
        self.assertEqual(profile['duplex'],'OneSided')
        self.assertNotIn('High',values['quality'])
        self.assertFalse(changed)
        self.assertEqual(values['orientation'],['Portrait','Landscape'])
        self.assertEqual(values['duplex'],['OneSided','TwoSidedShortEdge','TwoSidedLongEdge'])
        self.assertEqual(values['order'],['Forward','Reverse'])
        self.assertEqual(values['color'],['Grayscale','Color'])
        self.assertEqual([fp.LABELS[profile[k]] for k in ('orientation','duplex','order','source','media','color')],
                         ['纵向','无','从前向后','自动选择','普通纸','黑白'])

    def test_old_auto_becomes_portrait_without_losing_copies(self):
        _,values,_,changed=fp.options(CAPS,dict(default(),orientation='Auto',copies=2))
        self.assertTrue(changed)
        self.assertEqual((values['orientation'],values['copies']),('Portrait',2))

    def test_fitted_preview_is_local_and_temporary(self):
        def render(action,**options):
            self.assertEqual(action,'preview')
            self.assertEqual((options['viewWidth'],options['viewHeight']),(1920,1440))
            Path(options['output']).write_bytes(b'test')
            return {'count':5}
        with patch.object(fp,'run_worker',side_effect=render) as run:
            data=fp.preview_page('source.pdf',3,(1920,1440))
            self.assertEqual(data,dict(count=5,image=b'test',bounds=(1920,1440)))
            self.assertFalse(Path(run.call_args.kwargs['output']).exists())
            run.assert_called_once()

    def test_unsupported_settings(self):
        values,profile,maximum,changed=fp.options(dict(CAPS,duplex=[],copies=1),
            dict(default(),duplex='TwoSidedLongEdge',copies=2))
        self.assertTrue(changed)
        self.assertEqual(profile['duplex'],'')
        self.assertEqual(profile['copies'],1)

    def test_pcl_native_fallback_and_tray(self):
        caps=dict(CAPS,printer='Lab',driver='HP Color LaserJet Pro MFP M477 PCL 6',
                  duplex=[],gdiDuplex=list(fp.SIDES),source=['Manual'],quality=[])
        values,profile,_,_=fp.options(caps,{})
        self.assertEqual(profile['mode'],'GDI')
        self.assertEqual(values['duplex'],list(fp.SIDES))
        self.assertEqual(profile['duplex'],'OneSided')
        self.assertEqual(profile['source'],'')
        self.assertEqual(values['source'],['','Manual'])
        self.assertEqual(fp.options(caps,dict(profile,source='Manual'))[1]['source'],'Manual')
        self.assertEqual(fp.options(caps,dict(profile,mode='XPS'))[0]['duplex'],[''])
        self.assertIn('GDI',fp.duplex_note(caps,'XPS'))

    def test_no_invented_duplex_unit(self):
        caps=dict(CAPS,duplex=[],duplexFlag=0,gdiDuplex=['OneSided'])
        values,profile,_,changed=fp.options(caps,dict(default(),duplex='TwoSidedLongEdge'))
        self.assertTrue(changed)
        self.assertEqual(values['duplex'],['OneSided'])
        self.assertEqual(profile['duplex'],'OneSided')
        self.assertIn('不可用',fp.duplex_note(caps,'GDI'))

    def test_validation_never_sends_job_and_flag_not_cached(self):
        profile=dict(default(),nativeDuplex=True,duplex='TwoSidedShortEdge')
        with patch.object(fp,'run_worker') as run:
            fp.validate_settings(profile)
            run.assert_called_once_with('validate',**fp.worker_settings(profile))
            self.assertNotIn('path',run.call_args.kwargs)
            self.assertTrue(run.call_args.kwargs['nativeDuplex'])
            run.reset_mock()
            fp.submit('file.pdf',profile,[1,2])
            self.assertTrue(run.call_args.kwargs['nativeDuplex'])
            self.assertEqual(run.call_args.args[0],'print')
            with self.assertRaises(fp.PrintError):
                fp.submit('file.pdf',dict(profile,mode='XPS'),[1,2])
            self.assertEqual(run.call_count,1)
        fp.save_preferences(profile)
        saved=fp.read_preferences()
        self.assertEqual(saved['duplex'],'TwoSidedShortEdge')
        self.assertNotIn('nativeDuplex',saved)

    def test_open_exact_queue_properties(self):
        name='HP Color LaserJet Pro MFP M477 PCL 6'
        with patch.object(fp.subprocess,'Popen') as start:
            fp.open_properties(name)
            self.assertEqual(start.call_args.args[0][1:],['printui.dll,PrintUIEntry','/p','/n',name])
            with self.assertRaises(fp.PrintError):
                fp.open_properties('bad"name')
            self.assertEqual(start.call_count,1)

    def test_ranges(self):
        self.assertEqual(fp.page_numbers('',3),[1,2,3])
        self.assertEqual(fp.page_numbers('1，3-5',6,True),[5,4,3,1])
        for invalid in ('1-0','0','2-1','1,2,2','3-5,5','1-6','1,','1.5','-1','A'):
            with self.assertRaises(fp.PrintError):
                fp.page_numbers(invalid,5)

    def test_snapshot_and_no_print_from_preview(self):
        original=self.tmp/'文件.pdf'
        original.write_bytes(b'sample')
        with patch.object(fp,'run_worker',return_value={'count':1}) as run:
            path,preview=fp.prepare(original,self.tmp)
            original.write_bytes(b'edit')
            self.assertEqual(path.read_bytes(),b'sample')
            run.assert_called_once_with('preview',path=str(path),page=1)

    def test_office_conversion_no_implicit_print(self):
        for suffix in fp.OFFICE:
            original=self.tmp/('报告'+suffix)
            original.touch()
            with patch.object(fp,'run_worker') as run:
                path,_=fp.prepare(original,self.tmp)
                self.assertEqual(path.suffix,'.pdf')
                self.assertEqual([c.args[0] for c in run.call_args_list],['office','preview'])

    def test_single_submission(self):
        with patch.object(fp,'run_worker',side_effect=fp.PrintError('uncertain')) as run:
            with self.assertRaises(fp.PrintError):
                fp.submit(self.tmp/'x.pdf',default(),[1,3])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0],'print')
            self.assertEqual(run.call_args.kwargs['printer'],fp.M477)
            self.assertEqual(run.call_args.kwargs['mode'],'GDI')
            self.assertEqual(run.call_args.kwargs['pages'],[1,3])
            self.assertNotIn('order',run.call_args.kwargs)


if __name__=='__main__':
    unittest.main()
