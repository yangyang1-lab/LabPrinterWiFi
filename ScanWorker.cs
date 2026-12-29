// SPDX-FileCopyrightText: 2026 ZYY
// SPDX-License-Identifier: AGPL-3.0-only
// Image acquisition through the installed Windows scanning driver, with no panel registration.
using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Collections.Generic;
using Windows.Devices.Enumeration;
using Windows.Devices.Scanners;
using Windows.Foundation;
using Windows.Storage;

static class ScanWorker {
    static T Wait<T>(IAsyncOperation<T> op) {
        while(op.Status==AsyncStatus.Started) Thread.Sleep(40);
        return op.GetResults();
    }

    static object Describe(ImageScanner device, ImageScannerScanSource source) {
        if(!device.IsScanSourceSupported(source)) return null;
        var cfg=Config(device,source);
        var format=(IImageScannerFormatConfiguration)cfg;
        if(!format.IsFormatSupported(ImageScannerFormat.Jpeg) &&
           !format.IsFormatSupported(ImageScannerFormat.Png) &&
           !format.IsFormatSupported(ImageScannerFormat.DeviceIndependentBitmap)) return null;
        var colors=new[]{ImageScannerColorMode.Color,ImageScannerColorMode.Grayscale,ImageScannerColorMode.Monochrome}
            .Where(v=>cfg.IsColorModeSupported(v)).Select(v=>v.ToString()).ToList();
        if(colors.Count==0) colors.Add(cfg.DefaultColorMode.ToString());
        var dpi=new List<int>();
        var original=cfg.DesiredResolution;
        try {
            foreach(int n in new[]{150,200,300,600}) {
                if(n>cfg.MaxResolution.DpiX || n<cfg.MinResolution.DpiX) continue;
                try {
                    cfg.DesiredResolution=new ImageScannerResolution { DpiX=n,DpiY=n };
                    var x=cfg.ActualResolution;
                    if(x.DpiX==x.DpiY && x.DpiX>=50 && x.DpiX<=600) dpi.Add((int)x.DpiX);
                } catch(Exception) {}
            }
        } finally { cfg.DesiredResolution=original; }
        if(dpi.Count==0) dpi.Add((int)cfg.ActualResolution.DpiX);
        var sizes=new List<string>();
        if(Fits(cfg,210/25.4,297/25.4)) sizes.Add("A4");
        if(Fits(cfg,148/25.4,210/25.4)) sizes.Add("A5");
        if(Fits(cfg,8.5,11)) sizes.Add("Letter");
        sizes.Add("Full");
        return new { source=source.ToString(), colors=colors.ToArray(), dpi=dpi.Distinct().OrderBy(i=>i).ToArray(),
                     sizes=sizes.ToArray(), duplex=source==ImageScannerScanSource.Feeder && device.FeederConfiguration.CanScanDuplex };
    }
    static bool Fits(IImageScannerSourceConfiguration cfg,double w,double h) {
        return cfg.MaxScanArea.Width+0.01>=w && cfg.MaxScanArea.Height+0.01>=h &&
               cfg.MinScanArea.Width<=w+0.01 && cfg.MinScanArea.Height<=h+0.01;
    }
    static IImageScannerSourceConfiguration Config(ImageScanner device,ImageScannerScanSource source) {
        return source==ImageScannerScanSource.Feeder ?
            (IImageScannerSourceConfiguration)device.FeederConfiguration : device.FlatbedConfiguration;
    }
    static Rect Configure(ImageScanner device,ImageScannerScanSource source,Job j) {
        if(!device.IsScanSourceSupported(source)) throw new UserError("此设备不支持所选扫描来源，请刷新。");
        var cfg=Config(device,source);
        var format=(IImageScannerFormatConfiguration)cfg;
        if(format.IsFormatSupported(ImageScannerFormat.Jpeg)) format.Format=ImageScannerFormat.Jpeg;
        else if(format.IsFormatSupported(ImageScannerFormat.Png)) format.Format=ImageScannerFormat.Png;
        else if(format.IsFormatSupported(ImageScannerFormat.DeviceIndependentBitmap))
            format.Format=ImageScannerFormat.DeviceIndependentBitmap;
        else throw new UserError("当前扫描仪没有可用的图像格式。");
        if(source==ImageScannerScanSource.Feeder) {
            var feeder=device.FeederConfiguration;
            if(j.both && !feeder.CanScanDuplex) throw new UserError("该进纸器未启用双面扫描。");
            if(feeder.CanScanDuplex) feeder.Duplex=j.both;
            if(feeder.Duplex!=j.both) throw new UserError("驱动未接受进纸器单双面设置。");
            if(feeder.CanAutoDetectPageSize) feeder.AutoDetectPageSize=false;
            feeder.MaxNumberOfPages=0; // All sheets until the input tray is empty.
        } else if(j.both) throw new UserError("玻璃板一次只能扫描一面。");
        if(cfg.IsAutoCroppingModeSupported(ImageScannerAutoCroppingMode.Disabled))
            cfg.AutoCroppingMode=ImageScannerAutoCroppingMode.Disabled;
        ImageScannerColorMode color;
        if(!Enum.TryParse(j.color,out color) || !cfg.IsColorModeSupported(color))
            throw new UserError("扫描仪不支持所选颜色，请重新选择。");
        cfg.ColorMode=color;
        if(j.dpi<50 || j.dpi>1200) throw new UserError("请重新选择分辨率。");
        cfg.DesiredResolution=new ImageScannerResolution { DpiX=j.dpi,DpiY=j.dpi };
        double w=cfg.MaxScanArea.Width,h=cfg.MaxScanArea.Height;
        switch(j.paper) {
            case "A4": w=210/25.4; h=297/25.4; break;
            case "A5": w=148/25.4; h=210/25.4; break;
            case "Letter": w=8.5; h=11; break;
            case "Full": break;
            default: throw new UserError("请重新选择原稿尺寸。");
        }
        if(!Fits(cfg,w,h)) throw new UserError("所选原稿超出扫描范围。");
        w=Math.Min(cfg.MaxScanArea.Width,Math.Max(cfg.MinScanArea.Width,w));
        h=Math.Min(cfg.MaxScanArea.Height,Math.Max(cfg.MinScanArea.Height,h));
        cfg.SelectedScanRegion=new Rect(0,0,w,h);
        var rect=cfg.SelectedScanRegion;
        if(rect.Width<=0 || rect.Height<=0 || Math.Abs(rect.Width-w)>.05 || Math.Abs(rect.Height-h)>.05)
            throw new UserError("驱动未接受原稿尺寸，请尝试“最大范围”。");
        return rect;
    }

#if !OFFLINE_TEST
    static object Acquire(ImageScanner scanner,ImageScannerScanSource source,Job job,Rect rect) {
        if(String.IsNullOrEmpty(job.output) || !Path.IsPathRooted(job.output))
            throw new UserError("扫描临时文件夹无效。");
        var directory=Path.GetFullPath(job.output);
        string stop=Path.Combine(directory,"cancel.flag");
        if(File.Exists(stop)) return new { cancelled=true };
        if(!Directory.Exists(directory) || Directory.EnumerateFileSystemEntries(directory).Any())
            throw new UserError("请重新开始扫描。");
        var folder=Wait(StorageFolder.GetFolderFromPathAsync(directory));
        if(File.Exists(stop)) return new { cancelled=true };
        var op=scanner.ScanFilesToFolderAsync(source,folder);
        bool cancelled=false;
        var clock=System.Diagnostics.Stopwatch.StartNew();
        while(op.Status==AsyncStatus.Started) {
            if(!cancelled && (File.Exists(stop) || clock.Elapsed.TotalMinutes>=20)) {
                op.Cancel();
                cancelled=true;
                clock.Restart();
            }
            if(cancelled && clock.Elapsed.TotalSeconds>=15)
                throw new UserError("扫描仪未确认取消，请检查机器后再试。");
            Thread.Sleep(100);
        }
        if(File.Exists(stop) || op.Status==AsyncStatus.Canceled) return new { cancelled=true };
        if(cancelled) throw new UserError("扫描超时，请检查设备。");
        if(op.Status==AsyncStatus.Error) throw op.ErrorCode ?? new IOException();
        var files=op.GetResults().ScannedFiles;
        if(files.Count==0) throw new UserError(source==ImageScannerScanSource.Feeder ?
            "进纸器没有读到原稿。请放入纸张并调整导纸板后重试。" : "没有获取到扫描图像，请重新放好原稿。");
        var names=new List<string>();
        foreach(var page in files) {
            if(!String.Equals(Path.GetDirectoryName(page.Path),directory,StringComparison.OrdinalIgnoreCase))
                throw new UserError("扫描文件位置不符合预期。");
            names.Add(Path.GetFileName(page.Path));
        }
        return new { files=names.ToArray(),width=rect.Width,height=rect.Height };
    }
#endif

    public static object Run(Job j) {
        try {
            if(j.action=="scanners") {
                var items=Wait(DeviceInformation.FindAllAsync(ImageScanner.GetDeviceSelector()));
                return new { devices=items.Select(x=>new { id=x.Id,name=x.Name }).ToArray() };
            }
            if(String.IsNullOrEmpty(j.scannerId)) throw new UserError("请先选择扫描仪。");
            var scanner=Wait(ImageScanner.FromIdAsync(j.scannerId));
            if(scanner==null) throw new UserError("无法打开扫描仪。请检查设备与 Windows 扫描驱动。");
            if(j.action=="scanOptions") {
                var sources=new List<object>();
                foreach(var kind in new[]{ImageScannerScanSource.Flatbed,ImageScannerScanSource.Feeder}) {
                    try {
                        var item=Describe(scanner,kind);
                        if(item!=null) sources.Add(item);
                    } catch(Exception) { if(kind==ImageScannerScanSource.Feeder && sources.Count==0) throw; }
                }
                if(sources.Count==0) throw new UserError("无法读取可用扫描来源，请检查扫描驱动并刷新。");
                return new { sources=sources };
            }
            if(j.source!="Flatbed" && j.source!="Feeder") throw new UserError("扫描来源无效。");
            var source=j.source=="Flatbed" ? ImageScannerScanSource.Flatbed : ImageScannerScanSource.Feeder;
            var rect=Configure(scanner,source,j);
            if(j.action=="scanCheck") return new { width=rect.Width,height=rect.Height,
                dpi=Config(scanner,source).ActualResolution.DpiX, color=Config(scanner,source).ColorMode.ToString(),
                both=source==ImageScannerScanSource.Feeder && scanner.FeederConfiguration.Duplex };
#if !OFFLINE_TEST
            if(j.action=="scan") return Acquire(scanner,source,j,rect);
#endif
            throw new UserError("不支持的扫描操作。");
        } catch(UserError) { throw; }
          catch(Exception ex) {
            uint code=unchecked((uint)ex.GetBaseException().HResult);
            string error;
            switch(code) {
                case 0x80210002: error="进纸器卡纸，请取出原稿后重试。"; break;
                case 0x80210003: error="进纸器没有纸，请放入原稿。"; break;
                case 0x80210004: error="进纸异常，请检查纸张和导纸板。"; break;
                case 0x80210005: case 0x8021000A: error="扫描仪离线或通信失败，请确认电源和连接。"; break;
                case 0x80210006: case 0x8021000D: error="扫描仪正忙，请关闭其他扫描软件后重试。"; break;
                case 0x80210016: error="请合上扫描仪盖板。"; break;
                case 0x80070005: error="无法访问扫描仪，请检查 Windows 扫描权限。"; break;
                default: error="未完成扫描，请检查设备、驱动和扫描选项。"; break;
            }
            throw new UserError(error+" (0x"+code.ToString("X8")+")");
        }
    }
}
