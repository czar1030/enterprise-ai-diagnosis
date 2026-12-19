# 诊断台 · 企业 AI 转型快速诊断

项目 #31 的本地全栈演示。它用 10 个顾问式问题收集企业现状，在 20 分钟内筛选价值场景，生成包含启动决策、现状判断、3 个可落地智能体建议、7 天验证计划、工期节奏和价格区间依据的报告。

## 启动

需要 Python 3.10 或以上版本，不依赖第三方包。

```powershell
python server.py
```

电脑打开 <http://localhost:8787>。需要用手机现场体验时，把 `localhost` 换成这台电脑的局域网 IP，并确保手机和电脑在同一 Wi-Fi。

数据库文件为 `data/diagnosis.db`，首次启动会自动建表并写入 3 家虚构企业的样例报告和 21 条专业知识源。知识库按经营价值与转型、规模化与组织、战略与政策、治理与风险底座分类，每条来源包含核心要求、诊断核对项和建议留存的证据材料。真实诊断会话、逐条回答和报告也会写入 SQLite，刷新页面不会丢失已下载的报告。

## 现场演示

1. 点击「快速诊断」，用 10 个问题完成一轮对话。选定业务焦点后，第 6 题会动态追问对应的数据类型，例如客服工单、客流量与订单、销售报价或制度资料，并允许上传 TXT、Markdown、CSV、JSON 或 DOCX 资料。系统在本机提取文本并脱敏，只保存脱敏副本，原文件不落库。
2. 展示右侧报告中的启动决策、现状、3 个智能体、7 天验证计划、工期和价格区间。
3. 点击「下载 Markdown」或「打印 / PDF」。
4. 切到「样例报告」，打开拾光家居、岸线冷链、青禾医疗中的任意一份。
5. 打开「专业知识库」，先展示经营价值与规模化资料，再用分类筛选查看 NIST、ISO/IEC、中国法律法规和生成式 AI 监管依据，最后切换深色/浅色模式，用手机宽度检查布局。

## 结构化资料分析

上传资料完成本机脱敏后，系统会按文件扩展名解析 CSV、JSON 和 Markdown 表格。它会保存字段名、字段类型、非空数量、记录数，并按字段词识别客服工单、客流量、订单与履约、库存与补货、销售商机与报价、制度产品与培训等方向。

数值指标只从完整的数字单元格、带单位的数字或价格/周期范围中提取。编号、日期、门店、区域、状态、版本、负责人和描述性文本不会作为指标。报告会列出文件、字段、记录数、平均值、最小值、最大值，并在引用中明确文件名、字段名和记录号。上传数据识别出的方向会参与首个试点排序，若和问答选择不一致，报告会说明调整原因。

Markdown 报告中的「数据分析与引用」章节和网页中的同名区域都会展示字段清单、识别方向、指标和记录引用。引用用于定位样本，仍需业务负责人核对，不能从样本直接推断因果或承诺收益。

仓库内的 `samples/企业AI诊断-脱敏样例资料` 包含四家虚构企业的脱敏演示资料。克隆仓库后可直接用这些资料验证上传、字段识别和报告建议。它们不对应任何真实企业或真实经营记录。

## 模型来源、引用与链接

本仓库当前使用本地规则诊断引擎，不调用 OpenAI、DeepSeek 或其他外部大模型 API，不需要 API Key。诊断逻辑、字段识别、评分、建议模板和报告生成均在 `server.py` 中完成，数据库使用 Python 标准库 `sqlite3`。因此项目可以离线启动，报告结果可由代码和上传资料复核。

知识库共有 21 条公开来源，页面的「专业知识库」和报告的「参考资料」会显示对应链接。经营价值与企业转型依据包括：

- [McKinsey · The economic potential of generative AI](https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-economic-potential-of-generative-ai-the-next-productivity-frontier)
- [McKinsey · The State of AI](https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-state-of-ai)
- [Stanford HAI · AI Index Report 2025](https://hai.stanford.edu/ai-index/2025-ai-index-report)
- [Deloitte · State of Generative AI in the Enterprise 2024](https://www2.deloitte.com/us/en/insights/focus/cognitive-technologies/state-of-generative-ai-in-the-enterprise.html)
- [IBM · Global AI Adoption Index 2023](https://www.ibm.com/thought-leadership/institute-business-value/en-us/report/global-ai-adoption-index)
- [Accenture · A New Era of Generative AI for Everyone](https://www.accenture.com/us-en/insights/technology/generative-ai)
- [WEF · Future of Jobs Report 2025](https://www.weforum.org/publications/the-future-of-jobs-report-2025/)
- [PwC · AI Jobs Barometer 2024](https://www.pwc.com/gx/en/issues/artificial-intelligence/ai-jobs-barometer.html)
- [Microsoft · Work Trend Index 2024](https://www.microsoft.com/en-us/worklab/work-trend-index/2024)

治理、数据和中国监管依据包括：

- [NIST · AI Risk Management Framework 1.0](https://www.nist.gov/itl/ai-risk-management-framework)
- [NIST · Generative AI Profile](https://www.nist.gov/itl/ai-risk-management-framework/ai-rmf-generative-ai-profile)
- [ISO/IEC 42001:2023](https://www.iso.org/standard/81230.html)
- [ISO/IEC 23894:2023](https://www.iso.org/standard/77304.html)
- [ISO/IEC 27001:2022](https://www.iso.org/standard/27001.html)
- [中华人民共和国个人信息保护法](https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm)
- [生成式人工智能服务管理暂行办法](https://www.gov.cn/zhengce/2023-07/13/content_6891752.htm)
- [中华人民共和国数据安全法](https://www.gov.cn/xinwen/2021-06/11/content_5616912.htm)
- [中华人民共和国网络安全法](https://www.gov.cn/xinwen/2016-11/07/content_5129723.htm)
- [国务院《新一代人工智能发展规划》](https://www.gov.cn/zhengce/content/2017-07/20/content_5211996.htm)
- [OECD AI Principles](https://oecd.ai/en/ai-principles)
- [UNESCO Recommendation on the Ethics of Artificial Intelligence](https://unesdoc.unesco.org/ark:/48223/pf0000381137)

知识库的标题、发布机构、年份、用途、诊断核对项和证据清单还保存在 `知识库说明.md` 与 SQLite 的 `knowledge_sources` 表中。公开研究只用于建立诊断框架，企业最终建议仍需以企业上传资料、真实样本和人工核对为准。

## 验收对照

| 要求 | 实现与验证 |
| --- | --- |
| 不能只提交单个 HTML 预览文件 | `server.py` 提供后端 API，`static/` 提供前端，`data/diagnosis.db` 由启动流程创建，仓库还包含样例资料和截图。 |
| 真实数据库与数据持久化 | SQLite 建立 `sessions`、`messages`、`answers`、`reports`、`materials`、`knowledge_sources` 六类业务表。诊断会话重启服务后仍可读回。 |
| 手机端适配 | `static/index.html` 设置 viewport，`static/app.css` 在 1180px、840px、500px 断点调整布局。窄屏实测无横向溢出，聊天区和报告区改为单列。 |
| 明暗主题切换 | `#themeToggle` 调用 `setTheme`，主题写入 `localStorage`，`body[data-theme="dark"]` 提供深色变量和组件样式。浏览器实测两种主题均可切换。 |
| 交付完整项目 | README、启动脚本、后端、前端、数据库初始化、API、样例资料、知识库说明和五张演示截图均已提交。克隆后运行 `python server.py` 即可启动。 |
| README 写清模型来源、引用和链接 | README 已说明本地规则引擎不调用外部模型 API，并列出 21 条公开来源链接。页面和报告也会显示来源链接。 |

## 数据和边界

- 报告中的企业、业务和样例数据均为虚构演示数据。
- 价格是按试点工作量估算的成本区间，依据包含场景数量、知识源、审核角色、流程配置和培训，不承诺收益数字。
- 报告给出的是价值假设和验证指标，不能替代企业经营决策，也不能保证收入增长。
- 当前版本是本地规则诊断智能体，适合售前筛选和现场共创。正式交付前仍需接入企业内部资料、真实样本、行业监管和权限系统。
- 涉及客户、医疗、财务等敏感信息时，先完成脱敏、权限分级和人工审核设计。
- 对外发送、写回系统和高风险判断保留人工确认。
- 上传资料的脱敏规则覆盖手机号、邮箱、账号、证件号、姓名/联系人/负责人字段和地址字段。规则不是法律合规保证，报告会提醒人工下载并核对脱敏副本。
- 当前上传解析只面向可编辑文本资料，不做 PDF 图片 OCR。正式部署前应补充企业自己的字段级脱敏规则、权限、保留期限和删除策略。

## 接口

- `GET /api/health`
- `GET /api/questions`
- `GET /api/knowledge`
- `GET /api/samples`
- `POST /api/sessions`
- `POST /api/sessions/{session_id}/answer`
- `GET /api/sessions/{session_id}`
- `GET /api/sessions/{session_id}/materials`
- `POST /api/sessions/{session_id}/materials`（multipart 字段名为 `files`）
- `GET /api/sessions/{session_id}/materials/{material_id}`（下载脱敏副本）
- `GET /api/reports/{report_id}`
- `GET /api/reports/{report_id}?download=1`
