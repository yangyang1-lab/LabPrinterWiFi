# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Original vector artwork rendered at the window's DPI by Tk 9."""
import tkinter as tk

BG = '#F3F6FB'
CARD = '#FFFFFF'
INK = '#16243D'
MUTED = '#5D6D87'
LINE = '#E1E7F1'
BLUE = '#315ADD'
GREEN = '#087C60'
AMBER = '#AD5C0A'
RED = '#BC3849'
HERO = '#284BC9'


def svg(root, width, height, body, scale=1):
    data = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">{body}</svg>')
    return tk.PhotoImage(master=root, data=data, format=('svg', '-scale', scale))


# Top-down loading guides. Their labels are native Tk text so they stay legible
# at Windows display scales where embedded SVG fonts aren't supported.
_BED = """
<defs>
 <linearGradient id="ice" x1="0" y1="0" x2="0.7" y2="1">
  <stop stop-color="#B5DCEE"/><stop offset="1" stop-color="#E4F5FF"/>
 </linearGradient>
 <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">
  <stop stop-color="white"/><stop offset="1" stop-color="#DCE6F7"/>
 </linearGradient>
</defs>
<rect x="71" y="36" width="280" height="193" rx="22" fill="#D9E3F5"/>
<rect x="73" y="32" width="274" height="191" rx="18" fill="#AABFDE"/>
<rect x="73" y="26" width="274" height="188" rx="17" fill="url(#rim)" stroke="#AABFDD" stroke-width="1.5"/>
<rect x="113" y="17" width="54" height="16" rx="5" fill="#758EB3"/>
<rect x="253" y="17" width="54" height="16" rx="5" fill="#758EB3"/>
<path d="M120 23h40M260 23h40" stroke="#A8BCDE" stroke-width="3" stroke-linecap="round"/>
<rect x="90" y="43" width="240" height="153" rx="4" fill="#849FCA"/>
<rect x="95" y="48" width="230" height="143" rx="2" fill="url(#ice)"/>
<path d="M317 48h8v23L205 191h-31zM325 86v9l-96 96h-9z" fill="white" opacity=".66"/>
<path d="M86 74v106M135 39h187" stroke="#A7BCDA" stroke-width="4" stroke-dasharray="1 6"/>
<path d="M99 51h167v103l-17 17H99z" fill="#729AC2" opacity=".34"/>
<path d="M95 48h168v101l-18 18H95z" fill="white" stroke="#C5D7ED"/>
<path d="M245 167v-18h18z" fill="#E6EEFF" stroke="#C5D7ED" stroke-linejoin="round"/>
<path d="M95 75V48h28" fill="none" stroke="#00A387" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M81 34h10v10z" fill="#087C60"/>
<path d="M164 118l-41-41m0 18V77h18" fill="none" stroke="#00A387" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M44 46l16 16h34" fill="none" stroke="#07836F" stroke-width="1.8" stroke-linecap="round"/>
<circle cx="95" cy="62" r="4" fill="#07836F" stroke="white" stroke-width="1.4"/>
<path d="M215 105h66l21-21h75" fill="none" stroke="#4F75D8" stroke-width="1.6" stroke-linejoin="round"/>
<circle cx="215" cy="105" r="4" fill="#4265CF" stroke="white" stroke-width="1.5"/>
<path d="M180 205h60" stroke="#A7BEDF" stroke-width="4" stroke-linecap="round"/>
"""

_ADF = """
<defs>
 <linearGradient id="shell" x1="0" y1="0" x2="0" y2="1">
  <stop stop-color="#FFFFFF"/><stop offset="1" stop-color="#D5E2F8"/>
 </linearGradient>
</defs>
<path d="M104 58h212l-8 117q-1 9-10 9H122q-9 0-10-9z" fill="#D3DEF3"/>
<path d="M106 57h208l-8 114q-1 8-9 8H123q-8 0-9-8z" fill="#DCE7FA" stroke="#B6CBE7" stroke-width="1.6"/>
<rect x="76" y="16" width="268" height="66" rx="16" fill="#B6CBE9"/>
<rect x="76" y="10" width="268" height="66" rx="16" fill="url(#shell)" stroke="#ACC1DF" stroke-width="1.5"/>
<path d="M97 53q0-8 9-8h208q9 0 9 8v21H97z" fill="#4C658B"/>
<rect x="105" y="52" width="210" height="20" rx="3" fill="#233D69"/>
<rect x="140" y="48" width="30" height="11" rx="3" fill="#849DC4"/>
<rect x="250" y="48" width="30" height="11" rx="3" fill="#849DC4"/>
<path d="M97 29h36" stroke="#CAD9ED" stroke-width="5" stroke-linecap="round"/>
<circle cx="321" cy="28" r="4" fill="#13B595"/>
<path d="M150 78h120l11 150H139z" fill="#D4DFF2"/>
<path d="M149 77h122l8 147H141z" fill="white" stroke="#B6C9E4" stroke-width="1.2"/>
<path d="M149 73h122l6 146H143z" fill="#F4F8FF" stroke="#A7BDE1" stroke-width="1.2"/>
<path d="M149 69h122l4 145H145z" fill="white" stroke="#9DB7E4" stroke-width="1.4"/>
<path d="M150 70h120" stroke="#00A78D" stroke-width="4" stroke-linecap="round"/>
<path d="M163 124h94M163 134h86M163 144h94M163 154h65M163 170h94M163 180h80"
      fill="none" stroke="#B5C7E8" stroke-width="4" stroke-linecap="round"/>
<path d="M200 200h20" stroke="#9CB1D9" stroke-width="3" stroke-linecap="round"/>
<path d="M210 86V21m-15 16l15-16 15 16" fill="none" stroke="white" stroke-width="12" stroke-linejoin="round" stroke-linecap="round"/>
<path d="M210 86V21m-15 16l15-16 15 16" fill="none" stroke="#03A88B" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"/>
<path d="M121 103h25v50h-25q-5 0-5-5v-40q0-5 5-5zM299 103h-25v50h25q5 0 5-5v-40q0-5-5-5z" fill="#8CAADC"/>
<rect x="137" y="99" width="11" height="58" rx="4" fill="#456BCE"/>
<rect x="272" y="99" width="11" height="58" rx="4" fill="#456BCE"/>
<path d="M121 116v24m5-24v24m5-24v24m158-24v24m5-24v24m5-24v24" stroke="#D5E4FF" stroke-width="2"/>
<path d="M42 51l13 12h58" fill="none" stroke="#4F75D8" stroke-width="1.6" stroke-linejoin="round"/>
<circle cx="113" cy="63" r="4" fill="#4265CF" stroke="white" stroke-width="1.5"/>
<path d="M253 70l39 21h83" fill="none" stroke="#07836F" stroke-width="1.8" stroke-linejoin="round"/>
<circle cx="253" cy="70" r="4" fill="#07836F" stroke="white" stroke-width="1.5"/>
<path d="M252 201h45l17-16h39" fill="none" stroke="#4F75D8" stroke-width="1.6" stroke-linejoin="round"/>
<circle cx="252" cy="201" r="4" fill="#4265CF" stroke="white" stroke-width="1.5"/>
"""


class PaperGuide:
    """DPI-aware schematic with a single cached raster per source at the current size."""
    def __init__(self,canvas,family,scale):
        self.canvas=canvas
        self.family=family
        self.scale=scale
        self.images={}

    def draw(self,source,w,h):
        if w<40 or h<40:
            return
        feeder=source=='Feeder'
        title='正面朝上，纸张顶端先进' if feeder else '文字面朝下，对齐左上角'
        subtitle='第一页放在最上面，导纸板轻贴纸张两侧。' if feeder else '将有字的一面贴在玻璃上，再轻轻合上盖板。'
        labels=([(41,35,'进纸口',BLUE),(374,75,'页首',GREEN),(352,169,'页脚',BLUE),
                 (210,103,'文件标题',INK)] if feeder else
                [(44,30,'定位角',GREEN),(374,68,'背面',BLUE)])
        font_scale=min(self.scale,w/323,h/208)
        text_h=round(69*font_scale)
        factor=min(w/440,(h-text_h)/235,self.scale*1.28)
        if factor<=0:
            return
        factor=round(factor,3)
        if self.images.get(source,(None,))[0]!=factor:
            self.images[source]=(factor,svg(self.canvas,420,235,_ADF if feeder else _BED,factor))
        pic=self.images[source][1]
        left=(w-pic.width())//2
        top=max(0,(h-pic.height()-text_h)//2)
        self.canvas.create_image(left,top,anchor='nw',image=pic,tags=('placement',source))
        def label(x,y,text,size,color,bold=True):
            font=(self.family,-max(1,round(size)),'bold' if bold else 'normal')
            self.canvas.create_text(round(x),round(y),text=text,font=font,fill=color,tags=('placement',source))
        for x,y,text,color in labels:
            label(left+x*factor,top+y*factor,text,max(13*font_scale,14*factor),color)
        base=top+pic.height()
        label(w/2,base+22*font_scale,title,18*font_scale,INK)
        label(w/2,base+49*font_scale,subtitle,13*font_scale,MUTED,False)


def brand(root, size):
    return svg(root, 48, 48, """
    <defs><linearGradient id="b" x1="0%" y1="0%" x2="85%" y2="100%">
    <stop stop-color="#5790FF"/><stop offset="1" stop-color="#243DCE"/></linearGradient></defs>
    <rect x="1" y="1" width="46" height="46" rx="13" fill="url(#b)"/>
    <path d="M15 16V10Q15 9 16 9H32Q33 9 33 10V16Z" fill="white"/>
    <path d="M12 18H36Q40 18 40 22V30Q40 33 37 33H35V26H13V33H11Q8 33 8 30V22Q8 18 12 18Z" fill="white"/>
    <path d="M16 29H32V38H16Z" fill="#C2F3FF"/>
    <path d="M19 32H29M19 35H26" stroke="#3861DB" stroke-width="1.5" stroke-linecap="round"/>
    <circle cx="34.5" cy="22" r="1.8" fill="#1856CE"/>""", size/48)


GLYPHS = {
    'scanner': '<path d="M4 4l16 5M5 11h14l3 5v3.5H2V16zM2 16h20M6 13.5h8M18 13.5h.5"/>',
    'activity': '<rect x="2" y="3" width="20" height="18" rx="4"/><path d="M6 13h3l2-5 3 8 2-5h2"/>',
    'toner': '<path d="M12 2Q4 11 4 14a8 8 0 0 0 16 0q0-3-8-12ZM8 14q0 3 3 4"/>',
    'trays': '<path d="M6 10V3h12v7M5 9 2 15v5h20v-5l-3-6M2 15h6l1 2h6l1-2h6M9 7h6"/>',
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4.5 2.6q-1.5.7-1.5 2.3M12 17h.01"/>',
    'print': '<path d="M6 9V3h12v6M6 17H3V9h18v8h-3M6 14h12v7H6zM17 11.5h1"/>',
    'folder': '<path d="M2 19V5q0-1 1-1h6l3 3h8v3M3 20l3-10h16l-3 10H3Z"/>',
    'page': '<path d="M5 2h9l5 5v15H5ZM14 2v6h5M9 13h6M9 17h4"/>',
    'settings': '<path d="M3 6h5m4 0h9M3 12h12m4 0h2M3 18h3m4 0h11"/><circle cx="10" cy="6" r="2"/><circle cx="17" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>',
    'refresh': '<path d="M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5"/>',
    'query': '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
    'wifi': '<path d="M2 8Q12-1 22 8M5.5 12Q12 6 18.5 12M9 16Q12 13 15 16"/><circle cx="12" cy="19.5" r=".8"/>',
    'lan': '<rect x="2.5" y="3" width="19" height="13" rx="2"/><path d="M12 16v5m-6 0h12M8 10h2l2-3 2 5 1-2h2"/>',
    'devices': '<rect x="2" y="3.5" width="15" height="12" rx="2"/><path d="M9 16v4m-4 0h7"/><rect x="14" y="9" width="8" height="12" rx="1.8" fill="#F2EFFF"/><path d="M17.7 18.4h.6"/>',
    'target': '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3"/>',
    'log': '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 8l4 4-4 4m6 0h4"/>',
    'copy': '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5v-1q0-1-2-1H5q-2 0-2 2v8q0 2 2 2"/>',
    'expand': '<path d="M14 4h6v6m0-6-8 8m-2-7H6q-2 0-2 2v11q0 2 2 2h11q2 0 2-2v-4"/>',
    'switch': '<path d="M3 7h17l-4-4M21 17H4l4 4"/>',
    'lock': '<rect x="5" y="10" width="14" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>',
    'check': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.4"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'shield': '<path d="M12 2L4 5v6q0 7 8 11 8-4 8-11V5Z"/><path d="m8.5 11.5 2.5 2.5 4.5-5"/>',
    'list': '<path d="M4 6h.4M4 12h.4M4 18h.4M9 6h11M9 12h11M9 18h11"/>',
    'arrow': '<path d="m9 6 6 6-6 6"/>',
}


def icon(root, name, size, color=BLUE, background=None, gap=0):
    side = 44 if background else 24
    body = (f'<rect x="1" y="1" width="42" height="42" rx="13" fill="{background}"/>' if background else '')
    d = (side-24)//2
    body += (f'<g transform="translate({d} {d})" fill="none" stroke="{color}" '
             f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">{GLYPHS[name]}</g>')
    return svg(root, side + gap, side, body, size/side)


def empty_wifi(root, size):
    return svg(root, 160, 96, """
    <defs><linearGradient id="g" x1="0%" y1="0%" x2="100%" y2="100%">
    <stop stop-color="#88BFFF"/><stop offset="1" stop-color="#454BE7"/></linearGradient></defs>
    <circle cx="80" cy="48" r="46" fill="#F5F8FF"/>
    <circle cx="80" cy="48" r="36" fill="#E7EEFF"/>
    <ellipse cx="80" cy="48" rx="69" ry="20" transform="rotate(-17 80 48)" stroke="#D6E2FC" stroke-width="1.3" fill="none"/>
    <circle cx="22" cy="69" r="4.5" fill="#83A5F5"/>
    <circle cx="137" cy="23" r="3.5" fill="#8ADDDC"/>
    <path d="M131 61v12m-6-6h12M34 20v9m-4.5-4.5h9" stroke="#9DB8FF" stroke-width="2.5" stroke-linecap="round"/>
    <circle cx="80" cy="48" r="28" fill="white"/>
    <path d="M60 42Q80 25 100 42M67 50Q80 39 93 50M74 58Q80 53 86 58" fill="none" stroke="url(#g)" stroke-width="5" stroke-linecap="round"/>
    <circle cx="80" cy="65" r="3.3" fill="#4463DC"/>
    """, size/160)


def printer(root, scale):
    # Side planes, a separate scanner lid, output paper and illuminated control panel.
    return svg(root, 166, 120, """
    <defs>
      <linearGradient id="sky" x1="0%" y1="0%" x2="100%" y2="0%">
        <stop stop-color="#4674F3"/><stop offset="1" stop-color="#284BC9"/>
      </linearGradient>
      <linearGradient id="front" x1="0%" y1="0%" x2="20%" y2="100%">
        <stop stop-color="#FFFFFF"/><stop offset="1" stop-color="#BDD4FD"/>
      </linearGradient>
      <linearGradient id="side" x1="0%" y1="0%" x2="65%" y2="100%">
        <stop stop-color="#B8CEF9"/><stop offset="1" stop-color="#6B8ED3"/>
      </linearGradient>
      <linearGradient id="paper" x1="0%" y1="0%" x2="0%" y2="100%">
        <stop stop-color="#91AEE9"/><stop offset=".34" stop-color="white"/>
      </linearGradient>
    </defs>
    <rect width="166" height="120" rx="15" fill="url(#sky)"/>
    <circle cx="80" cy="62" r="67" stroke="#6893FC" stroke-opacity=".55" fill="none"/>
    <circle cx="80" cy="62" r="56" fill="#769FFF" fill-opacity=".38"/>
    <path d="M23 38h8m-4-4v8M139 80h9m-4.5-4.5v9" stroke="#9DCFFF" stroke-linecap="round" stroke-width="2"/>
    <circle cx="114" cy="11" r="2.5" fill="#86EAFB"/>
    <circle cx="18" cy="76" r="2.5" fill="#8CD8FF"/>
    <ellipse cx="82" cy="98" rx="49" ry="8" fill="#172A92" opacity=".33"/>
    <path d="M42 53L110 55V99L42 93Z" fill="#1C3977"/>
    <path d="M110 55L130 46V88L110 99Z" fill="#142D65"/>
    <path d="M40 46L110 50V96L40 90Z" fill="url(#front)"/>
    <path d="M110 50L131 41V84L110 96Z" fill="url(#side)"/>
    <path d="M43 76L106 81V93L43 88Z" fill="#EAF3FF" stroke="#9BB6ED"/>
    <path d="M65 78L84 79.5L82 82L67 81Z" fill="#85A4DF"/>
    <path d="M114 69l12-6m-12 9 12-6m-12 9 12-6m-12 9 12-6" stroke="#557FC7" stroke-width="1.2"/>
    <path d="M37 34L110 38V69L37 64Z" fill="#23437E"/>
    <path d="M110 38L130 30V57L110 69Z" fill="#142B65"/>
    <path d="M44 42L101 45V61L44 57Z" fill="#0D2151"/>
    <path d="M49 50L96 53Q92 64 85 68L32 64Q45 59 49 50Z" fill="url(#paper)"/>
    <path d="M48 59l32 2m-36 1 23 1.5" stroke="#8AA8EC" stroke-width="1.3"/>
    <path d="M36 22L111 25V42L36 38Z" fill="url(#front)"/>
    <path d="M111 25L132 18V33L111 42Z" fill="url(#side)"/>
    <path d="M36 22L58 15L132 18L111 26Z" fill="white"/>
    <path d="M44 21L59 16L121 19L107 23Z" fill="#D8E7FF"/>
    <path d="M37 32L110 36L132 27" stroke="#859ED0" fill="none" stroke-width="1.5"/>
    <path d="M94 43L114 44L111 57L91 56Z" fill="#0B1D49" stroke="#7A96DB"/>
    <path d="M96 45L111 46L109 54L94 53Z" fill="#36A7FE"/>
    <path d="M98 48L101 48M104 48L108 48M97 51L100 51" stroke="#B8F5FF" stroke-width="1.5"/>
    <circle cx="103" cy="71" r="1.8" fill="#16B7AA"/>
    <g transform="translate(131 34)" stroke="white" stroke-width="2.6" fill="none" stroke-linecap="round">
      <circle r="16" fill="#1BACE2" stroke="#7DE5FF" stroke-width="1.5"/>
      <path d="M-9-3Q0-11 9-3M-5 1Q0-4 5 1"/><circle cy="6" r=".9"/>
    </g>
    """, scale)


def waves(root, scale):
    paths = ''.join(f'<path d="M0 {114+i*3} C115 {105+i*5} 165 {22+i*5} 251 {39+i*3} S370 {132-i*6} 540 {12-i*3}" '
                    f'fill="none" stroke="#9DC6FF" stroke-opacity=".17" stroke-width="1"/>' for i in range(18))
    return svg(root, 540, 120, """
    <defs><linearGradient id="w"><stop stop-color="#284BC9"/>
    <stop offset="1" stop-color="#4645D5"/></linearGradient></defs>
    <rect width="540" height="120" rx="15" fill="url(#w)"/>
    <path d="M220 120Q345 102 401 50T540 2V105Q540 120 525 120Z" fill="#6E86FF" opacity=".22"/>
    """ + paths + f'<path d="M525 0H540V15Q540 0 525 0Z" fill="{BG}"/>', scale)
