// SPDX-FileCopyrightText: 2026 ZYY
// SPDX-License-Identifier: AGPL-3.0-only
// Windows-only printer bridge. All preferences are per-job; never commit a queue's default ticket.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Printing;
using System.Printing.Interop;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Windows.Data.Pdf;
using Windows.Storage.Streams;
using System.Runtime.InteropServices;
using System.Text;

public sealed class Job {
    public string action, printer, path, output, mode;
    public string duplex, color, quality, paper, media, source, orientation;
    public int page, copies, viewWidth, viewHeight;
    public bool measure, nativeDuplex;
    public string scannerId;
    public int dpi;
    public bool both;
    public double[] sheet;
    public int[] pages;
}

sealed class UserError : Exception {
    public UserError(string s) : base(s) {}
}

sealed class Source : IDisposable {
    FileStream file;
    static void Wait(Windows.Foundation.IAsyncInfo work) {
        while (work.Status==Windows.Foundation.AsyncStatus.Started) System.Threading.Thread.Sleep(10);
        if (work.Status!=Windows.Foundation.AsyncStatus.Completed)
            throw work.ErrorCode ?? new IOException();
    }
    PdfDocument pdf;
    BitmapSource photo;
    public int Count { get; private set; }

    public Source(string path) {
        if (Path.GetExtension(path).ToLowerInvariant() == ".pdf") {
            var load = Windows.Storage.StorageFile.GetFileFromPathAsync(Path.GetFullPath(path));
            Wait(load);
            var parse = PdfDocument.LoadFromFileAsync(load.GetResults());
            Wait(parse);
            pdf = parse.GetResults();
            Count = checked((int)pdf.PageCount);
        } else {
            file=File.OpenRead(path);
            var decoder = BitmapDecoder.Create(file, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.None);
            var first = decoder.Frames[0];
            if ((long)first.PixelWidth * first.PixelHeight > 90000000)
                throw new UserError("图片像素过多，请先缩小至 9000 万像素以内。");
            photo = first;
            var tags = first.Metadata as BitmapMetadata;
            if (tags != null && decoder is JpegBitmapDecoder) {
                int exif = 1;
                try { exif = Convert.ToInt32(tags.GetQuery("/app1/ifd/{ushort=274}")); } catch {}
                var rotate = new TransformGroup();
                if (exif == 2 || exif == 4 || exif == 5 || exif == 7)
                    rotate.Children.Add(new ScaleTransform(-1, 1));
                if (exif == 3 || exif == 4) rotate.Children.Add(new RotateTransform(180));
                if (exif == 6 || exif == 7) rotate.Children.Add(new RotateTransform(90));
                if (exif == 5 || exif == 8) rotate.Children.Add(new RotateTransform(270));
                if (rotate.Children.Count > 0) photo = new TransformedBitmap(photo, rotate);
            }
            Count = 1;
        }
        if (Count < 1) throw new UserError("文件中没有可打印的页面。");
    }

    public Size Dimensions(int number) {
        if (number < 1 || number > Count) throw new UserError("页码超出文件范围。");
        if (pdf == null) return new Size(photo.PixelWidth, photo.PixelHeight);
        using (var page = pdf.GetPage((uint)(number-1))) {
            return new Size(page.Size.Width,page.Size.Height);
        }
    }

    public BitmapSource Render(int number, int longEdge) {
        var size = Dimensions(number);
        double scale = longEdge / Math.Max(size.Width, size.Height);
        if (pdf == null) {
            if (scale >= 1) return photo;
            return new TransformedBitmap(photo,new ScaleTransform(scale,scale));
        }
        using (var page = pdf.GetPage((uint)(number-1)))
        using (var data = new InMemoryRandomAccessStream()) {
            var options = new PdfPageRenderOptions();
            options.DestinationWidth = (uint)Math.Max(1, Math.Round(size.Width * scale));
            options.DestinationHeight = (uint)Math.Max(1, Math.Round(size.Height * scale));
            options.IsIgnoringHighContrast = true;
            var render=page.RenderToStreamAsync(data,options);
            Wait(render);
            render.GetResults();
            data.Seek(0);
            using (var reader = new DataReader(data.GetInputStreamAt(0))) {
                var read=reader.LoadAsync(checked((uint)data.Size));
                Wait(read);
                var buf=new byte[read.GetResults()];
                reader.ReadBytes(buf);
                using(var input = new MemoryStream(buf)) {
                    var frame=BitmapFrame.Create(input,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
                    // Some Windows PDF renderers scale the destination with the desktop DPI.
                    // Normalize actual pixel dimensions for both preview and print.
                    if(frame.PixelWidth==options.DestinationWidth && frame.PixelHeight==options.DestinationHeight)
                        return frame;
                    return new TransformedBitmap(frame,new ScaleTransform(
                        (double)options.DestinationWidth/frame.PixelWidth,
                        (double)options.DestinationHeight/frame.PixelHeight));
                }
            }
        }
    }

    BitmapSource PaperPreview(Job j,Size paper,int edge) {
        var m=j.sheet;
        var area=new Rect(m[2],m[3],m[4],m[5]);
        area.Intersect(new Rect(paper));
        if(area.IsEmpty || area.Width<=0 || area.Height<=0)
            throw new UserError("预览的可打印区域无效。");
        var bounds=Pages.Fit(Dimensions(j.page),area);
        double factor=edge/Math.Max(paper.Width,paper.Height);
        int w=Math.Max(1,(int)Math.Round(paper.Width*factor));
        int h=Math.Max(1,(int)Math.Round(paper.Height*factor));
        int pixels=Math.Max(1,(int)Math.Ceiling(Math.Max(bounds.Width,bounds.Height)*factor));
        var image=Render(j.page,Math.Min(pixels,Pages.PrintPixels(bounds,j.quality)));
        var drawing=new DrawingVisual();
        RenderOptions.SetBitmapScalingMode(drawing,BitmapScalingMode.HighQuality);
        using(var dc=drawing.RenderOpen()) {
            dc.DrawRectangle(Brushes.White,null,new Rect(0,0,w,h));
            dc.DrawImage(image,new Rect(bounds.X*factor,bounds.Y*factor,bounds.Width*factor,bounds.Height*factor));
        }
        var output=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);
        output.Render(drawing);
        if(j.color=="Grayscale" || j.color=="Monochrome")
            return new FormatConvertedBitmap(output,PixelFormats.Gray8,null,0);
        return output;
    }
    public object Preview(Job j) {
        bool fitted=j.viewWidth>0 && j.viewHeight>0;
        bool paper=fitted && j.sheet!=null && j.sheet.Length==6;
        var size=paper ? new Size(j.sheet[0],j.sheet[1]) : Dimensions(j.page);
        double scale=fitted ? Math.Min(j.viewWidth/size.Width,j.viewHeight/size.Height)
                            : 720.0/Math.Max(size.Width,size.Height);
        // Keep zoom independent of print resolution. Limit memory for very large views.
        scale=Math.Min(scale,Math.Sqrt(10000000.0/(size.Width*size.Height)));
        int edge=Math.Max(1,Math.Min(4608,(int)Math.Round(scale*Math.Max(size.Width,size.Height))));
        var frame=paper ? PaperPreview(j,size,edge) : Render(j.page,edge);
        if(!paper && fitted && photo!=null && edge>Math.Max(size.Width,size.Height)) {
            double magnify=edge/Math.Max(size.Width,size.Height);
            frame=new TransformedBitmap(frame,new ScaleTransform(magnify,magnify));
        }
        if(fitted && !String.IsNullOrEmpty(j.output)) {
            // PDF pages are opaque. Avoid encoding and decoding a large PNG on every turn.
            bool rgb=(pdf!=null || paper) && Path.GetExtension(j.output)==".ppm";
            using(var fileOut=new FileStream(j.output,FileMode.CreateNew,FileAccess.Write)) {
                if(rgb) {
                    int w=frame.PixelWidth,h=frame.PixelHeight;
                    var header=Encoding.ASCII.GetBytes("P6\n"+w+" "+h+"\n255\n");
                    fileOut.Write(header,0,header.Length);
                    var pixels=new byte[checked(w*h*3)];
                    new FormatConvertedBitmap(frame,PixelFormats.Rgb24,null,0).CopyPixels(pixels,w*3,0);
                    fileOut.Write(pixels,0,pixels.Length);
                } else {
                    var encoder=new PngBitmapEncoder();
                    encoder.Frames.Add(BitmapFrame.Create(frame));
                    encoder.Save(fileOut);
                }
            }
            // Only measure page sizes, never render the entire document up front.
            double[] aspects=null;
            if(!paper && j.measure && Count>1 && Count<=1000) {
                aspects=new double[Count];
                for(int i=0;i<Count;i++) {
                    var dim=Dimensions(i+1);
                    aspects[i]=dim.Width/dim.Height;
                }
            }
            return new { count=Count,format=rgb?"ppm":"png",aspects=aspects,aspect=size.Width/size.Height };
        }
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(frame));
        using (var data = new MemoryStream()) {
            png.Save(data);
            return new { count=Count, image=Convert.ToBase64String(data.ToArray()) };
        }
    }
    public void Dispose() {
        if (file!=null) file.Dispose();
    }
}

// One rendered source page at a time, fitted and centered inside the printable area.
sealed class Pages : DocumentPaginator {
    readonly Source source;
    readonly Job job;
    readonly Rect area;
    public Pages(Source input,Job settings,Size size,Rect printable) {
        source=input; job=settings; PageSize=size; area=printable;
    }
    public override bool IsPageCountValid { get { return true; } }
    public override int PageCount { get { return job.pages.Length; } }
    public override Size PageSize { get; set; }
    public override IDocumentPaginatorSource Source { get { return null; } }

    public override DocumentPage GetPage(int index) {
        if (index < 0 || index >= PageCount) return DocumentPage.Missing;
        Rect bounds;
        var bitmap=RenderPage(index,out bounds);
        var visual = new DrawingVisual();
        using (var dc=visual.RenderOpen()) {
            dc.DrawRectangle(Brushes.White,null,new Rect(PageSize));
            dc.DrawImage(bitmap,bounds);
        }
        return new DocumentPage(visual,PageSize,new Rect(PageSize),area);
    }
    // One fitting rule for paper preview, XPS and GDI, in 96ths of an inch.
    internal static Rect Fit(Size original,Rect printable) {
        double factor=Math.Min(printable.Width/original.Width,printable.Height/original.Height);
        double w=original.Width*factor,h=original.Height*factor;
        return new Rect(printable.X+(printable.Width-w)/2,printable.Y+(printable.Height-h)/2,w,h);
    }
    internal static int PrintPixels(Rect bounds,string quality) {
        int dpi=quality=="Draft" ? 180 : quality=="High" || quality=="Photographic" ? 450 : 300;
        return Math.Max(1, Math.Min(6400,(int)Math.Ceiling(Math.Max(bounds.Width,bounds.Height)*dpi/96.0)));
    }
    public BitmapSource RenderPage(int index,out Rect bounds) {
        int number = job.pages[index];
        Size size = source.Dimensions(number);
        bool rotate = job.orientation=="Auto" && (size.Width>size.Height)!=(area.Width>area.Height);
        bounds=Fit(rotate ? new Size(size.Height,size.Width) : size,area);
        BitmapSource bitmap = source.Render(number,PrintPixels(bounds,job.quality));
        if (rotate) bitmap = new TransformedBitmap(bitmap,new RotateTransform(90));
        return bitmap;
    }
}

static class PrintWorker {
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength=12000000 };
    static bool submitting=false;
    static bool printing;
    static string stage;
    static string[] Choices<T>(IEnumerable<T> items) {
        return items.Select(x=>x.ToString()).Where(s=>s!="Unknown" && s!="").Distinct().ToArray();
    }
    static object Capabilities(PrintQueue queue) {
        var c=queue.GetPrintCapabilities();
        var duplex=Choices(c.DuplexingCapability);
        string driver="";
        try { driver=queue.QueueDriver.Name; } catch (PrintSystemException) {}
        int duplexFlag=-1;
        string[] gdi=new string[0];
        if(!Sides.All(s=>duplex.Contains(s))) {
            string port=null;
            try { if(queue.QueuePort!=null) port=queue.QueuePort.Name; }
            catch (PrintSystemException) {}
            gdi=NativeSides(queue.FullName,port,out duplexFlag);
        }
        var sizes=new Dictionary<string,double[]>();
        foreach(var media in c.PageMediaSizeCapability)
            if(media.PageMediaSizeName.HasValue && media.Width>0 && media.Height>0)
                sizes[media.PageMediaSizeName.ToString()]=new[]{media.Width.Value,media.Height.Value};
        var a=c.PageImageableArea;
        return new {
            printer=queue.FullName,
            sizes=sizes,
            sheet=a==null ? null : new[]{c.OrientedPageMediaWidth ?? 0,c.OrientedPageMediaHeight ?? 0,
                a.OriginWidth,a.OriginHeight,a.ExtentWidth,a.ExtentHeight},
            color=Choices(c.OutputColorCapability),
            duplex=duplex, gdiDuplex=gdi, duplexFlag=duplexFlag, driver=driver,
            quality=Choices(c.OutputQualityCapability),
            media=Choices(c.PageMediaTypeCapability),
            source=Choices(c.InputBinCapability),
            paper=Choices(c.PageMediaSizeCapability.Select(m=>m.PageMediaSizeName)),
            copies=c.MaxCopyCount ?? 1
        };
    }
    static T Option<T>(string name) where T:struct {
        return (T)Enum.Parse(typeof(T),name);
    }
    static void Verify(string label,string requested,object actual) {
        if (!String.IsNullOrEmpty(requested) && requested!=Convert.ToString(actual))
            throw new UserError("驱动无法按所选“"+label+"”打印。未提交打印，请调整该选项或切换打印方式。");
    }
    static PrintTicket Requested(Job j,bool landscape,bool collate) {
        var d=new PrintTicket();
        d.CopyCount=j.copies;
        if (j.copies>1 && collate) d.Collation=Collation.Collated;
        if (!String.IsNullOrEmpty(j.paper)) d.PageMediaSize=new PageMediaSize(Option<PageMediaSizeName>(j.paper));
        if (!String.IsNullOrEmpty(j.color)) d.OutputColor=Option<OutputColor>(j.color);
        if (!String.IsNullOrEmpty(j.duplex) && !j.nativeDuplex) d.Duplexing=Option<Duplexing>(j.duplex);
        if (!String.IsNullOrEmpty(j.media)) d.PageMediaType=Option<PageMediaType>(j.media);
        if (!String.IsNullOrEmpty(j.source)) d.InputBin=Option<InputBin>(j.source);
        if (!String.IsNullOrEmpty(j.quality)) d.OutputQuality=Option<OutputQuality>(j.quality);
        d.PageOrientation=landscape? PageOrientation.Landscape : PageOrientation.Portrait;
        return d;
    }
    static PrintTicket Ticket(PrintQueue queue,Job j,bool landscape) {
        stage="XPS · 读取驱动偏好";
        var d=Requested(j,landscape,j.copies>1 && queue.GetPrintCapabilities().CollationCapability.Contains(Collation.Collated));
        var defaults=queue.UserPrintTicket ?? queue.DefaultPrintTicket;
        stage="XPS · 验证打印设置";
        var t=queue.MergeAndValidatePrintTicket(defaults,d).ValidatedPrintTicket;
        VerifyTicket(j,d,t);
        return t;
    }
    static void VerifyTicket(Job j,PrintTicket d,PrintTicket t) {
        Verify("份数",j.copies.ToString(),t.CopyCount);
        Verify("纸张尺寸",j.paper,t.PageMediaSize==null? null : t.PageMediaSize.PageMediaSizeName);
        Verify("颜色",j.color,t.OutputColor);
        Verify("单双面",j.duplex,t.Duplexing);
        Verify("纸张类型",j.media,t.PageMediaType);
        Verify("纸张来源",j.source,t.InputBin);
        Verify("质量",j.quality,t.OutputQuality);
        Verify("方向",d.PageOrientation.ToString(),t.PageOrientation);
    }
    // DEVMODEW public header offsets (wingdi.h). Keep the driver's private tail intact.
    const int DmSize=68, DmExtra=70, DmFields=72, DmDuplex=94, DuplexBit=0x1000;
    const int DcDuplex=7, OutBuffer=2, InBuffer=8;
    static readonly string[] Sides={"OneSided","TwoSidedLongEdge","TwoSidedShortEdge"};
    static bool ValidMode(byte[] data) {
        if (data==null || data.Length<DmDuplex+2) return false;
        int size=BitConverter.ToUInt16(data,DmSize);
        return size>=DmDuplex+2 && size+BitConverter.ToUInt16(data,DmExtra)<=data.Length;
    }
    static bool HasDuplex(byte[] data) {
        return ValidMode(data) && (BitConverter.ToInt32(data,DmFields)&DuplexBit)!=0;
    }
    static byte[] MergeSides(IntPtr handle,string name,byte[] mode,string side) {
        int value=Array.IndexOf(Sides,side)+1; // DMDUP_SIMPLEX, VERTICAL, HORIZONTAL
        if(value==0 || !ValidMode(mode)) return null;
        int size=Native.DocumentProperties(IntPtr.Zero,handle,name,null,null,0);
        if(size<DmDuplex+2 || size>1048576) return null;
        byte[] input=new byte[Math.Max(mode.Length,size)];
        System.Buffer.BlockCopy(mode,0,input,0,mode.Length);
        int fields=BitConverter.ToInt32(input,DmFields)|DuplexBit;
        BitConverter.GetBytes(fields).CopyTo(input,DmFields);
        BitConverter.GetBytes((short)value).CopyTo(input,DmDuplex);
        byte[] output=new byte[size];
        // No DM_UPDATE or DM_IN_PROMPT. The only output is this job's private buffer.
        int rc=Native.DocumentProperties(IntPtr.Zero,handle,name,output,input,InBuffer|OutBuffer);
        if(rc!=1 || !HasDuplex(output) || BitConverter.ToInt16(output,DmDuplex)!=value) return null;
        return output;
    }
    static string[] NativeSides(string name,string port,out int flag) {
        flag=Native.DeviceCapabilities(name,port,DcDuplex,IntPtr.Zero,IntPtr.Zero);
        if(flag==1) return Sides;
        // Some providers cannot answer DC_DUPLEX. Only accept settings shown to
        // round-trip. An explicit 'no' must never be promoted to automatic duplex.
        IntPtr h;
        if(!Native.OpenPrinter(name,out h,IntPtr.Zero)) return new string[0];
        try {
            int n=Native.DocumentProperties(IntPtr.Zero,h,name,null,null,0);
            if(n<DmDuplex+2 || n>1048576) return new string[0];
            byte[] current=new byte[n];
            if(Native.DocumentProperties(IntPtr.Zero,h,name,current,null,OutBuffer)!=1 || !HasDuplex(current))
                return new string[0];
            var accepted=new List<string>();
            foreach(var side in Sides)
                if((flag<0 || side=="OneSided") && MergeSides(h,name,current,side)!=null)
                    accepted.Add(side);
            return accepted.ToArray();
        } finally { Native.ClosePrinter(h); }
    }
    static byte[] ApplySides(Job j,byte[] mode) {
        IntPtr handle;
        if(!Native.OpenPrinter(j.printer,out handle,IntPtr.Zero)) NativeFailure();
        try {
            byte[] result=MergeSides(handle,j.printer,mode,j.duplex);
            if(result==null)
                throw new UserError("驱动未接受所选单双面，未提交打印。请检查双面打印单元，并尝试 A4、普通纸和自动选纸。");
            return result;
        } finally { Native.ClosePrinter(handle); }
    }
    static byte[] DeviceMode(Job j,bool landscape,out PrintTicket actual) {
        stage="GDI · 打开驱动";
        using(var converter=new PrintTicketConverter(j.printer,1)) {
            stage="GDI · 转换打印设置";
            var d=Requested(j,landscape,true);
            byte[] mode=converter.ConvertPrintTicketToDevMode(d,BaseDevModeType.UserDefault,PrintTicketScope.JobScope);
            if(j.nativeDuplex) {
                stage="GDI · 验证驱动单双面";
                mode=ApplySides(j,mode);
            }
            stage="GDI · 核对驱动设置";
            actual=converter.ConvertDevModeToPrintTicket(mode,PrintTicketScope.JobScope);
            // A driver with no standard PrintTicket field can still have an
            // explicit, validated dmDuplex. Do not mask a contradictory ticket.
            if(j.nativeDuplex && (!actual.Duplexing.HasValue || actual.Duplexing==Duplexing.Unknown))
                actual.Duplexing=Option<Duplexing>(j.duplex);
            VerifyTicket(j,d,actual);
            return mode;
        }
    }
    // Use the selected local queue and a private DEVMODE. No PrintQueue refresh,
    // XPS writer, printer property dialog or global printer preference change.
    static class Native {
        // On .NET Framework some GDI functions leave the previous Win32 error intact.
        [DllImport("kernel32.dll",ExactSpelling=true)]
        internal static extern void SetLastError(uint code);
        [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern bool OpenPrinter(string name,out IntPtr handle,IntPtr defaults);
        [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern int DeviceCapabilities(string name,string port,short key,IntPtr output,IntPtr mode);
        [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern int DocumentProperties(IntPtr hwnd,IntPtr handle,string name,
            [Out] byte[] output,[In] byte[] input,int flags);
        [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern bool GetPrinter(IntPtr handle,int level,[Out] byte[] buffer,int size,out int needed);
        [DllImport("winspool.drv")]
        internal static extern bool ClosePrinter(IntPtr handle);
        [DllImport("gdi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern IntPtr CreateDC(string driver,string device,string output,[In] byte[] mode);
        [DllImport("gdi32.dll")]
        internal static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")]
        internal static extern int GetDeviceCaps(IntPtr dc,int index);
        [StructLayout(LayoutKind.Sequential)]
        internal struct BitmapHeader {
            internal int size,width,height;
            internal short planes,bits;
            internal int compression,imageBytes,xPpm,yPpm,used,important;
        }
        [DllImport("gdi32.dll", SetLastError=true)]
        internal static extern int StretchDIBits(IntPtr dc,int x,int y,int w,int h,
            int sx,int sy,int sw,int sh,byte[] data,ref BitmapHeader header,uint usage,uint rop);
        [DllImport("gdi32.dll")]
        internal static extern int SetStretchBltMode(IntPtr dc,int mode);
        [DllImport("gdi32.dll")]
        internal static extern bool SetBrushOrgEx(IntPtr dc,int x,int y,IntPtr previous);
#if !OFFLINE_TEST
        [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
        internal struct DocInfo {
            internal int size;
            internal string name,output,dataType;
            internal uint flags;
        }
        [DllImport("gdi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        internal static extern int StartDoc(IntPtr dc,ref DocInfo doc);
        [DllImport("gdi32.dll", SetLastError=true)]
        internal static extern int StartPage(IntPtr dc);
        [DllImport("gdi32.dll", SetLastError=true)]
        internal static extern int EndPage(IntPtr dc);
        [DllImport("gdi32.dll", SetLastError=true)]
        internal static extern int EndDoc(IntPtr dc);
        [DllImport("gdi32.dll")]
        internal static extern int AbortDoc(IntPtr dc);
#endif
    }
    static void NativeFailure() {
        int hr=Marshal.GetHRForLastWin32Error();
        throw new COMException(stage,hr<0 ? hr : unchecked((int)0x80004005));
    }
    static void CheckStatus(string name) {
        stage="GDI · 检查打印队列";
        IntPtr handle;
        if(!Native.OpenPrinter(name,out handle,IntPtr.Zero)) NativeFailure();
        try {
            // PRINTER_INFO_6 has a single DWORD. Block paused, error and offline queues.
            int needed;
            if(!Native.GetPrinter(handle,6,null,0,out needed) && Marshal.GetLastWin32Error()!=122) NativeFailure();
            if(needed<4 || needed>65536) throw new UserError("无法读取打印队列状态，请刷新打印机。");
            var buffer=new byte[needed];
            if(!Native.GetPrinter(handle,6,buffer,buffer.Length,out needed)) NativeFailure();
            uint status=BitConverter.ToUInt32(buffer,0);
            if((status & (1|2|128))!=0)
                throw new UserError("打印机离线、已暂停或出错，请检查 Windows 打印队列。");
        } finally { Native.ClosePrinter(handle); }
    }
    static void Blit(IntPtr dc,BitmapSource image,Rect bounds,double sx,double sy) {
        // Composite transparent pixels over paper white before sending a top-down BGRA DIB.
        int w=image.PixelWidth,h=image.PixelHeight;
        byte[] pixels=new byte[checked(w*h*4)];
        var bitmap=new FormatConvertedBitmap(image,PixelFormats.Pbgra32,null,0);
        bitmap.CopyPixels(pixels,w*4,0);
        for(int i=0;i<pixels.Length;i+=4) {
            int white=255-pixels[i+3];
            if(white!=0) {
                pixels[i]=(byte)(pixels[i]+white);
                pixels[i+1]=(byte)(pixels[i+1]+white);
                pixels[i+2]=(byte)(pixels[i+2]+white);
                pixels[i+3]=255;
            }
        }
        var header=new Native.BitmapHeader { size=40,width=w,height=-h,planes=1,bits=32,imageBytes=pixels.Length };
        int x=(int)Math.Round(bounds.Left*sx),y=(int)Math.Round(bounds.Top*sy);
        int width=Math.Max(1,(int)Math.Round(bounds.Right*sx)-x);
        int height=Math.Max(1,(int)Math.Round(bounds.Bottom*sy)-y);
        Native.SetStretchBltMode(dc,4); // HALFTONE
        Native.SetBrushOrgEx(dc,0,0,IntPtr.Zero);
        Native.SetLastError(0);
        if(Native.StretchDIBits(dc,x,y,width,height,0,0,w,h,pixels,ref header,0,0x00CC0020)<=0)
            NativeFailure();
    }
    static object GdiJob(Job j,Source source,bool landscape) {
        CheckStatus(j.printer);
        PrintTicket actual;
        byte[] mode=DeviceMode(j,landscape,out actual);
        stage="GDI · 获取可打印区域";
        Native.SetLastError(0);
        IntPtr dc=Native.CreateDC(null,j.printer,null,mode);
        if(dc==IntPtr.Zero) NativeFailure();
        try {
            double sx=Native.GetDeviceCaps(dc,88)/96.0,sy=Native.GetDeviceCaps(dc,90)/96.0; // LOGPIXELS
            int w=Native.GetDeviceCaps(dc,8),h=Native.GetDeviceCaps(dc,10); // HORZRES, VERTRES
            if(sx<=0 || sy<=0 || w<=0 || h<=0) throw new UserError("GDI 无法获取可打印区域。");
            var size=new Size(w/sx,h/sy);
            if(j.action=="validate") return TicketInfo(actual);
            var pages=new Pages(source,j,size,new Rect(size));
#if OFFLINE_TEST
            // The offline build has no StartDoc import. Exercise the identical rasterizer
            // against a memory DC with the printer's printable area at 96 dpi.
            for(int i=0;i<pages.PageCount;i++) {
                stage="GDI · 本地样张";
                Rect bounds;
                var bitmap=pages.RenderPage(i,out bounds);
                using(var target=new System.Drawing.Bitmap((int)Math.Ceiling(size.Width),(int)Math.Ceiling(size.Height))) {
                    using(var graphics=System.Drawing.Graphics.FromImage(target)) {
                        graphics.Clear(System.Drawing.Color.White);
                        var memory=graphics.GetHdc();
                        try { Blit(memory,bitmap,bounds,1,1); }
                        finally { graphics.ReleaseHdc(memory); }
                    }
                    target.Save(j.output+"."+(i+1)+".png",System.Drawing.Imaging.ImageFormat.Png);
                }
            }
            return new { pages=pages.PageCount,width=size.Width,height=size.Height,settings=TicketInfo(actual) };
#else
            int jobId=0;
            bool active=false;
            try {
                for(int i=0;i<pages.PageCount;i++) {
                    stage="GDI · 生成第 "+j.pages[i]+" 页";
                    Rect bounds;
                    var bitmap=pages.RenderPage(i,out bounds);
                    if(i==0) {
                        stage="GDI · 创建打印任务";
                        var info=new Native.DocInfo { size=Marshal.SizeOf(typeof(Native.DocInfo)),name="实验室打印机助手" };
                        Native.SetLastError(0);
                        jobId=Native.StartDoc(dc,ref info);
                        if(jobId<=0) NativeFailure();
                        active=submitting=true;
                    }
                    stage="GDI · 开始第 "+j.pages[i]+" 页";
                    Native.SetLastError(0);
                    if(Native.StartPage(dc)<=0) NativeFailure();
                    stage="GDI · 绘制第 "+j.pages[i]+" 页";
                    Blit(dc,bitmap,bounds,sx,sy);
                    stage="GDI · 提交第 "+j.pages[i]+" 页";
                    Native.SetLastError(0);
                    if(Native.EndPage(dc)<=0) NativeFailure();
                }
                stage="GDI · 完成打印任务";
                Native.SetLastError(0);
                if(Native.EndDoc(dc)<=0) NativeFailure();
                active=false;
                return new { submitted=true,jobId=jobId };
            } finally {
                if(active) Native.AbortDoc(dc);
            }
#endif
        } finally { Native.DeleteDC(dc); }
    }
    static object TicketInfo(PrintTicket t) {
        return new { duplex=t.Duplexing.ToString(),color=t.OutputColor.ToString(),
                     quality=t.OutputQuality.ToString(),orientation=t.PageOrientation.ToString(),
                     paper=t.PageMediaSize==null ? "" : t.PageMediaSize.PageMediaSizeName.ToString(),
                     media=t.PageMediaType.ToString(),source=t.InputBin.ToString(),copies=t.CopyCount };
    }
    static object Process(Job j) {
        if(j.action=="scanners" || j.action=="scanOptions" || j.action=="scanCheck" || j.action=="scan") {
            stage="扫描组件无法启动，请检查 Windows 扫描驱动。";
            return System.Threading.Tasks.Task.Run(()=>ScanWorker.Run(j)).GetAwaiter().GetResult();
        }
        if (j.action=="preview") {
            stage="文件读取失败。请检查文件格式、是否损坏或需要密码。";
            using(var source=new Source(j.path)) return source.Preview(j);
        }
        if (j.action=="office") return ConvertOffice(j);
        if (j.action=="print" || j.action=="validate") {
            printing=true;
            if(String.IsNullOrWhiteSpace(j.printer)) throw new UserError("请先选择打印机。");
            if(j.copies<1 || j.copies>99) throw new UserError("份数应为 1 至 99。");
            if(j.mode!="GDI" && j.mode!="XPS") throw new UserError("请重新选择打印方式。");
            if(j.nativeDuplex && (j.mode!="GDI" || !Sides.Contains(j.duplex)))
                throw new UserError("请重新选择兼容打印和单双面设置。");
            stage=j.mode+" · 读取文件";
            using(var source=j.action=="print" ? new Source(j.path) : null) {
                bool land=j.orientation=="Landscape";
                if(source!=null) {
                    if(j.pages==null || j.pages.Length==0 || j.pages.Any(p=>p<1 || p>source.Count))
                        throw new UserError("页码无效，未提交打印。");
                    var first=source.Dimensions(j.pages[0]);
                    if(j.orientation=="Auto") land=first.Width>first.Height;
                }
                if(j.mode=="GDI") return GdiJob(j,source,land);
                stage="XPS · 打开打印队列";
                using(var server=new LocalPrintServer())
                using(var queue=server.GetPrintQueue(j.printer)) {
                    CheckName(queue,j);
                    return XpsJob(queue,j,source,land);
                }
            }
        }
        stage="无法读取 Windows 打印队列。请检查打印服务和驱动。";
        using(var server=new LocalPrintServer()) {
            if (j.action=="queues") {
                var types=new[]{EnumeratedPrintQueueTypes.Local,EnumeratedPrintQueueTypes.Connections};
                using(var queues=server.GetPrintQueues(types))
                    return new { names=queues.Select(q=>q.FullName).Distinct().ToArray() };
            }
            if(j.action!="caps") throw new UserError("不支持的操作。");
            using(var q=server.GetPrintQueue(j.printer)) {
                CheckName(q,j);
                return Capabilities(q);
            }
        }
    }
    static void CheckName(PrintQueue q,Job j) {
        if(!String.Equals(q.FullName,j.printer,StringComparison.OrdinalIgnoreCase))
            throw new UserError("打印队列名称已变化，请重新选择打印机。");
    }
    static object XpsJob(PrintQueue q,Job j,Source source,bool land) {
        PrintTicket ticket=Ticket(q,j,land);
        if(j.action=="validate") return TicketInfo(ticket);
        stage="XPS · 获取可打印区域";
        var caps=q.GetPrintCapabilities(ticket);
        double w=ticket.PageMediaSize.Width.Value,h=ticket.PageMediaSize.Height.Value;
        var size=new Size(land?Math.Max(w,h):Math.Min(w,h),land?Math.Min(w,h):Math.Max(w,h));
        Rect area=new Rect(24,24,size.Width-48,size.Height-48);
        var a=caps.PageImageableArea;
        if (a!=null && a.ExtentWidth>0 && a.ExtentHeight>0) {
            if ((a.ExtentWidth>a.ExtentHeight)==land)
                area=new Rect(a.OriginWidth,a.OriginHeight,a.ExtentWidth,a.ExtentHeight);
            else
                area=new Rect(a.OriginHeight,a.OriginWidth,a.ExtentHeight,a.ExtentWidth);
            area.Intersect(new Rect(size));
        }
        if (area.IsEmpty || area.Width<=0 || area.Height<=0)
            throw new UserError("未能确认可打印区域。");
        var pages=new Pages(source,j,size,area);
#if OFFLINE_TEST
        stage="XPS · 本地样张";
        using(var xps=new System.Windows.Xps.Packaging.XpsDocument(j.output,FileAccess.Write)) {
            var offline=System.Windows.Xps.Packaging.XpsDocument.CreateXpsDocumentWriter(xps);
            WritePages(offline,pages,ticket);
        }
        return new { pages=pages.PageCount, width=size.Width, height=size.Height, printable=area.ToString() };
#else
        stage="XPS · 刷新打印队列";
        q.Refresh();
        stage="XPS · 检查打印机状态";
        if(q.IsOffline || q.IsInError || q.IsPaused)
            throw new UserError("打印机离线、已暂停或出错，请检查 Windows 打印队列。");
        stage="XPS · 设置任务名称";
        q.CurrentJobSettings.Description="实验室打印机助手";
        stage="XPS · 创建打印任务";
        var writer=PrintQueue.CreateXpsDocumentWriter(q);
        stage="XPS · 提交页面";
        submitting=true;
        WritePages(writer,pages,ticket);
        return new { submitted=true };
#endif
    }
    // Duplex and copy count are job-scoped. Attach them to the whole sequence,
    // not only a document nested inside the job.
    static void WritePages(System.Windows.Xps.XpsDocumentWriter writer,Pages pages,PrintTicket ticket) {
        writer.WritingPrintTicketRequired += (sender,args) => {
            if(args.CurrentPrintTicketLevel==System.Windows.Xps.Serialization.PrintTicketLevel.FixedDocumentSequencePrintTicket)
                args.CurrentPrintTicket=ticket;
        };
        writer.Write(pages);
    }
    [STAThread]
    public static int Main() {
        Console.InputEncoding=new UTF8Encoding(false);
        Console.OutputEncoding=new UTF8Encoding(false);
        try {
            Job job=Json.Deserialize<Job>(Console.In.ReadToEnd());
            Console.Write(Json.Serialize(Process(job)));
            return 0;
        } catch(Exception e) {
#if OFFLINE_TEST
            Console.Error.WriteLine(e.ToString());
#endif
            var message=ErrorMessage(e);
            Console.Write(Json.Serialize(new { error=message }));
            return 1;
        }
    }
    // Only fixed stage labels and numeric error codes leave the worker.
    static string ErrorMessage(Exception e) {
        if(e is UserError && !submitting)
            return printing && stage!=null ? stage+"。"+e.Message : e.Message;
        int hr=e.GetBaseException().HResult;
        const int cancelled=unchecked((int)0x800704C7);
        for(var error=e;error!=null;error=error.InnerException)
            if(error.HResult==cancelled) hr=cancelled;
        string code=" (0x"+hr.ToString("X8")+")";
        if(!printing) return (stage ?? "打印组件错误。")+code;
        string reason=hr==cancelled ? "，Windows 返回“已取消”" : "失败";
        return stage+reason+code+"。"+(submitting ?
            "任务可能已部分打印，请先检查 Windows 队列，避免重复提交。" :
            "未提交打印。请检查队列，或切换打印方式后再试。");
    }
    // Use the desktop Office PDF exporter, never PrintOut or ActivePrinter.
    static object ConvertOffice(Job j) {
        string ext=Path.GetExtension(j.path).ToLowerInvariant();
        string kind;
        switch(ext) {
            case ".doc": case ".docx": kind="Word"; break;
            case ".xls": case ".xlsx": kind="Excel"; break;
            case ".ppt": case ".pptx": kind="PowerPoint"; break;
            default: throw new UserError("不支持此文档格式。");
        }
        if (!Path.IsPathRooted(j.output) || Path.GetExtension(j.output)!=".pdf" || File.Exists(j.output))
            throw new UserError("无法创建临时预览。");
        stage="请确认本机已安装并激活 Microsoft "+kind+"，或先导出 PDF 再选择。";
        var type=Type.GetTypeFromProgID(kind+".Application",true);
        dynamic app=null, doc=null;
        bool own=false;
        int security=-1;
        try {
            app=Activator.CreateInstance(type);
            // Never close a shared PowerPoint instance or change an existing presentation.
            if(kind=="PowerPoint") {
                dynamic open=app.Presentations;
                for(int i=1;i<=open.Count;i++) {
                    if(String.Equals((string)open[i].FullName,j.path,StringComparison.OrdinalIgnoreCase))
                        throw new UserError("此演示文稿已打开，请先保存并关闭后再选择。");
                }
            } else {
                own=kind=="Excel" ? app.Workbooks.Count==0 && !app.Visible : app.Documents.Count==0 && !app.Visible;
                if(!own) throw new UserError("无法创建独立的 Office 实例，请直接选择导出的 PDF。");
            }
            stage=kind+" 转换失败。请检查文件是否受保护、加密或损坏，也可先另存为 PDF。";
            security=(int)app.AutomationSecurity;
            app.AutomationSecurity=3; // msoAutomationSecurityForceDisable
            if(kind=="Word") {
                app.DisplayAlerts=0;
                doc=app.Documents.Open(j.path,ConfirmConversions:false,ReadOnly:true,
                    AddToRecentFiles:false,Visible:false,NoEncodingDialog:true);
                doc.ExportAsFixedFormat(j.output,17,false);
            } else if(kind=="Excel") {
                app.DisplayAlerts=false;
                app.EnableEvents=false;
                doc=app.Workbooks.Open(j.path,UpdateLinks:0,ReadOnly:true,
                    IgnoreReadOnlyRecommended:true,AddToMru:false,Notify:false);
                doc.ExportAsFixedFormat(0,j.output,0,true,false);
            } else {
                doc=app.Presentations.Open(j.path,-1,0,0);
                app.AutomationSecurity=security;
                security=-1;
                doc.SaveAs(j.output,32);
            }
            if(!File.Exists(j.output)) throw new UserError("Office 未能生成预览，请先另存为 PDF。");
            return new { converted=true };
        } finally {
            if(security>=0) try { app.AutomationSecurity=security; } catch {}
            if((object)doc!=null) {
                try {
                    if(kind=="PowerPoint") doc.Close();
                    else if(kind=="Word") doc.Close(0);
                    else doc.Close(false);
                } catch {}
                try { Marshal.FinalReleaseComObject((object)doc); } catch (COMException) {}
            }
            if((object)app!=null) {
                if(own) try { app.Quit(); } catch {}
                try { Marshal.FinalReleaseComObject((object)app); } catch (COMException) {}
            }
        }
    }
}
