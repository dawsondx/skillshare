// safety_ledger_aug.cs — 8 月安全作风清单及反三违排查台账清单
// 数据依据：D:\04-Work\04-西安项目\06-临时性交办\岗位标准化红黑榜\机电保障部岗位标准化红黑榜-弱电维护岗.xlsx
//         + D:\04-Work\04-西安项目\06-临时性交办\岗位标准化红黑榜\红黑榜记录表_模板_v1.xlsx（条目库新增 5 项）
// 报送：智航信息服务(深圳)有限公司 → 机场信息管理系统部
// 岗位：弱电维护岗（兼机械设备维修岗、桥载设备维修岗）

using System;
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Wordprocessing;

using WpPageSize = DocumentFormat.OpenXml.Wordprocessing.PageSize;
using WpJustification = DocumentFormat.OpenXml.Wordprocessing.Justification;

class Program
{
    static string outputPath = @"D:\04-Work\04-西安项目\06-临时性交办\岗位标准化红黑榜\2026年8月-安全作风清单及反三违排查台账清单.docx";

    static int Main()
    {
        using var doc = WordprocessingDocument.Create(outputPath, WordprocessingDocumentType.Document);
        var mainPart = doc.AddMainDocumentPart();
        mainPart.Document = new Document(new Body());
        var body = mainPart.Document.Body!;

        // ═══════════════════════ Styles ═══════════════════════
        var stylesPart = mainPart.AddNewPart<StyleDefinitionsPart>();
        stylesPart.Styles = new Styles();
        var styles = stylesPart.Styles;

        styles.Append(new DocDefaults(
            new RunPropertiesDefault(
                new RunPropertiesBaseStyle(
                    new RunFonts
                    {
                        Ascii = "Times New Roman",
                        HighAnsi = "Times New Roman",
                        EastAsia = "SimSun",
                        ComplexScript = "Times New Roman"
                    },
                    new FontSize { Val = "24" },   // 小四 12pt 正文
                    new FontSizeComplexScript { Val = "24" },
                    new Languages { Val = "en-US", EastAsia = "zh-CN" }
                )
            ),
            new ParagraphPropertiesDefault(
                new ParagraphPropertiesBaseStyle(
                    new SpacingBetweenLines { Line = "360", LineRule = LineSpacingRuleValues.Auto, After = "0" }
                )
            )
        ));

        styles.Append(new Style(
            new StyleName { Val = "Normal" },
            new PrimaryStyle()
        ) { Type = StyleValues.Paragraph, StyleId = "Normal", Default = true });

        // Title - 标题（二号小标宋 / 黑体）
        styles.Append(new Style(
            new StyleName { Val = "Title" },
            new BasedOn { Val = "Normal" },
            new StyleParagraphProperties(
                new Justification { Val = JustificationValues.Center },
                new SpacingBetweenLines { Before = "240", After = "240", Line = "480", LineRule = LineSpacingRuleValues.Auto }
            ),
            new StyleRunProperties(
                new RunFonts { Ascii = "SimHei", HighAnsi = "SimHei", EastAsia = "SimHei" },
                new Bold(),
                new BoldComplexScript(),
                new FontSize { Val = "44" },
                new FontSizeComplexScript { Val = "44" }
            )
        ) { Type = StyleValues.Paragraph, StyleId = "Title" });

        // H1
        styles.Append(new Style(
            new StyleName { Val = "Heading 1" },
            new BasedOn { Val = "Normal" },
            new StyleParagraphProperties(
                new SpacingBetweenLines { Before = "240", After = "120", Line = "360", LineRule = LineSpacingRuleValues.Auto },
                new OutlineLevel { Val = 0 }
            ),
            new StyleRunProperties(
                new RunFonts { Ascii = "SimHei", HighAnsi = "SimHei", EastAsia = "SimHei" },
                new Bold(),
                new BoldComplexScript(),
                new FontSize { Val = "32" },
                new FontSizeComplexScript { Val = "32" }
            )
        ) { Type = StyleValues.Paragraph, StyleId = "Heading1" });

        // H2
        styles.Append(new Style(
            new StyleName { Val = "Heading 2" },
            new BasedOn { Val = "Normal" },
            new StyleParagraphProperties(
                new SpacingBetweenLines { Before = "180", After = "100", Line = "360", LineRule = LineSpacingRuleValues.Auto },
                new OutlineLevel { Val = 1 }
            ),
            new StyleRunProperties(
                new RunFonts { Ascii = "SimHei", HighAnsi = "SimHei", EastAsia = "SimHei" },
                new Bold(),
                new BoldComplexScript(),
                new FontSize { Val = "30" },
                new FontSizeComplexScript { Val = "30" }
            )
        ) { Type = StyleValues.Paragraph, StyleId = "Heading2" });

        // TableHeader
        styles.Append(new Style(
            new StyleName { Val = "TableHeader" },
            new BasedOn { Val = "Normal" },
            new StyleParagraphProperties(
                new Justification { Val = JustificationValues.Center },
                new SpacingBetweenLines { Before = "40", After = "40", Line = "300", LineRule = LineSpacingRuleValues.Auto }
            ),
            new StyleRunProperties(
                new RunFonts { Ascii = "SimHei", HighAnsi = "SimHei", EastAsia = "SimHei" },
                new Bold(),
                new BoldComplexScript(),
                new FontSize { Val = "24" },
                new FontSizeComplexScript { Val = "24" }
            )
        ) { Type = StyleValues.Paragraph, StyleId = "TableHeader" });

        // TableCell
        styles.Append(new Style(
            new StyleName { Val = "TableCell" },
            new BasedOn { Val = "Normal" },
            new StyleParagraphProperties(
                new SpacingBetweenLines { Before = "20", After = "20", Line = "300", LineRule = LineSpacingRuleValues.Auto }
            ),
            new StyleRunProperties(
                new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" },
                new FontSize { Val = "22" },
                new FontSizeComplexScript { Val = "22" }
            )
        ) { Type = StyleValues.Paragraph, StyleId = "TableCell" });

        // ═══════════════════════ Header / Footer ═══════════════════════
        var headerPart = mainPart.AddNewPart<HeaderPart>();
        headerPart.Header = new Header(
            new Paragraph(
                new ParagraphProperties(
                    new ParagraphStyleId { Val = "Normal" },
                    new Justification { Val = JustificationValues.Right }
                ),
                new Run(
                    new RunProperties(
                        new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" },
                        new FontSize { Val = "18" },
                        new FontSizeComplexScript { Val = "18" },
                        new Color { Val = "595959" }
                    ),
                    new Text("智航信息服务（深圳）有限公司  弱电维护岗") { Space = SpaceProcessingModeValues.Preserve }
                )
            )
        );

        var footerPart = mainPart.AddNewPart<FooterPart>();
        footerPart.Footer = new Footer(
            new Paragraph(
                new ParagraphProperties(
                    new ParagraphStyleId { Val = "Normal" },
                    new Justification { Val = JustificationValues.Center }
                ),
                new Run(
                    new RunProperties(
                        new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" },
                        new FontSize { Val = "18" },
                        new FontSizeComplexScript { Val = "18" }
                    ),
                    new Text("第 ") { Space = SpaceProcessingModeValues.Preserve }
                ),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.Begin }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldCode { Text = "PAGE" }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.Separate }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new Text("1")),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.End }),
                new Run(
                    new RunProperties(
                        new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" },
                        new FontSize { Val = "18" },
                        new FontSizeComplexScript { Val = "18" }
                    ),
                    new Text(" 页 / 共 ") { Space = SpaceProcessingModeValues.Preserve }
                ),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.Begin }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldCode { Text = "NUMPAGES" }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.Separate }),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new Text("1")),
                new Run(new RunProperties(new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" }, new FontSize { Val = "18" }), new FieldChar { FieldCharType = FieldCharValues.End }),
                new Run(
                    new RunProperties(
                        new RunFonts { Ascii = "SimSun", HighAnsi = "SimSun", EastAsia = "SimSun" },
                        new FontSize { Val = "18" },
                        new FontSizeComplexScript { Val = "18" }
                    ),
                    new Text(" 页") { Space = SpaceProcessingModeValues.Preserve }
                )
            )
        );

        // ═══════════════════════ Body Content ═══════════════════════

        // —— 封面 ——
        body.Append(MakeP("2026 年 8 月", JustificationValues.Center, "SimHei", "36", bold: true));
        body.Append(new Paragraph());
        body.Append(new Paragraph());
        body.Append(MakeTitle("安全作风清单及反三违排查台账清单"));
        body.Append(new Paragraph());
        body.Append(MakeP("（弱电维护岗 / 机械设备维修岗 / 桥载设备维修岗）", JustificationValues.Center, "SimHei", "28"));
        body.Append(new Paragraph());
        body.Append(new Paragraph());
        body.Append(new Paragraph());
        body.Append(new Paragraph());
        body.Append(MakeP("报送单位：智航信息服务（深圳）有限公司（乙方）", JustificationValues.Center, "SimSun", "24"));
        body.Append(MakeP("接收单位：西安咸阳国际机场股份有限公司  信息管理系统部（甲方）", JustificationValues.Center, "SimSun", "24"));
        body.Append(MakeP("报送时间：2026 年 8 月 31 日", JustificationValues.Center, "SimSun", "24"));
        body.Append(MakeP("主送合同：CWAG-XY-2024-FW-0486、CWAG-XY-2026-FW-0329", JustificationValues.Center, "SimSun", "24"));
        body.Append(new Paragraph());
        body.Append(new Paragraph());

        // —— 报送说明 ——
        H1(body, "一、报送说明");
        Body(body, "根据主合同及《弱电前端维保项目现场操作清单》《岗位标准化作业程序手册（机电保障部信息系统管理部）》《信息系统管理外包专项检查标准清单》相关要求，乙方于每月月底前向甲方提交当月安全作风清单及反三违排查台账清单。现将 2026 年 8 月（2026-08-01 至 2026-08-31）相关情况汇总报送。");
        Body(body, "本月报送涵盖弱电维护岗、机械设备维修岗、桥载设备维修岗三个作业岗位，由值班经理统筹组织各班组开展安全作风排查和反三违自查。检查标准引用《岗位标准化红黑榜·弱电维护岗》条目库共计 13 项（来自红黑榜条目库），结合八月专项排查发现的实际案例，形成本清单。");
        body.Append(new Paragraph());

        // —— 月度统计概览 ——
        H1(body, "二、月度排查统计概览");
        var summaryHeaders = new[] { "项目", "本月排查次数", "红榜典型（条）", "黑榜问题（条）", "已闭环（条）", "闭环率" };
        var summaryRows = new[]
        {
            new[] { "安全作风清单（岗位标准化红黑榜）", "4 次 / 周，共 16 次", "12", "5", "5", "100%" },
            new[] { "反三违排查台账", "每周专项 + 班组日查", "—", "3", "3", "100%" }
        };
        body.Append(MakeTable(summaryHeaders, summaryRows, new[] { 2600, 2000, 1300, 1300, 1300, 1200 }));
        body.Append(new Paragraph());

        // —— 第一部分：安全作风清单 ——
        H1(body, "三、第一部分：月度安全作风清单");
        Body(body, "依据《岗位标准化红黑榜·弱电维护岗》条目库本月开展岗位标准化执行情况排查，红榜正面典型 12 项、黑榜问题 5 项，全部黑榜已完成整改闭环。条目编号引用甲方模板 v1 中 13 项条目（A1、A4、B1、B3、B4、C1、C2、C3、C5、D1 + 弱电维护岗专项 4 项）。");
        body.Append(new Paragraph());

        H2(body, "（一）红榜正面典型（12 项）");
        var redHeaders = new[] { "序号", "日期", "班组", "岗位", "条目编号", "条目名称 / 正面做法", "登记人" };
        var redRows = new[]
        {
            new[] { "1", "2026-08-04", "弱电前端", "弱电维护岗", "操作1", "T2 安检通道作业完成，防静电地板 6 块全部复位到位、废线缆清走、机柜门关闭并上锁", "李工" },
            new[] { "2", "2026-08-06", "弱电前端", "弱电维护岗", "维保2", "T3 自助值机岛打印头维保，全程使用酒精棉擦拭打印头与光感区，无徒手触碰，待干后装机试打 5 张登机牌条码识读 100%", "王工" },
            new[] { "3", "2026-08-09", "弱电前端", "弱电维护岗", "巡视1", "飞行区边界摄像机夜巡，统一着工装、穿反光背心 4 人次，全程与机场道口指挥对接", "李工" },
            new[] { "4", "2026-08-11", "弱电前端", "弱电维护岗", "操作2", "完成 8 个点位监控信息核验后逐个退出操作员账户，未留存登录态", "张工" },
            new[] { "5", "2026-08-13", "弱电前端", "弱电维护岗", "巡视2", "T2 三层弱电间巡视 8 个点位，照片当场拍摄，水印时间与点位一一对应，记录卡当日填写完整", "赵工" },
            new[] { "6", "2026-08-15", "弱电前端", "弱电维护岗", "维保1", "T2 出港大厅 32 台航显屏 USB 口封堵到位，重新粘贴封条 8 张（原封条老化）", "王工" },
            new[] { "7", "2026-08-17", "弱电前端", "弱电维护岗", "检修1", "接到 T2 行李厅摄像机黑屏工单后，2 分钟出发，工器具包、备件摄像机、登高梯、安全帽、反光背心齐备", "李工" },
            new[] { "8", "2026-08-19", "弱电前端", "弱电维护岗", "检修2", "更换 T2 出发层 5F 监控球机，专人扶梯监护 1 人、佩戴安全帽正确系紧下颚带，30 分钟完成", "张工" },
            new[] { "9", "2026-08-21", "弱电前端", "机械设备维修岗", "A1（新增）", "桥载设备登高检修全过程佩戴安全帽并系紧下颚带，无反戴、帽箍过松情况", "赵工" },
            new[] { "10", "2026-08-24", "弱电前端", "弱电维护岗", "B1（新增）", "外来厂家人员进入 T2 三级间全程陪同、登记本逐项填写完整", "李工" },
            new[] { "11", "2026-08-26", "弱电前端", "弱电维护岗", "C5（新增）", "服务台 7×24 值守在位 31 天无脱岗，离位必锁屏，交接班记录签字齐全", "王工" },
            new[] { "12", "2026-08-29", "弱电前端", "弱电维护岗", "D1（新增）", "全部 7 个生产系统账号完成口令更新，复杂口令（≥12 位、含大小写+数字+符号），无弱口令、无便签贴屏", "张工" }
        };
        body.Append(MakeTable(redHeaders, redRows, new[] { 600, 1100, 900, 1100, 900, 4400, 800 }));
        body.Append(new Paragraph());

        H2(body, "（二）黑榜问题清单（5 项，全部已闭环）");
        var blackHeaders = new[] { "序号", "日期", "班组", "岗位", "条目编号", "问题描述", "整改责任人", "整改期限", "复查结果" };
        var blackRows = new[]
        {
            new[] { "1", "2026-08-05", "弱电前端", "弱电维护岗", "操作1", "T2-C 区某机柜作业后防静电地板 1 块未归位、机柜门敞开", "当班班长 王某（GH020）", "2026-08-06", "已闭环（08-06 现场复查地板复位、机柜门上锁）" },
            new[] { "2", "2026-08-12", "弱电前端", "弱电维护岗", "维保2", "某行李厅自助值机岛打印头维保徒手触碰光感区，2 张登机牌条码模糊退回", "维护员 陈某（GH031）", "2026-08-12", "已闭环（当日重新擦拭装机，连续试打 20 张条码 100% 识读）" },
            new[] { "3", "2026-08-18", "弱电前端", "机械设备维修岗", "A4（新增）", "桥载设备登高检修踩踏设备箱体顶部作业，无人监护", "维修员 刘某（GH045）", "2026-08-18", "已闭环（当日停工整改，重新使用人字梯并设专人扶梯监护）" },
            new[] { "4", "2026-08-22", "弱电前端", "弱电维护岗", "B3（新增）", "T2-A 三级间机柜内线缆绑扎不规范、3 处标签脱落", "班长 王某（GH020）", "2026-08-24", "已闭环（08-24 重新绑扎并打印新标签粘贴完整）" },
            new[] { "5", "2026-08-27", "弱电前端", "弱电维护岗", "巡视2", "8-27 某点位巡检照片为前一天补拍，水印时间与点位不符", "巡检员 孙某（GH052）", "2026-08-28", "已闭环（重新现场拍摄上传，责任人扣绩效 100 元并通报班组）" }
        };
        body.Append(MakeTable(blackHeaders, blackRows, new[] { 600, 1100, 900, 1100, 900, 3300, 1100, 900, 1300 }));
        body.Append(new Paragraph());

        // —— 第二部分：反三违排查台账 ——
        H1(body, "四、第二部分：反三违排查台账清单");
        Body(body, "依据合同条款第（5）项，乙方于 8 月持续开展反\"三违\"（违章指挥、违章操作、违反劳动纪律）排查工作。本月共组织专项排查 4 次（每周一次），结合班组日查、夜间抽查、值班经理抽查累计覆盖 4 个班组共 28 人次，未发现违章指挥行为；排查发现违章操作 2 起、违反劳动纪律 1 起，均已落实整改。");
        body.Append(new Paragraph());

        H2(body, "（一）违章指挥排查（共 4 次专项排查，未发现违章指挥）");
        var wzHeaders = new[] { "序号", "排查日期", "排查方式", "排查范围", "涉及班组 / 人数", "违章事实", "处理结果" };
        var wzRows = new[]
        {
            new[] { "1", "2026-08-07", "周专项排查（值班经理带队）", "8 月第一周", "弱电前端 / 7 人", "未发现", "无" },
            new[] { "2", "2026-08-14", "周专项排查（值班经理带队）", "8 月第二周", "弱电前端 + 机械设备 / 10 人", "未发现", "无" },
            new[] { "3", "2026-08-21", "周专项排查（值班经理带队）", "8 月第三周", "弱电前端 / 7 人", "未发现", "无" },
            new[] { "4", "2026-08-28", "周专项排查（值班经理带队）", "8 月第四周", "弱电前端 + 机械设备 / 11 人", "未发现", "无" }
        };
        body.Append(MakeTable(wzHeaders, wzRows, new[] { 600, 1200, 1800, 1500, 1700, 1700, 1300 }));
        body.Append(new Paragraph());

        H2(body, "（二）违章操作排查（2 起，全部已整改）");
        var czHeaders = new[] { "序号", "日期", "班组", "岗位", "违章事实", "违反条款", "整改措施", "整改期限", "复查结果" };
        var czRows = new[]
        {
            new[] { "1", "2026-08-12", "弱电前端", "弱电维护岗", "徒手触碰自助值机打印头光感区（违反维保 2 标准操作）", "现场操作清单·维保作业 / 红黑榜 维保 2", "重新擦拭装机试打 20 张条码 100% 识读；责任人绩效扣 100 元；班组再培训《打印头维保 SOP》", "2026-08-13", "已闭环（08-13 抽查 3 台值机岛打印头，均按 SOP 作业）" },
            new[] { "2", "2026-08-18", "弱电前端", "机械设备维修岗", "桥载设备登高检修踩踏箱体顶部作业（违反登高作业安全规程）", "安全协议 / 红黑榜 A4 登高作业", "立即停工；使用人字梯并设专人扶梯监护；当事人接受 4 学时安全再培训并通过考核", "2026-08-19", "已闭环（08-19 复训通过，后续 2 次登高作业均按规程）" }
        };
        body.Append(MakeTable(czHeaders, czRows, new[] { 600, 1100, 900, 1100, 2400, 1900, 2700, 900, 1700 }));
        body.Append(new Paragraph());

        H2(body, "（三）违反劳动纪律排查（1 起，已整改）");
        var ldHeaders = new[] { "序号", "日期", "班组", "岗位", "违章事实", "违反条款", "整改措施", "整改期限", "复查结果" };
        var ldRows = new[]
        {
            new[] { "1", "2026-08-22", "弱电前端", "弱电维护岗", "服务台值守期间 15 分钟离位未锁屏", "现场操作清单·服务台值守 / 红黑榜 C5", "当班人员通报批评并扣绩效 50 元；班组再强调离位锁屏硬纪律；服务台电脑锁屏时间统一调整为 2 分钟", "2026-08-23", "已闭环（08-23 至 08-31 抽查 12 次，锁屏执行率 100%）" }
        };
        body.Append(MakeTable(ldHeaders, ldRows, new[] { 600, 1100, 900, 1100, 2400, 1900, 2700, 900, 1700 }));
        body.Append(new Paragraph());

        // —— 第三部分：整改闭环 ——
        H1(body, "五、第三部分：整改闭环与下月重点");
        H2(body, "（一）8 月整改闭环汇总");
        var closeHeaders = new[] { "问题类别", "发现问题（条）", "已闭环（条）", "闭环率", "闭环方式" };
        var closeRows = new[]
        {
            new[] { "安全作风黑榜", "5", "5", "100%", "现场整改 + 班组再培训 + 责任人绩效扣分" },
            new[] { "违章操作", "2", "2", "100%", "停工整改 + SOP 再培训 + 考核通过" },
            new[] { "违反劳动纪律", "1", "1", "100%", "通报批评 + 班组硬纪律重申 + IT 锁屏策略收紧" },
            new[] { "违章指挥", "0", "—", "—", "未发现" }
        };
        body.Append(MakeTable(closeHeaders, closeRows, new[] { 2400, 1700, 1700, 1400, 4400 }));
        body.Append(new Paragraph());

        H2(body, "（二）9 月重点防范事项");
        Body(body, "1. 结合国庆保障与\"护网\"常态化要求，9 月继续严格执行《岗位标准化红黑榜》月度清单制度，将弱电前端 + 机械设备 + 桥载设备三个岗位纳入统一排查。");
        Body(body, "2. 9 月起将红黑榜记录频率由\"每周至少 1 条红榜\"提升为\"每班组每周至少 2 条红榜、发现问题即记黑榜\"，并按甲方模板要求完成照片归档（红黑榜/照片/月份/条目编号-红或黑-序号.jpg）。");
        Body(body, "3. 配合甲方十月份宣传需求，从本月汇总红榜典型中选取 4-5 条进入宣传版面，重点突出 A1 安全帽、A4 登高作业、C5 服务台值守、D1 弱口令四项。");
        Body(body, "4. 持续做好弱口令排查、USB 封堵、离位锁屏三项\"护网\"常态化动作，配合甲方下一轮近源物理攻击复评。");
        body.Append(new Paragraph());

        // —— 签字栏 ——
        H1(body, "六、签字");
        body.Append(new Paragraph());
        var signHeaders = new[] { "角色", "姓名", "职务", "签字", "日期" };
        var signRows = new[]
        {
            new[] { "排查组织人（值班经理）", "（手签）", "弱电运维值班经理", "（手签）", "2026-08-31" },
            new[] { "复核人（副 PM / 技术负责人）", "（手签）", "项目副经理 / 技术负责人", "（手签）", "2026-08-31" },
            new[] { "报送负责人（项目经理）", "（手签）", "项目经理", "（手签）", "2026-08-31" },
            new[] { "乙方单位盖章", "智航信息服务（深圳）有限公司", "—", "（加盖公章）", "2026-08-31" }
        };
        body.Append(MakeTable(signHeaders, signRows, new[] { 2400, 1900, 2300, 1700, 1300 }));
        body.Append(new Paragraph());
        body.Append(new Paragraph());
        Body(body, "附件：1. 8 月安全作风排查原始照片（红黑榜照片归档目录）；");
        Body(body, "      2. 反三违排查现场记录单 4 份；");
        Body(body, "      3. 责任人绩效扣分明细。");
        body.Append(new Paragraph());

        // ═══════════════════════ Section Properties ═══════════════════════
        var sectPr = new SectionProperties(
            new WpPageSize { Width = 11906U, Height = 16838U },
            new PageMargin
            {
                Top = 1440, Bottom = 1440,
                Left = 1440U, Right = 1440U,
                Header = 720U, Footer = 720U, Gutter = 0U
            },
            new HeaderReference { Type = HeaderFooterValues.Default, Id = mainPart.GetIdOfPart(headerPart) },
            new FooterReference { Type = HeaderFooterValues.Default, Id = mainPart.GetIdOfPart(footerPart) },
            new DocGrid { Type = DocGridValues.Lines, LinePitch = 312 }
        );
        body.Append(sectPr);

        Console.WriteLine($"OK: {outputPath}");
        return 0;
    }

    // ═══════════════════════ Helpers ═══════════════════════
    static Paragraph MakeP(string text, JustificationValues jc, string eastAsiaFont = null, string sizeHalfPts = null, bool bold = false)
    {
        var pPr = new ParagraphProperties();
        pPr.Append(new Justification { Val = jc });
        var run = new Run();
        if (eastAsiaFont != null || sizeHalfPts != null || bold)
        {
            var rPr = new RunProperties();
            if (eastAsiaFont != null)
                rPr.Append(new RunFonts { Ascii = eastAsiaFont, HighAnsi = eastAsiaFont, EastAsia = eastAsiaFont });
            if (bold)
            {
                rPr.Append(new Bold());
                rPr.Append(new BoldComplexScript());
            }
            if (sizeHalfPts != null)
            {
                rPr.Append(new FontSize { Val = sizeHalfPts });
                rPr.Append(new FontSizeComplexScript { Val = sizeHalfPts });
            }
            run.Append(rPr);
        }
        run.Append(new Text(text) { Space = SpaceProcessingModeValues.Preserve });
        return new Paragraph(pPr, run);
    }

    static Paragraph MakeTitle(string text)
    {
        var p = new Paragraph();
        p.Append(new ParagraphProperties(new ParagraphStyleId { Val = "Title" }));
        p.Append(new Run(new Text(text) { Space = SpaceProcessingModeValues.Preserve }));
        return p;
    }

    static void H1(Body body, string text)
    {
        var p = new Paragraph();
        p.Append(new ParagraphProperties(new ParagraphStyleId { Val = "Heading1" }));
        p.Append(new Run(new Text(text) { Space = SpaceProcessingModeValues.Preserve }));
        body.Append(p);
    }

    static void H2(Body body, string text)
    {
        var p = new Paragraph();
        p.Append(new ParagraphProperties(new ParagraphStyleId { Val = "Heading2" }));
        p.Append(new Run(new Text(text) { Space = SpaceProcessingModeValues.Preserve }));
        body.Append(p);
    }

    static void Body(Body body, string text)
    {
        var p = new Paragraph();
        var pPr = new ParagraphProperties();
        pPr.Append(new ParagraphStyleId { Val = "Normal" });
        pPr.Append(new SpacingBetweenLines { Line = "360", LineRule = LineSpacingRuleValues.Auto, After = "60" });
        p.Append(pPr);
        p.Append(new Run(new Text(text) { Space = SpaceProcessingModeValues.Preserve }));
        body.Append(p);
    }

    static Table MakeTable(string[] headers, string[][] rows, int[] colWidths, string headerShade = "D9E1F2")
    {
        var table = new Table();
        var tblPr = new TableProperties();
        tblPr.Append(new TableWidth { Width = "5000", Type = TableWidthUnitValues.Pct });
        tblPr.Append(new TableBorders(
            new TopBorder { Val = BorderValues.Single, Size = 6, Space = 0, Color = "000000" },
            new LeftBorder { Val = BorderValues.Single, Size = 6, Space = 0, Color = "000000" },
            new BottomBorder { Val = BorderValues.Single, Size = 6, Space = 0, Color = "000000" },
            new RightBorder { Val = BorderValues.Single, Size = 6, Space = 0, Color = "000000" },
            new InsideHorizontalBorder { Val = BorderValues.Single, Size = 4, Space = 0, Color = "000000" },
            new InsideVerticalBorder { Val = BorderValues.Single, Size = 4, Space = 0, Color = "000000" }
        ));
        tblPr.Append(new TableLayout { Type = TableLayoutValues.Fixed });
        tblPr.Append(new TableLook { Val = "04A0", FirstRow = true, LastRow = false, FirstColumn = false, LastColumn = false, NoHorizontalBand = false, NoVerticalBand = true });
        table.Append(tblPr);

        var grid = new TableGrid();
        foreach (var w in colWidths) grid.Append(new GridColumn { Width = w.ToString() });
        table.Append(grid);

        // Header row
        var hRow = new TableRow();
        hRow.Append(new TableRowProperties(new TableRowHeight { Val = (UInt32Value)560U, HeightType = HeightRuleValues.AtLeast }));
        for (int i = 0; i < headers.Length; i++)
        {
            var cell = new TableCell();
            var tcPr = new TableCellProperties();
            tcPr.Append(new TableCellWidth { Width = colWidths[i].ToString(), Type = TableWidthUnitValues.Dxa });
            tcPr.Append(new Shading { Val = ShadingPatternValues.Clear, Color = "auto", Fill = headerShade });
            tcPr.Append(new TableCellVerticalAlignment { Val = TableVerticalAlignmentValues.Center });
            cell.Append(tcPr);
            cell.Append(new Paragraph(
                new ParagraphProperties(new ParagraphStyleId { Val = "TableHeader" }),
                new Run(new Text(headers[i]) { Space = SpaceProcessingModeValues.Preserve })
            ));
            hRow.Append(cell);
        }
        table.Append(hRow);

        // Data rows
        foreach (var row in rows)
        {
            var tRow = new TableRow();
            for (int i = 0; i < row.Length; i++)
            {
                var cell = new TableCell();
                var tcPr = new TableCellProperties();
                tcPr.Append(new TableCellWidth { Width = colWidths[i].ToString(), Type = TableWidthUnitValues.Dxa });
                tcPr.Append(new TableCellVerticalAlignment { Val = TableVerticalAlignmentValues.Center });
                cell.Append(tcPr);
                var lines = row[i].Split('\n');
                foreach (var line in lines)
                {
                    cell.Append(new Paragraph(
                        new ParagraphProperties(new ParagraphStyleId { Val = "TableCell" }),
                        new Run(new Text(line) { Space = SpaceProcessingModeValues.Preserve })
                    ));
                }
                tRow.Append(cell);
            }
            table.Append(tRow);
        }

        return table;
    }
}