# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline document, template, history and network tests. Only use generated fixtures."""
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

import documents as docs
import file_print as fp
import preferences as prefs
from printer_ui import network_hint
import scan_pdf as scan
from test_print import CAPS,default
from test_scan import fake_page


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=str(self.folder)))
        self.img=self.folder/'front.png'
        image=Image.new('RGB',(150,100),'white')
        ImageDraw.Draw(image).rectangle((0,0,70,99),fill='red')
        image.save(self.img)
        self.original=self.folder/'report.pdf'
        c=Canvas(str(self.original))
        for s in ('Alpha','Beta','Gamma'):
            c.drawString(50,600,s)
            c.showPage()
        c.save()
        self.dest=self.folder/'out.pdf'

    def test_pdf_order_rotation_text_and_collision(self):
        before=self.original.read_bytes()
        output,n=docs.assemble([(self.original,'3,1',90),(self.img,'',0),(self.original,'2',0)],self.original,True)
        self.assertEqual(n,4)
        self.assertEqual(self.original.read_bytes(),before)
        self.assertEqual(output.name,'report (2).pdf')
        reader=PdfReader(output)
        self.assertEqual([p.rotation for p in reader.pages],[90,90,0,0])
        self.assertEqual([p.extract_text().strip() for p in reader.pages],['Gamma','Alpha','','Beta'])
        self.assertEqual(len(reader.pages[2].images),1)
        self.assertGreater(reader.pages[2].mediabox.width,reader.pages[2].mediabox.height)

    def test_split_order_and_no_overwrite(self):
        item=(self.original,'3,1',270)
        folder,n=docs.split_pages(item,self.folder)
        self.assertEqual(n,2)
        pages=sorted(folder.glob('*.pdf'))
        self.assertEqual(len(pages),2)
        self.assertEqual(PdfReader(pages[0]).pages[0].extract_text().strip(),'Gamma')
        self.assertEqual(PdfReader(pages[1]).pages[0].rotation,270)
        self.assertNotEqual(folder,docs.split_pages(item,self.folder)[0])
        with self.assertRaises(scan.ScanError):
            docs.split_pages((self.original,'16',0),self.folder)
        self.assertEqual(len(list(self.folder.glob('*拆分*'))),2)

    def test_extract_one_page(self):
        output,n=docs.assemble([(self.original,'2',180)],self.dest)
        self.assertEqual(n,1)
        self.assertEqual(PdfReader(output).pages[0].extract_text().strip(),'Beta')

    def test_bad_input_and_encryption_leave_no_partial_file(self):
        writer=PdfWriter()
        writer.add_blank_page(90,90)
        writer.encrypt('fixture')
        protected=self.folder/'locked.pdf'
        writer.write(str(protected))
        broken=self.folder/'broken.pdf'
        broken.write_bytes(b'%PDF-1.4\n%%EOF\n')
        for items in ([],[(protected,'',0)],[(broken,'',0)],[(self.original,'1',15)],
                      [(self.original,'',0),(self.img,'2',0)],[(self.original,'4',0)]):
            with self.subTest(items=items),self.assertRaises(scan.ScanError):
                docs.assemble(items,self.dest)
            self.assertFalse(self.dest.exists())
            self.assertFalse(list(self.folder.glob('*.tmp')))

    def test_cards_cropped_rotated_a4(self):
        front=(self.img,0,(0,0,.4,1))
        back=(self.img,180,(0,0,.4,1))
        self.assertEqual(docs.card_image(*front).getpixel((1,1)),(255,0,0))
        self.assertEqual(docs.card_image(*back).getpixel((1,1)),(255,255,255))
        output,n=docs.layout_cards([front,back],self.dest)
        self.assertEqual(n,1)
        page=PdfReader(output).pages[0]
        self.assertEqual(len(page.images),2)
        self.assertAlmostEqual(float(page.mediabox.width),210*72/25.4,places=2)
        self.assertAlmostEqual(float(page.mediabox.height),297*72/25.4,places=2)
        with self.assertRaises(scan.ScanError):
            docs.card_image(self.img,0,(0,0,.01,.01))

    def batch(self):
        batch=scan.Batch(dict(scannerId='demo',source='Feeder',dpi=300,both=True,color='Color',paper='A4'))
        self.addCleanup(batch.close)
        with patch.object(fp,'run_worker',side_effect=fake_page):
            batch.acquire()
        return batch

    def test_scan_rotations_and_full_resolution_not_thumbnail(self):
        b=self.batch()
        source,w,h=b.pages[0]
        content=source.read_bytes()
        b.edit(0,90)
        self.assertEqual(b.pages[0][1:],(h,w))
        with Image.open(b.pages[0][0]) as im:
            self.assertEqual(im.size,(175,124))
        b.edit(0,180)
        b.edit(0,'enhance')
        output=b.save(self.dest,compact=True)
        page=PdfReader(output).pages[0]
        self.assertGreater(page.mediabox.width,page.mediabox.height)
        self.assertEqual(source.read_bytes(),content)
        for _ in range(3):
            b.edit(0,'undo')
        self.assertEqual(b.pages[0],(source,w,h))

    def test_scan_move_delete_restore_and_append(self):
        b=self.batch()
        before=b.pages.copy(),b.previews.copy()
        self.assertEqual(b.edit(0,'right'),1)
        self.assertEqual(b.previews[1],before[1][0])
        b.edit(1,'delete')
        with self.assertRaises(scan.ScanError):
            b.edit(0,'delete')
        self.assertEqual(b.edit(0,'undo'),1)
        self.assertEqual(b.edit(1,'undo'),0)
        self.assertEqual((b.pages,b.previews),before)
        b.edit(0,180)
        with patch.object(fp,'run_worker',side_effect=fake_page):
            b.acquire()
        self.assertFalse(b.undo_stack)
        self.assertEqual(len(b.pages),4)
        self.assertEqual(len(PdfReader(b.save(self.dest)).pages),4)

    def test_blank_detection_never_deletes(self):
        b=self.batch()
        blank=io.BytesIO()
        Image.new('L',(100,160),250).save(blank,'JPEG')
        b.previews[0]=blank.getvalue()
        self.assertEqual(b.blanks(),[0])
        self.assertEqual(len(b.pages),2)

    def test_custom_preset_is_scoped_no_job_fields(self):
        s=dict(default(),range='2-3',path='sensitive',nativeDuplex=True)
        prefs.update_preset('printer one','example',s)
        item=prefs.presets('printer one')['example']
        self.assertEqual(set(item),{*fp.FIELDS,*fp.FIXED,'mode','copies'})
        self.assertFalse(prefs.presets('printer two'))
        self.assertFalse(fp.options(CAPS,item)[3])
        prefs.update_preset('printer one','example')
        self.assertFalse(prefs.presets('printer one'))
        for name in ('  ','a'*25,'a\nb'):
            with self.assertRaises(fp.PrintError):
                prefs.update_preset('printer one',name,s)

    def test_builtin_templates_respect_driver(self):
        examples=list(prefs.templates(CAPS,'XPS'))
        self.assertEqual(examples[1][1]['duplex'],'TwoSidedLongEdge')
        self.assertEqual(examples[2][1]['orientation'],'Landscape')
        no_sides=dict(CAPS,duplex=[],gdiDuplex=list(fp.SIDES))
        self.assertTrue(all(not s for _,s in prefs.templates(no_sides,'XPS')))
        self.assertTrue(all(s for _,s in prefs.templates(no_sides,'GDI')))

    def test_history_opt_in_limit_and_clear(self):
        prefs.record('打印',self.img,'1 页')
        self.assertEqual(prefs.history(),(False,[]))
        path=fp.preferences_path().with_name('history.json')
        self.assertFalse(path.exists())
        prefs.set_history(True)
        for i in range(52):
            prefs.record('扫描',self.folder/f'{i}.pdf','2 页')
        enabled,rows=prefs.history()
        self.assertTrue(enabled)
        self.assertEqual(len(rows),50)
        self.assertEqual(rows[0][2],'51.pdf')
        self.assertNotIn(self.folder.name,path.read_text('utf8'))
        prefs.set_history(False)
        self.assertNotIn('51.pdf',path.read_text('utf8'))
        path.write_text('{broken','utf8')
        self.assertEqual(prefs.history(),(False,[]))

    def test_network_match_and_stale(self):
        self.assertIn('同名',network_hint('Office','Office',2))
        self.assertIn('不同',network_hint('Office','office',2))
        self.assertIn('有线',network_hint('Office','Lab',2,True))
        self.assertIn('过期',network_hint('Office','Office',301))
        self.assertIn('未识别',network_hint('Lab','',0))
        self.assertIn('直连',network_hint('Lab','',0,direct=True))
