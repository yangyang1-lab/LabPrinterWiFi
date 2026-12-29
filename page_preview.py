# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Virtual document canvas. All Tk image creation is confined to the UI thread."""
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import math
import tkinter as tk

import file_print as fp
from ui_art import CARD, MUTED, AMBER


def fitted_size(aspect, bounds):
    # Match Source.Preview, including its per-page memory cap.
    w,h=bounds
    height=min(h,w/aspect,4608,4608/aspect,math.sqrt(10_000_000/aspect))
    return max(1,round(height*aspect)),max(1,round(height))


class PageStrip:
    def __init__(self, box, px, font, on_page):
        self.box,self.p,self.font,self.on_page=box,px,font,on_page
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='LabPreview')
        self.order=()
        self.plan=None
        self.original=[]
        self.request=None
        self.source=None
        self.bounds=None
        self.aspects=[]
        self.sizes=[]
        self.tops=[]
        self.drawn=set()
        self.images={}
        self.failed=set()
        self.wanted=[]
        self.current=1
        self.direction=1
        self.region=(0,0)
        self.viewport=(0,0)
        self.wheel_id=None
        self.destination=0

    def clear(self,folder=None):
        self.stop_wheel()
        # A file can be replaced while the worker reads its private snapshot.
        # Retire it after that read, without blocking Tk or crossing documents.
        if self.request:
            future=self.request[0]
            self.request=None
            future.cancel()
            if folder:
                future.add_done_callback(lambda _,tmp=folder:tmp.cleanup())
        elif folder:
            folder.cleanup()
        self.source=self.bounds=None
        self.order=()
        self.plan=None
        self.original=[]
        self.aspects=[]
        self.sizes=[]
        self.tops=[]
        self.wanted=[]
        self.images.clear()
        self.failed.clear()
        self.drawn.clear()
        self.box.delete('all')
        self.current=self.direction=1

    def close(self):
        self.pool.shutdown(wait=False,cancel_futures=True)

    def decode(self,result):
        return tk.PhotoImage(master=self.box,data=result['image'],format=result.get('format','png'))

    def open(self,result,path):
        photo=self.decode(result)
        count=result['count']
        if not 1<=count<=100000:
            raise fp.PrintError('文件页数无效或过多。')
        self.source=str(path) if path and result.get('bounds') else None
        aspect=result.get('aspect') or photo.width()/photo.height()
        self.plan=result.get('plan')
        self.order=tuple(range(1,count+1))
        self.aspects=result.get('aspects') or [aspect]*count
        self.original=self.aspects.copy()
        self.images[1]=photo
        self.bounds=result.get('bounds') or (photo.width(),photo.height())
        self.layout(self.bounds,reset=True)

    def configure_job(self,plan,pages):
        """Index the viewport by print position and the source by original page."""
        if not self.source or not pages:
            return
        pages=tuple(pages)
        reordered=pages!=self.order
        if not reordered and plan==self.plan:
            return
        cached={self.order[n-1]:photo for n,photo in self.images.items()} if plan==self.plan else {}
        self.images={n:cached[src] for n,src in enumerate(pages,1) if src in cached}
        self.failed.clear()
        self.plan=plan
        self.order=pages
        if reordered:
            self.current=1
            self.direction=1
        if plan:
            self.aspects=[plan[0][0]/plan[0][1]]*len(pages)
        else:
            self.aspects=[self.original[n-1] for n in pages]
        self.layout(self.bounds,reset=reordered)

    def layout(self,bounds,reset=False):
        if not self.aspects:
            return
        box=self.box
        w,h=box.winfo_width(),box.winfo_height()
        self.viewport=w,h
        i=self.current-1
        if not reset:
            # Keep the reading position when the preview is resized or magnified.
            old_height=self.sizes[i][1]
            fraction=max(0,(box.canvasy(0)-self.tops[i])/old_height)
            old_x=box.xview()[0]
        if bounds!=self.bounds:
            self.images.clear()
            self.failed.clear()
            self.bounds=bounds
        self.sizes=[fitted_size(a,bounds) for a in self.aspects]
        gap=self.p(18)
        y=max(gap//2,(h-self.sizes[0][1])//2)
        self.tops=[]
        for _,ph in self.sizes:
            self.tops.append(y)
            y+=ph+gap
        sw=max(w,max(pw for pw,_ in self.sizes)+self.p(14))
        sh=max(h,y-gap+max(gap//2,(h-self.sizes[-1][1])//2))
        self.region=sw,sh
        box.delete('all')
        self.drawn.clear()
        box.configure(scrollregion=(0,0,sw,sh),cursor='fleur' if sw>w or sh>h else 'arrow')
        box.xview_moveto(0 if reset else old_x)
        self.jump(i+1,0 if reset else fraction)

    def jump(self,n,fraction=0):
        if not 1<=n<=len(self.tops):
            return
        self.stop_wheel()
        page_height=self.sizes[n-1][1]
        if page_height<=self.box.winfo_height():
            fraction=0
        pad=max(self.p(9),(self.box.winfo_height()-page_height)//2)
        self.box.yview_moveto((self.tops[n-1]+(fraction*page_height if fraction else -pad))/self.region[1])
        self.refresh(force=True)

    def stop_wheel(self):
        if self.wheel_id is not None:
            self.box.after_cancel(self.wheel_id)
            self.wheel_id=None

    def wheel(self,pixels):
        # Merge wheel bursts into one target, with no backlog at either boundary.
        current=self.box.canvasy(0)
        if self.wheel_id is None or (self.destination-current)*pixels<0:
            self.destination=current
        limit=max(0,self.region[1]-self.box.winfo_height())
        self.destination=min(limit,max(0,self.destination+pixels))
        if self.wheel_id is None:
            self.move_step()

    def move_step(self):
        self.wheel_id=None
        remaining=round(self.destination-self.box.canvasy(0))
        if remaining:
            delta=remaining if abs(remaining)<4 else round(remaining*0.44)
            self.box.yview_scroll(delta,'units')
            if delta!=remaining:
                self.wheel_id=self.box.after(12,self.move_step)

    def page_at(self,y):
        return max(1,bisect_right(self.tops,y+self.p(9)))

    def refresh(self,force=False):
        if not self.tops:
            return
        top=self.box.canvasy(0)
        height=self.box.winfo_height()
        n=self.page_at(top+height/2)
        if self.current!=n or force:
            if n!=self.current:
                self.direction=1 if n>self.current else -1
            self.current=n
            self.on_page(n,*self.sizes[n-1])
        first,last=self.page_at(top),self.page_at(top+height)
        visible=set(range(first,last+1))
        # Only render visible pages and the closest neighbours. Limit retained
        # offscreen pixels even when viewing very large pages in fit-width mode.
        order=sorted(visible,key=lambda page:abs(page-n))
        pixels=sum(self.sizes[k-1][0]*self.sizes[k-1][1] for k in order)
        for step in (1,-1,2,-2):
            k=n+step*self.direction
            if 1<=k<=len(self.tops) and k not in visible:
                w,h=self.sizes[k-1]
                if pixels+w*h<=30_100_000:
                    order.append(k)
                    pixels+=w*h
        self.wanted=order
        # Keep neighbours on the canvas so scrolling reveals their existing pixels.
        drawn=visible | {k for k in (first-1,last+1) if k in order}
        for old in self.drawn-drawn:
            self.box.delete('sheet'+str(old))
        for page in drawn-self.drawn:
            self.paint(page)
        self.drawn=drawn
        for old in list(self.images):
            if old not in order:
                del self.images[old]
        self.schedule()

    def paint(self,n):
        tag='sheet'+str(n)
        self.box.delete(tag)
        w,h=self.sizes[n-1]
        x=(self.region[0]-w)//2
        y=self.tops[n-1]
        self.box.create_rectangle(x-1,y-1,x+w+1,y+h+1,fill=CARD,outline='#D7DFEC',tags=tag)
        if n in self.images:
            self.box.create_image(x,y,image=self.images[n],anchor='nw',tags=tag)
        else:
            error=n in self.failed
            src=self.order[n-1]
            text=f'第 {src} 页预览失败，点击重试' if error else f'正在载入第 {src} 页…'
            self.box.create_text(x+w/2,y+min(h/2,self.box.winfo_height()/2),text=text,
                                 font=(self.font,10),fill=AMBER if error else MUTED,tags=tag)

    def retry(self,y):
        n=self.page_at(self.box.canvasy(y))
        if n in self.failed:
            self.failed.remove(n)
            self.paint(n)
            self.schedule()

    def schedule(self):
        if not self.source or self.request:
            return
        for n in self.wanted:
            if n not in self.images and n not in self.failed:
                src=self.order[n-1]
                future=self.pool.submit(fp.preview_page,self.source,src,self.bounds,plan=self.plan)
                self.request=(future,n,self.bounds,self.plan,src)
                return

    def poll(self):
        if not self.request:
            return
        future,n,bounds,plan,src=self.request
        if not future.done():
            return
        self.request=None
        if bounds==self.bounds and plan==self.plan and n in self.wanted and self.order[n-1]==src:
            try:
                result=future.result()
                self.images[n]=self.decode(result)
                aspect=result.get('aspect')
                if not plan and aspect and abs(aspect-self.aspects[n-1])>0.00001:
                    # Very long PDFs discover mixed page sizes lazily.
                    self.aspects[n-1]=aspect
                    self.original[src-1]=aspect
                    self.layout(bounds)
                    return
            except (fp.PrintError,tk.TclError,OSError,ValueError,KeyError):
                self.failed.add(n)
            if n in self.drawn:
                self.paint(n)
        self.schedule()
