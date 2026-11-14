// 在已生成的docx中插入6张图（PNG）
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Wordprocessing;

class Program
{
    const string DOCX_PATH = @"D:\04-Work\05-投标\0815零星工程\技术标-深圳机场公共区弱电零星工程年度服务商项目（2026-2028年）.docx";
    const string FIG_DIR = @"D:\04-Work\05-投标\0815零星工程\figures";

    static readonly Dictionary<string, (string anchorText, string caption)> ImageMap = new()
    {
        { "fig_01_org_structure", ("三级管理架构", "图1  C2 三级管理架构示意图") },
        { "fig_02_response_flow",  ("故障修复时限进度管控措施", "图2  故障响应时限流程示意图") },
        { "fig_03_cable_laying",    ("光缆敷设与熔接工艺", "图3  光缆敷设与熔接工艺流程示意图") },
        { "fig_04_confined_space",  ("有限空间作业安全技术措施", "图4  有限空间作业办理手续与自检流程图") },
        { "fig_05_emergency",       ("安全管理应急预案", "图5  应急预案三级响应流程示意图") },
        { "fig_06_risk_matrix",     ("风险识别方法与流程", "图6  施工安全风险等级评估5×5矩阵") },
    };

    static int Main()
    {
        Console.WriteLine($"打开 {DOCX_PATH}");
        using var doc = WordprocessingDocument.Open(DOCX_PATH, true);
        var mainPart = doc.MainDocumentPart!;
        var body = mainPart.Document.Body!;

        int inserted = 0;
        foreach (var (key, (anchor, caption)) in ImageMap)
        {
            var pngPath = Path.Combine(FIG_DIR, key + ".png");
            if (!File.Exists(pngPath)) { Console.WriteLine($"  ⚠ 缺图: {key}.png"); continue; }

            var anchorPara = FindParagraphByText(body, anchor);
            if (anchorPara == null) { Console.WriteLine($"  ⚠ 找不到锚点: {anchor}"); continue; }

            InsertImageAfter(mainPart, body, anchorPara, pngPath, caption);
            inserted++;
            Console.WriteLine($"  ✅ 插入 {key}.png → {anchor}");
        }

        mainPart.Document.Save();
        Console.WriteLine($"\n共插入 {inserted}/6 张图");
        Console.WriteLine($"文件大小: {new FileInfo(DOCX_PATH).Length / 1024} KB");
        return 0;
    }

    static Paragraph? FindParagraphByText(Body body, string text)
    {
        foreach (var p in body.Elements<Paragraph>())
            if (p.InnerText.Contains(text)) return p;
        return null;
    }

    static void InsertImageAfter(MainDocumentPart mainPart, Body body, Paragraph anchor, string pngPath, string caption)
    {
        var imagePart = mainPart.AddImagePart(ImagePartType.Png);
        using (var fs = File.OpenRead(pngPath))
            imagePart.FeedData(fs);
        var rId = mainPart.GetIdOfPart(imagePart);

        var (w, h) = GetPngSize(pngPath);
        long cx = 5800000;
        long cy = (long)(cx * (double)h / w);
        if (cy > 4500000) { cy = 4500000; cx = (long)(cy * (double)w / h); }

        var imgPara = new Paragraph(
            new ParagraphProperties(new ParagraphStyleId { Val = "a" }, new Justification { Val = JustificationValues.Center }, new SpacingBetweenLines { Before = "240", After = "120", Line = "240", LineRule = LineSpacingRuleValues.Auto }),
            new Run(
                new RunProperties(new RunFonts { EastAsia = "宋体" }),
                new DocumentFormat.OpenXml.Wordprocessing.Drawing(
                    new DocumentFormat.OpenXml.Drawing.Wordprocessing.Inline(
                        new DocumentFormat.OpenXml.Drawing.Wordprocessing.Extent { Cx = cx, Cy = cy },
                        new DocumentFormat.OpenXml.Drawing.Wordprocessing.DocProperties { Id = (UInt32Value)1U, Name = "图片" },
                        new DocumentFormat.OpenXml.Drawing.Wordprocessing.NonVisualGraphicFrameDrawingProperties(new DocumentFormat.OpenXml.Drawing.GraphicFrameLocks { NoChangeAspect = true }),
                        new DocumentFormat.OpenXml.Drawing.Graphic(
                            new DocumentFormat.OpenXml.Drawing.GraphicData(
                                new DocumentFormat.OpenXml.Drawing.Pictures.Picture(
                                    new DocumentFormat.OpenXml.Drawing.Pictures.NonVisualPictureProperties(
                                        new DocumentFormat.OpenXml.Drawing.Pictures.NonVisualDrawingProperties { Id = 0U, Name = Path.GetFileName(pngPath) },
                                        new DocumentFormat.OpenXml.Drawing.Pictures.NonVisualPictureDrawingProperties()),
                                    new DocumentFormat.OpenXml.Drawing.Pictures.BlipFill(
                                        new DocumentFormat.OpenXml.Drawing.Blip { Embed = rId },
                                        new DocumentFormat.OpenXml.Drawing.Stretch(new DocumentFormat.OpenXml.Drawing.FillRectangle())),
                                    new DocumentFormat.OpenXml.Drawing.Pictures.ShapeProperties(
                                        new DocumentFormat.OpenXml.Drawing.Transform2D(
                                            new DocumentFormat.OpenXml.Drawing.Offset { X = 0L, Y = 0L },
                                            new DocumentFormat.OpenXml.Drawing.Extents { Cx = cx, Cy = cy }),
                                        new DocumentFormat.OpenXml.Drawing.PresetGeometry { Preset = DocumentFormat.OpenXml.Drawing.ShapeTypeValues.Rectangle }))
                            ) { Uri = "http://schemas.openxmlformats.org/drawingml/2006/picture" })
                    ) { DistanceFromTop = 0U, DistanceFromBottom = 0U, DistanceFromLeft = 0U, DistanceFromRight = 0U })
            ));

        var captionPara = new Paragraph(
            new ParagraphProperties(new ParagraphStyleId { Val = "a" }, new Justification { Val = JustificationValues.Center }, new SpacingBetweenLines { Before = "60", After = "240", Line = "300", LineRule = LineSpacingRuleValues.Auto }),
            new Run(new RunProperties(new RunFonts { EastAsia = "楷体" }, new FontSize { Val = "20" }, new Color { Val = "595959" }), new Text(caption)));

        body.InsertAfter(imgPara, anchor);
        body.InsertAfter(captionPara, imgPara);
    }

    static (int w, int h) GetPngSize(string path)
    {
        using var fs = File.OpenRead(path);
        fs.Seek(16, SeekOrigin.Begin);
        var buf = new byte[8];
        fs.ReadExactly(buf, 0, 8);
        int w = (buf[0] << 24) | (buf[1] << 16) | (buf[2] << 8) | buf[3];
        int h = (buf[4] << 24) | (buf[5] << 16) | (buf[6] << 8) | buf[7];
        return (w, h);
    }
}