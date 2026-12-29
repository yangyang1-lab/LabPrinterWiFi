# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline document tests. No scanner, print queue or user documents are accessed."""
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import scan_pdf as scan


DEVICE=dict(name='HP M477fdw demo',id='offline-only')
SOURCES=[dict(source='Flatbed',duplex=False,colors=['Color','Grayscale'],sizes=['A4','A5','Full'],dpi=[200,300,600]),
         dict(source='Feeder',duplex=True,colors=['Color','Grayscale'],sizes=['A4','Letter','Full'],dpi=[200,300])]


def fake_page(action,output,**options):
    assert action=='scan'
    names=['original9.jpg','original10.jpg'] if options['source']=='Feeder' else ['flat.jpg']
    for name,color in zip(names,['blue','red']):
        Image.new('RGB',(124,175),color).save(Path(output)/name,'JPEG')
    return dict(files=names,width=8.5,height=11.7)


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=folder))
        self.folder=Path(folder)
        self.opts=dict(scannerId=DEVICE['id'],source='Feeder',paper='A4',color='Color',
                       dpi=300,both=True,device=DEVICE['name'],folder=folder)
        self.batch=scan.Batch(self.opts)
        self.addCleanup(self.batch.close)

    def test_scanner_selection(self):
        self.assertEqual(scan.scanner_index([],None),-1)
        self.assertEqual(scan.scanner_index([DEVICE],None),0)
        first={'name':'Office'}
        self.assertEqual(scan.scanner_index([first,DEVICE],None),1)
        self.assertEqual(scan.scanner_index([first,DEVICE],'Office'),0)
        self.assertEqual(scan.scanner_index([DEVICE,DEVICE],None),-1)

    def test_save_no_path_or_device_id_in_preferences(self):
        scan.save_settings(dict(self.opts,filename='do not store.pdf',pages=['private']))
        saved=scan.read_settings()
        self.assertEqual(saved,{k:self.opts[k] for k in scan.KEYS})
        self.assertNotIn('scannerId',saved)
        scan.preferences_path().write_text('{broken',encoding='utf8')
        self.assertEqual(scan.read_settings(),{})

    def test_bad_name_before_acquisition(self):
        for name in ('','..','a/b','..\\outside','COM1','nul.pdf','x?','a:b','a|b','.pdf','dir.'):
            with self.subTest(name=name), self.assertRaises(scan.ScanError):
                scan.target_path(str(self.folder),name)
        with self.assertRaises(scan.ScanError):
            scan.target_path('relative','scan')

    def test_feeder_order_color_size_and_pdf_name_conflict(self):
        with patch.object(scan.fp,'run_worker',side_effect=fake_page) as worker:
            self.batch.acquire()
        worker.assert_called_once()
        self.assertTrue(worker.call_args.kwargs['both'])
        self.assertEqual([x[0].name for x in self.batch.pages],['original9.jpg','original10.jpg'])
        self.assertEqual(self.batch.pages[0][1:],scan.PAPERS['A4'])
        colors=[]
        for data in self.batch.previews:
            with Image.open(io.BytesIO(data)) as image:
                r,g,b=image.getpixel((20,20))
                colors.append(r>b)
        self.assertEqual(colors,[False,True])
        target=scan.target_path(str(self.folder),'扫描结果.PDF')
        target.write_bytes(b'original')
        saved=self.batch.save(target)
        self.assertEqual(target.read_bytes(),b'original')
        self.assertEqual(saved.name,'扫描结果 (2).pdf')
        data=saved.read_bytes()
        self.assertTrue(data.startswith(b'%PDF-') and data.rstrip().endswith(b'%%EOF'))
        self.assertIn(b'/Count 2',data)
        self.assertEqual(data.count(b'/Subtype /Image'),2)
        self.assertFalse(list(self.folder.glob('*.tmp')))

    def test_second_batch_failure_keeps_first_page(self):
        self.batch.opts.update(source='Flatbed',both=False)
        with patch.object(scan.fp,'run_worker',side_effect=fake_page):
            self.batch.acquire()
        with patch.object(scan.fp,'run_worker',return_value={'files':['absent.jpg']}):
            with self.assertRaises(scan.ScanError):
                self.batch.acquire()
        self.assertEqual(len(self.batch.pages),1)
        self.assertEqual(len(self.batch.previews),1)
        self.assertTrue(self.batch.save(self.folder/'partial.pdf').exists())

    def test_cancel_does_not_publish(self):
        def cancel(action,output,**opts):
            self.batch.cancel()
            self.assertTrue((Path(output)/'cancel.flag').is_file())
            return dict(cancelled=True)
        with patch.object(scan.fp,'run_worker',side_effect=cancel), self.assertRaises(scan.Cancelled):
            self.batch.acquire()
        self.assertFalse(self.batch.pages)
        self.assertFalse(list(self.folder.glob('*.pdf')))

    def test_partial_or_external_images_are_rejected(self):
        for names in ([],['../outside.jpg'],['missing.jpg'],['a.jpg','a.jpg']):
            with patch.object(scan.fp,'run_worker',return_value=dict(files=names)), self.assertRaises(scan.ScanError):
                self.batch.acquire()
        self.assertFalse(self.batch.pages)

    def test_save_failed_or_cancelled_usable_after_retry(self):
        with patch.object(scan.fp,'run_worker',side_effect=fake_page):
            self.batch.acquire()
        target=self.folder/'retry.pdf'
        with patch.object(scan,'publish',side_effect=OSError), self.assertRaises(OSError):
            self.batch.save(target)
        self.assertFalse(target.exists())
        self.batch.cancel()
        with self.assertRaises(scan.Cancelled):
            self.batch.save(target)
        self.assertFalse(target.exists())
        self.assertFalse(list(self.folder.glob('*.tmp')))
        self.batch.stop.clear()
        self.assertTrue(self.batch.save(target).exists())
        raw=self.batch.pages[0][0]
        self.batch.close()
        self.assertFalse(raw.exists())


if __name__=='__main__':
    unittest.main()
