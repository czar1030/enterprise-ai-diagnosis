from __future__ import annotations

import html
import csv
import io
import json
import re
import sqlite3
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "diagnosis.db"
STATIC_DIR = ROOT / "static"

QUESTIONS = [
    {"id": "company_name", "label": "企业怎么称呼？", "hint": "填写企业名称或内部简称", "type": "text", "placeholder": "例如：拾光家居"},
    {"id": "industry", "label": "主营行业与核心业务是什么？", "hint": "说清主要客户、产品或服务，不用讲行业黑话", "type": "text", "placeholder": "例如：定制家居，服务连锁门店"},
    {"id": "team", "label": "这项业务由多大的团队负责？", "hint": "选择最接近的情况，用来判断推广和培训成本", "type": "choice", "options": ["1–20 人，老板/业务兼任", "21–80 人，有职能负责人", "81–300 人，部门分工清晰", "300 人以上，有数字化团队"]},
    {"id": "bottleneck", "label": "哪一类经营工作最值得先改善？", "hint": "优先选择与收入、成本或交付直接相关的高频环节", "type": "choice", "options": ["销售跟进与报价", "客服答疑与工单", "客流、订单与履约运营", "内部知识查找与培训", "内容生产与营销运营"]},
    {"id": "process_volume", "label": "这类工作大约多频繁？", "hint": "按大概选择，用来判断是否值得先做试点", "type": "choice", "options": ["每天 10 次以内", "每天 10–50 次", "每天 50 次以上", "每周或每月集中处理"]},
    {"id": "data", "label": "你目前有这个项目的数据吗？（可上传已脱敏资料）", "hint": "先确认这次项目对应的数据类型，再决定是否上传。系统只保留本地脱敏副本，不保存原文件。", "type": "choice_upload", "options": ["有成套项目数据，可以上传", "有项目数据，但还分散在系统、表格或群聊", "只有零散资料或聊天记录", "目前没有这类数据"]},
    {"id": "tools", "label": "现有系统的数据能不能拿出来用？", "hint": "不用懂 API，按能否导出或接入选择", "type": "choice", "options": ["还没有系统，主要靠群聊和文件", "有系统，但只能人工导出表格", "可以按固定格式导出，已有负责人", "有接口/API或数据团队可对接"]},
    {"id": "risk", "label": "这个流程会碰到哪些敏感信息？", "hint": "这一步决定权限、脱敏和人工复核要求", "type": "choice", "options": ["不涉及个人或敏感信息", "涉及客户联系方式、订单或服务记录", "涉及合同、财务、医疗等敏感资料", "目前不清楚，需要先排查"]},
    {"id": "owner", "label": "谁能牵头试点？每周能投入多久？", "hint": "没有明确负责人时，建议先做小范围共创", "type": "choice", "options": ["老板亲自牵头，每周 2 小时以内", "业务负责人牵头，每周 2–4 小时", "专人牵头，每周 4 小时以上", "暂时没有明确负责人"]},
    {"id": "adoption", "label": "团队目前怎么使用 AI？", "hint": "区分零散试用和可复制的工作流，帮助判断先培训、先试点还是直接做原型", "type": "choice", "options": ["还没有正式使用", "个别人偶尔使用通用工具", "已有 1–2 个流程在使用，但没有统一规范", "已有企业内部 AI 工具或数据团队"]},
]

DATA_TOPIC_BY_BOTTLENECK = {
    "销售跟进与报价": "销售商机、报价或跟进数据",
    "客服答疑与工单": "客服工单、FAQ或服务记录",
    "客流、订单与履约运营": "客流量、订单或履约数据",
    "内部知识查找与培训": "制度、产品手册或培训资料",
    "内容生产与营销运营": "内容选题、发布或营销数据",
}

DATA_TYPE_LABELS = {
    "customer_service": "客服工单与服务",
    "footfall": "客流量",
    "orders": "订单与履约",
    "inventory": "库存与补货",
    "quotes": "销售商机与报价",
    "knowledge": "制度、产品与培训",
    "marketing": "内容与营销",
}

DATA_TYPE_TO_PRIORITY = {
    "customer_service": "客服与工单",
    "footfall": "客流与订单",
    "orders": "客流与订单",
    "inventory": "客流与订单",
    "quotes": "销售与报价",
    "knowledge": "企业知识助手",
    "marketing": "内容与运营",
}

FIELD_ALIASES = {
    "customer_service": ("工单", "客服", "投诉", "响应", "服务", "问题类型", "升级", "咨询", "售后", "交付内容", "交付记录"),
    "footfall": ("客流", "进店", "访客", "到店", "访问量"),
    "orders": ("订单", "下单", "销量", "履约", "退款", "配送"),
    "inventory": ("库存", "缺货", "补货", "商品数", "库存量"),
    "quotes": ("报价", "商机", "预算", "成交", "跟进", "价格区间", "金额"),
    "knowledge": ("制度", "手册", "培训", "产品资料", "FAQ", "资料版本", "方案版本", "文档"),
    "marketing": ("选题", "发布", "营销", "渠道", "投放", "转化"),
}

SENSITIVE_FIELD_TERMS = ("手机", "电话", "邮箱", "身份证", "证件", "账号", "银行卡", "地址", "姓名", "联系人")
NON_METRIC_FIELD_TERMS = SENSITIVE_FIELD_TERMS + ("编号", "id", "日期", "时间", "区域", "门店", "项目", "班组", "阶段", "状态", "类型", "版本", "摘要", "问题", "主题", "备注", "描述", "内容", "动作", "负责人", "类别", "行业")


def parse_delimited_records(text: str) -> list[dict]:
    sample = text[:10000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        return []
    return [{str(key or "").strip(): str(value or "").strip() for key, value in row.items() if key is not None} for row in reader]


def parse_markdown_records(text: str) -> list[dict]:
    def cells(line: str) -> list[str]:
        return [cell.strip() for cell in line.strip().strip("|").split("|")]

    def is_separator(row: list[str]) -> bool:
        return bool(row) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in row)

    records = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if not lines[index].strip().startswith("|") or not lines[index].strip().endswith("|"):
            index += 1
            continue
        table_lines = []
        while index < len(lines):
            stripped = lines[index].strip()
            if not stripped.startswith("|") or not stripped.endswith("|"):
                break
            table_lines.append(stripped)
            index += 1
        if len(table_lines) < 2:
            continue
        header = cells(table_lines[0])
        start = 2 if len(table_lines) > 1 and is_separator(cells(table_lines[1])) else 1
        for line in table_lines[start:]:
            values = cells(line)
            if len(values) != len(header) or is_separator(values):
                continue
            records.append({name: value for name, value in zip(header, values) if name})
    return records


def parse_structured_records(filename: str, text: str) -> list[dict]:
    extension = Path(filename).suffix.lower()
    if extension == ".csv":
        return parse_delimited_records(text)
    if extension == ".json":
        payload = json.loads(text)
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for value in payload.values():
                if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                    return value
            return [payload]
        return []
    if extension == ".md":
        return parse_markdown_records(text)
    return []


def numeric_value(value: str) -> float | None:
    """Parse a scalar or range only when the whole cell is numeric-like.

    Free text often contains identifiers such as ``业务员-01`` or phrases such
    as ``第二天``.  Requiring the complete cell to match prevents those values
    from becoming fake business metrics while still accepting currency, units,
    percentages and simple ranges such as ``¥8万–12万``.
    """
    cleaned = str(value or "").strip().replace(",", "")
    if not cleaned or re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", cleaned):
        return None
    number = r"[+-]?\d+(?:\.\d+)?"
    unit = r"(?:万|千|百|元|万元|个|件|单|人|次|天|小时|周|月|%){0,1}"
    scalar = rf"[¥￥$€£]?\s*{number}\s*{unit}"
    pattern = re.compile(rf"^\s*{scalar}(?:\s*[-~至到–—]\s*{scalar})?\s*$")
    if not pattern.fullmatch(cleaned):
        return None
    numbers = [float(item) for item in re.findall(number, cleaned)]
    if not numbers:
        return None
    multiplier = 10000 if "万" in cleaned else 1000 if "千" in cleaned else 100 if "百" in cleaned else 1
    numbers = [item * multiplier for item in numbers]
    return round(sum(numbers) / len(numbers), 4)


def analyze_material(filename: str, text: str) -> dict:
    extension = Path(filename).suffix.lower()
    try:
        records = parse_structured_records(filename, text)
    except (csv.Error, json.JSONDecodeError, UnicodeError):
        records = []
    if not records:
        return {"format": extension.lstrip("."), "record_count": 0, "fields": [], "detected_types": [], "metrics": [], "citations": []}
    field_names = list(dict.fromkeys(field for record in records for field in record.keys() if field))
    fields = []
    detected_types = []
    for field in field_names:
        values = [str(record.get(field, "")) for record in records if str(record.get(field, "")).strip()]
        safe_numeric = not any(term.lower() in field.lower() for term in NON_METRIC_FIELD_TERMS)
        numbers = [numeric_value(value) for value in values] if safe_numeric else []
        numbers = [number for number in numbers if number is not None]
        fields.append({"name": field, "kind": "number" if numbers and len(numbers) >= max(2, len(values) // 2) else "text", "non_empty": len(values)})
    for data_type, aliases in FIELD_ALIASES.items():
        matched = [field for field in field_names if any(alias.lower() in field.lower() for alias in aliases)]
        if not matched:
            continue
        confidence = min(0.98, 0.55 + 0.1 * min(len(matched), 4))
        detected_types.append({"type": data_type, "label": DATA_TYPE_LABELS[data_type], "confidence": round(confidence, 2), "fields": matched[:8]})
    detected_types.sort(key=lambda item: (item["confidence"], len(item["fields"])), reverse=True)
    metrics = []
    citations = []
    for field in field_names:
        if any(term.lower() in field.lower() for term in NON_METRIC_FIELD_TERMS):
            continue
        values = [numeric_value(record.get(field, "")) for record in records]
        numbers = [value for value in values if value is not None]
        if len(numbers) < 2:
            continue
        metrics.append({"field": field, "count": len(numbers), "sum": round(sum(numbers), 2), "average": round(sum(numbers) / len(numbers), 2), "min": min(numbers), "max": max(numbers)})
        for row_number, value in [(index, value) for index, value in enumerate(values, 1) if value is not None][:3]:
            citations.append({"record_number": row_number, "field": field, "value": value})
    for detected in detected_types[:4]:
        for field in detected["fields"][:3]:
            for row_number in [index for index, record in enumerate(records, 1) if str(record.get(field, "")).strip()][:3]:
                citations.append({"record_number": row_number, "field": field, "value": "已脱敏字段"})
    unique_citations = []
    seen = set()
    for citation in citations:
        key = (citation["record_number"], citation["field"])
        if key not in seen:
            seen.add(key)
            unique_citations.append(citation)
    return {"format": extension.lstrip("."), "record_count": len(records), "fields": fields, "detected_types": detected_types, "metrics": metrics[:20], "citations": unique_citations[:30]}


def aggregate_material_analysis(material_context: list[dict]) -> dict:
    type_rollup = {}
    field_rollup = {}
    metrics = []
    citations = []
    record_count = 0
    for material in material_context:
        analysis = material.get("analysis") or {}
        record_count += int(analysis.get("record_count", 0) or 0)
        for field in analysis.get("fields", []):
            name = field.get("name", "")
            if not name:
                continue
            bucket = field_rollup.setdefault(name, {"name": name, "kind": field.get("kind", "text"), "non_empty": 0, "files": []})
            bucket["non_empty"] += int(field.get("non_empty", 0) or 0)
            if material["filename"] not in bucket["files"]:
                bucket["files"].append(material["filename"])
        for detected in analysis.get("detected_types", []):
            bucket = type_rollup.setdefault(detected["type"], {"type": detected["type"], "label": detected["label"], "confidence": 0, "fields": [], "files": []})
            bucket["confidence"] = max(bucket["confidence"], detected.get("confidence", 0))
            bucket["fields"] = list(dict.fromkeys(bucket["fields"] + detected.get("fields", [])))[:10]
            if material["filename"] not in bucket["files"]:
                bucket["files"].append(material["filename"])
        for metric in analysis.get("metrics", []):
            metrics.append({**metric, "file": material["filename"]})
        for citation in analysis.get("citations", []):
            citations.append({**citation, "file": material["filename"]})
    detected_types = sorted(type_rollup.values(), key=lambda item: item["confidence"], reverse=True)
    return {"files_analyzed": len(material_context), "record_count": record_count, "field_inventory": list(field_rollup.values())[:80], "detected_types": detected_types, "metrics": metrics[:30], "citations": citations[:40]}


def question_for(index: int, answers: dict | None = None) -> dict:
    """Return a question whose data prompt follows the selected business focus."""
    question = dict(QUESTIONS[index])
    if question["id"] != "data":
        return question
    answers = answers or {}
    bottleneck = answers.get("bottleneck", "")
    topic = DATA_TOPIC_BY_BOTTLENECK.get(bottleneck, "客服、客流量、订单、销售或内部资料")
    question["label"] = f"你目前有这个项目的{topic}吗？（可上传已脱敏资料）"
    question["hint"] = f"这次只收集与“{bottleneck or '当前业务焦点'}”有关的数据。可以上传 TXT、Markdown、CSV、JSON 或 DOCX，系统会先在本机脱敏，再用脱敏副本辅助分析。"
    question["data_topic"] = topic
    question["options"] = [
        f"有成套的{topic}，可以上传",
        f"有{topic}，但还分散在系统、表格或群聊",
        "只有零散资料或聊天记录",
        "目前没有这类数据",
    ]
    return question

KNOWLEDGE_SOURCES = [
    {"id": "nist-ai-rmf-1", "title": "AI Risk Management Framework 1.0", "issuer": "美国国家标准与技术研究院 NIST", "year": "2023", "scope": "把 AI 风险拆成 Govern、Map、Measure、Manage 四个动作，适合做企业 AI 试点的风险清单和验收框架。", "url": "https://www.nist.gov/itl/ai-risk-management-framework", "tags": ["风险", "治理", "验收"]},
    {"id": "iso-42001-2023", "title": "ISO/IEC 42001:2023 AI 管理体系", "issuer": "国际标准化组织 ISO/IEC", "year": "2023", "scope": "覆盖 AI 管理体系、责任分工、持续改进和记录留痕，适合判断是否需要建立 AI 治理机制。", "url": "https://www.iso.org/standard/81230.html", "tags": ["治理", "组织", "体系"]},
    {"id": "iso-23894-2023", "title": "ISO/IEC 23894:2023 AI 风险管理指南", "issuer": "国际标准化组织 ISO/IEC", "year": "2023", "scope": "将 AI 风险管理嵌入组织和项目流程，适合判断高风险场景的人工复核、监测和退出条件。", "url": "https://www.iso.org/standard/77304.html", "tags": ["风险", "监测", "人工复核"]},
    {"id": "iso-27001-2022", "title": "ISO/IEC 27001:2022 信息安全管理体系", "issuer": "国际标准化组织 ISO/IEC", "year": "2022", "scope": "关注访问控制、资产管理、供应商和事件响应，适合判断知识库、模型服务和系统对接的安全边界。", "url": "https://www.iso.org/standard/27001.html", "tags": ["安全", "权限", "系统"]},
    {"id": "pipl-2021", "title": "中华人民共和国个人信息保护法", "issuer": "全国人民代表大会常务委员会", "year": "2021", "scope": "涉及客户、员工和用户信息时，需要核对处理目的、最小必要、告知同意、委托处理和跨境边界。", "url": "https://www.gov.cn/xinwen/2021-08/20/content_5632486.htm", "tags": ["个人信息", "合规", "数据"]},
    {"id": "gen-ai-interim-2023", "title": "生成式人工智能服务管理暂行办法", "issuer": "国家互联网信息办公室等七部门", "year": "2023", "scope": "适合检查生成式 AI 服务的内容安全、训练数据、投诉反馈和服务提供者责任边界。", "url": "https://www.gov.cn/zhengce/2023-07/13/content_6891752.htm", "tags": ["生成式 AI", "内容安全", "责任"]},
    {"id": "data-security-law-2021", "title": "中华人民共和国数据安全法", "issuer": "全国人民代表大会常务委员会", "year": "2021", "scope": "用于判断数据分类分级、风险监测、应急处置和重要数据保护要求。", "url": "https://www.gov.cn/xinwen/2021-06/11/content_5616912.htm", "tags": ["数据安全", "分类分级", "应急"]},
    {"id": "nist-genai-profile-2024", "title": "Artificial Intelligence Risk Management Framework: Generative AI Profile", "issuer": "美国国家标准与技术研究院 NIST", "year": "2024", "scope": "针对生成式 AI 的虚构内容、数据泄露、提示注入、版权和人工监督风险给出具体控制方向。", "url": "https://www.nist.gov/itl/ai-risk-management-framework/ai-rmf-generative-ai-profile", "tags": ["生成式 AI", "提示注入", "评测"]},
    {"id": "oecd-ai-principles-2024", "title": "OECD AI Principles", "issuer": "经济合作与发展组织 OECD", "year": "2024", "scope": "强调包容增长、以人为本、透明可解释、稳健安全和问责，适合做企业 AI 使用原则和供应商评估。", "url": "https://oecd.ai/en/ai-principles", "tags": ["伦理", "透明", "问责"]},
    {"id": "unesco-ai-ethics-2021", "title": "Recommendation on the Ethics of Artificial Intelligence", "issuer": "联合国教科文组织 UNESCO", "year": "2021", "scope": "覆盖人权、比例原则、环境、性别、公平、透明和人类监督，适合补充企业 AI 的伦理与员工影响评估。", "url": "https://unesdoc.unesco.org/ark:/48223/pf0000381137", "tags": ["伦理", "人权", "人工监督"]},
    {"id": "cybersecurity-law-2016", "title": "中华人民共和国网络安全法", "issuer": "全国人民代表大会常务委员会", "year": "2016", "scope": "用于判断网络运营、网络产品和服务、等级保护、事件处置与关键信息基础设施相关边界。", "url": "https://www.gov.cn/xinwen/2016-11/07/content_5129723.htm", "tags": ["网络安全", "等级保护", "事件"]},
    {"id": "mckinsey-genai-economic-2023", "title": "The economic potential of generative AI: The next productivity frontier", "issuer": "McKinsey Global Institute", "year": "2023", "scope": "把生成式 AI 的价值机会拆到客户运营、营销销售、软件工程和研发等业务职能，用来寻找可验证的经营切口。", "url": "https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-economic-potential-of-generative-ai-the-next-productivity-frontier", "tags": ["经营价值", "价值池", "生产率"]},
    {"id": "mckinsey-state-ai-2025", "title": "The State of AI", "issuer": "McKinsey QuantumBlack", "year": "2025", "scope": "关注企业如何从单点试用走向规模化，强调工作流重构、负责人、数据、人才和持续评测。", "url": "https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-state-of-ai", "tags": ["规模化", "工作流", "组织"]},
    {"id": "wef-future-jobs-2025", "title": "The Future of Jobs Report 2025", "issuer": "世界经济论坛 WEF", "year": "2025", "scope": "关注 AI 对岗位、技能和组织能力的影响，用来设计岗位协作、培训和人机分工，而不是只采购工具。", "url": "https://www.weforum.org/publications/the-future-of-jobs-report-2025/", "tags": ["岗位", "技能", "人机协作"]},
    {"id": "stanford-ai-index-2025", "title": "AI Index Report 2025", "issuer": "斯坦福大学以人为本人工智能研究院 Stanford HAI", "year": "2025", "scope": "汇总模型能力、推理成本、企业采用、投资与劳动力等数据，用来判断哪些 AI 能力已经适合进入业务试点，并避免用概念替代业务验证。", "url": "https://hai.stanford.edu/ai-index/2025-ai-index-report", "tags": ["趋势数据", "模型成本", "采用率"]},
    {"id": "pwc-ai-jobs-barometer-2024", "title": "AI Jobs Barometer 2024", "issuer": "普华永道 PwC", "year": "2024", "scope": "基于岗位、技能和行业数据分析 AI 暴露与生产率变化，适合拆解哪些任务适合增强，哪些岗位需要培训和重设计。", "url": "https://www.pwc.com/gx/en/issues/artificial-intelligence/ai-jobs-barometer.html", "tags": ["岗位任务", "技能", "生产率"]},
    {"id": "microsoft-work-trend-index-2024", "title": "Work Trend Index 2024", "issuer": "微软 Microsoft", "year": "2024", "scope": "基于全球知识工作者和管理者调研，分析员工实际使用 AI 的方式与组织采用障碍，适合设计角色化入口、培训和采用计划。", "url": "https://www.microsoft.com/en-us/worklab/work-trend-index/2024", "tags": ["员工采用", "工作方式", "培训"]},
    {"id": "deloitte-genai-enterprise-2024", "title": "State of Generative AI in the Enterprise 2024", "issuer": "德勤 Deloitte", "year": "2024", "scope": "研究企业从实验走向规模化时，价值预期、流程重构、人才和数据基础的共同影响，适合做分阶段路线图和试点闸门。", "url": "https://www2.deloitte.com/us/en/insights/focus/cognitive-technologies/state-of-generative-ai-in-the-enterprise.html", "tags": ["规模化", "路线图", "试点"]},
    {"id": "ibm-ai-adoption-2023", "title": "Global AI Adoption Index 2023", "issuer": "IBM Institute for Business Value", "year": "2023", "scope": "基于企业采用调查，总结采用者在技能、数据、基础设施和业务场景方面的共同条件，适合评估企业的转型准备度。", "url": "https://www.ibm.com/thought-leadership/institute-business-value/en-us/report/global-ai-adoption-index", "tags": ["准备度", "数据基础", "技能"]},
    {"id": "accenture-genai-2023", "title": "A New Era of Generative AI for Everyone", "issuer": "埃森哲 Accenture", "year": "2023", "scope": "把生成式 AI 的影响拆到工作任务与行业流程，帮助企业从岗位任务、客户旅程和运营链路寻找增收、降本和提效切口。", "url": "https://www.accenture.com/us-en/insights/technology/generative-ai", "tags": ["任务重构", "客户旅程", "运营"]},
    {"id": "state-council-ai-plan-2017", "title": "新一代人工智能发展规划", "issuer": "中华人民共和国国务院", "year": "2017", "scope": "中国国家层面的人工智能发展规划，明确人工智能与实体经济融合、行业应用、人才和基础设施方向，可作为企业制定转型路线的政策背景。", "url": "https://www.gov.cn/zhengce/content/2017-07/20/content_5211996.htm", "tags": ["中国政策", "产业应用", "战略"]},
]

SOURCE_CATEGORIES = {
    "mckinsey-genai-economic-2023": "经营价值与转型",
    "mckinsey-state-ai-2025": "规模化与组织",
    "wef-future-jobs-2025": "规模化与组织",
    "stanford-ai-index-2025": "经营价值与转型",
    "pwc-ai-jobs-barometer-2024": "规模化与组织",
    "microsoft-work-trend-index-2024": "规模化与组织",
    "deloitte-genai-enterprise-2024": "经营价值与转型",
    "ibm-ai-adoption-2023": "经营价值与转型",
    "accenture-genai-2023": "经营价值与转型",
    "state-council-ai-plan-2017": "战略与政策",
}

SOURCE_DETAILS = {
    "nist-ai-rmf-1": {"authority": "国际风险治理框架", "key_points": ["把风险治理拆成 Govern、Map、Measure、Manage 四个循环动作。", "要求明确角色、风险容忍度、评测指标和持续监测责任。", "强调可追溯、透明、有效性和安全性。"], "diagnostic_checks": ["谁对模型输出负责，出现错误时谁能停用？", "是否有真实样本、拒答样本和异常样本用于评测？", "是否记录版本、提示词、来源和人工修改？"], "evidence": ["AI 使用原则或风险登记表", "试点验收样本与人工复核记录"]},
    "iso-42001-2023": {"authority": "国际管理体系标准", "key_points": ["建立 AI 管理体系，明确领导责任、目标、资源和持续改进。", "要求管理 AI 生命周期中的影响、风险、供应商和记录。", "适合判断企业是否需要统一的 AI 使用政策和审批流程。"], "diagnostic_checks": ["是否有 AI 应用清单和负责人？", "是否有上线前评审、上线后监测和退出机制？", "外部模型供应商的责任和数据边界是否写进合同？"], "evidence": ["AI 应用清单和责任矩阵", "供应商评估、审批和复盘记录"]},
    "iso-23894-2023": {"authority": "国际 AI 风险管理指南", "key_points": ["将风险识别嵌入需求、开发、部署、运行和退出各阶段。", "关注性能漂移、偏差、可解释性、鲁棒性和人为依赖。", "鼓励设置监测指标、人工升级和停止条件。"], "diagnostic_checks": ["哪些输入会让系统给出不可靠答案？", "什么情况必须转人工，什么情况必须拒答？", "上线后谁看错误率、投诉和异常升级？"], "evidence": ["风险场景清单和处置流程", "监测指标、抽检结果和停用条件"]},
    "iso-27001-2022": {"authority": "国际信息安全管理体系", "key_points": ["覆盖访问控制、资产管理、供应商、事件响应和业务连续性。", "要求按业务需要分配最小权限，保留访问和变更记录。", "适合判断知识库、模型接口和写回系统的安全边界。"], "diagnostic_checks": ["谁可以上传、修改、导出和删除知识资料？", "外部模型是否会保留输入数据，是否支持关闭训练？", "密钥、日志和备份由谁维护？"], "evidence": ["权限矩阵和数据流图", "供应商安全说明、日志和备份策略"]},
    "pipl-2021": {"authority": "中国个人信息法律", "key_points": ["处理个人信息应有明确目的、最小必要和适当告知。", "委托处理、共享、跨境和敏感个人信息需要单独核对边界。", "个人信息处理者需要采取安全措施并响应个人权利请求。"], "diagnostic_checks": ["输入给模型的字段是否真的必要？", "客户和员工是否被告知 AI 如何使用信息？", "委托模型服务商时，处理目的、保存期限和删除机制是否明确？"], "evidence": ["字段级数据清单和脱敏规则", "隐私告知、委托处理条款和删除流程"]},
    "gen-ai-interim-2023": {"authority": "中国生成式 AI 监管规则", "key_points": ["关注生成内容的真实性、准确性、合法性和有害内容治理。", "服务提供者应处理投诉、纠错、标识和安全评估相关责任。", "适合对外客服、内容生成和公开发布场景的上线前检查。"], "diagnostic_checks": ["对外内容是否由人工审核，事实来源能否回溯？", "用户投诉、纠错和违规内容如何处理？", "是否明确 AI 生成内容的使用范围和标识要求？"], "evidence": ["内容审核规则和人工复核记录", "来源引用、投诉处理和纠错记录"]},
    "data-security-law-2021": {"authority": "中国数据安全法律", "key_points": ["建立数据分类分级保护、风险监测和应急处置机制。", "重要数据和核心数据需要更严格的保护和管理责任。", "数据处理活动应关注全生命周期安全与业务连续性。"], "diagnostic_checks": ["企业是否知道哪些数据属于重要、敏感或核心？", "数据从采集到模型调用经过哪些系统和供应商？", "泄露、误用和服务中断时谁负责处置？"], "evidence": ["数据分类分级表和数据流向图", "应急预案、演练记录和供应商清单"]},
    "nist-genai-profile-2024": {"authority": "生成式 AI 专项风险框架", "key_points": ["专门讨论幻觉、数据隐私、网络攻击、提示注入和第三方组件风险。", "要求用红队测试、来源核验、输入输出过滤和人工监督降低风险。", "适合把通用 AI 风险翻译成生成式 AI 的验收用例。"], "diagnostic_checks": ["是否测试过提示注入、越权检索和敏感信息泄露？", "回答中的事实是否要求引用原文或明确不确定？", "模型、插件和知识库升级后是否重新评测？"], "evidence": ["红队测试记录和安全评测用例", "幻觉、拒答、泄露和越权测试结果"]},
    "oecd-ai-principles-2024": {"authority": "国际 AI 政策原则", "key_points": ["强调包容增长、可持续发展、人类福祉和法治。", "要求透明、可解释、稳健、安全和可追责。", "适合做企业 AI 使用原则、供应商问卷和对外承诺的上位依据。"], "diagnostic_checks": ["受影响的人能否知道 AI 在参与判断？", "业务人员能否理解并质疑模型建议？", "是否明确最终决策人和申诉入口？"], "evidence": ["AI 使用原则和员工培训材料", "对外告知、申诉和人工复核记录"]},
    "unesco-ai-ethics-2021": {"authority": "联合国 AI 伦理建议", "key_points": ["把人权、公平、比例原则、环境和人类监督放在 AI 治理核心。", "关注性别、弱势群体、劳动影响和教育影响。", "适合高影响岗位、招聘、服务分层和公共服务场景的前置评估。"], "diagnostic_checks": ["AI 是否会对某类人群造成不公平影响？", "是否保留人工解释、申诉和纠正机会？", "岗位变化、员工培训和心理负担是否被评估？"], "evidence": ["影响评估和公平性检查表", "员工沟通、培训和申诉处理记录"]},
    "cybersecurity-law-2016": {"authority": "中国网络安全法律", "key_points": ["关注网络运行安全、网络产品和服务安全以及事件处置。", "涉及关键信息基础设施时，需要进一步核对保护和供应链要求。", "适合判断企业是否需要安全评估、日志留存和应急响应。"], "diagnostic_checks": ["AI 服务部署在哪些网络和系统边界内？", "是否有漏洞、事件和异常访问的响应流程？", "关键系统和供应商变更是否经过安全评审？"], "evidence": ["网络拓扑、资产清单和安全评估", "事件响应、日志留存和供应商安全材料"]},
    "mckinsey-genai-economic-2023": {"authority": "企业 AI 价值研究", "key_points": ["优先从客户运营、营销销售、软件工程、研发和知识工作中寻找可量化流程。", "价值不只来自模型能力，还来自流程重构、数据质量和岗位协作。", "适合形成‘价值假设—试点—验收—扩展’的业务路径。"], "diagnostic_checks": ["这个场景对应增收、降本、提速还是控风险？", "价值发生在哪个业务环节，谁能确认结果？", "试点前能否取得基线，例如响应时长、人工工时或一次通过率？"], "evidence": ["流程基线和成本口径", "试点前后对照样本与业务负责人签字"]},
    "mckinsey-state-ai-2025": {"authority": "企业 AI 规模化研究", "key_points": ["从个人试用走向规模化需要重构端到端工作流，而不是只增加一个聊天入口。", "高成熟度企业会设置业务负责人、数据负责人和持续评测机制。", "规模化前应先证明单一场景的使用频率、质量和业务接受度。"], "diagnostic_checks": ["谁拥有这条工作流，谁有权改规则和验收？", "试点成功后，哪些岗位和流程会发生变化？", "是否有复制到第二个场景的条件，而不是只靠一个能人？"], "evidence": ["流程责任矩阵和推广计划", "试点复盘、使用记录和第二场景候选清单"]},
    "wef-future-jobs-2025": {"authority": "企业岗位与技能研究", "key_points": ["AI 转型会同时改变任务、岗位技能和组织协作方式。", "培训、岗位设计和人机协作是价值兑现的重要条件。", "适合评估员工是否能理解、使用、复核和改进 AI。"], "diagnostic_checks": ["哪些任务交给 AI，哪些判断必须由人完成？", "一线员工是否有时间和能力学习新流程？", "岗位职责、培训和绩效评价是否需要同步调整？"], "evidence": ["岗位任务拆解和培训计划", "员工反馈、采用率和人工接管记录"]},
    "stanford-ai-index-2025": {"authority": "学术与产业趋势报告", "key_points": ["持续跟踪模型能力、推理成本、企业采用和劳动力变化，适合判断技术是否达到试点条件。", "模型能力提升并不等于业务价值自动兑现，真实任务质量、时效和人工接管仍需单独验证。", "原型阶段应记录模型版本、调用量、延迟、成本和人工修改，便于比较方案。"], "diagnostic_checks": ["目标任务是否有真实样本和人工基线？", "是否记录模型版本、调用量、延迟、成本与人工修改？", "成功标准是否同时包含质量、时效和员工采用，而不是只看演示效果？"], "evidence": ["试点前后的任务基线和评测表", "模型版本、调用成本、调用量和人工修改记录"]},
    "pwc-ai-jobs-barometer-2024": {"authority": "岗位与生产率研究", "key_points": ["AI 价值通常通过任务级增强、岗位技能变化和工作流程重设计来兑现。", "应把工作内容和技能变化作为转型对象，而不是只讨论替代多少岗位。", "培训、采用率和人工接管是判断价值能否持续的重要证据。"], "diagnostic_checks": ["一条流程由哪些任务组成，哪些任务适合增强？", "哪些岗位需要补充数据、提示词、复核或流程技能？", "是否同时记录员工采用率、培训完成和人工接管原因？"], "evidence": ["岗位任务矩阵和技能差距清单", "培训计划、员工反馈和采用率记录"]},
    "microsoft-work-trend-index-2024": {"authority": "企业工作方式调研", "key_points": ["员工往往会先在日常工作中自行寻找 AI 用法，组织需要把零散试用转成可复用的业务流程。", "采用计划应围绕具体角色、任务和工作入口设计，而不是只采购一个通用工具。", "管理者需要同时解决培训、模板、权限和成果复盘，才能形成稳定使用习惯。"], "diagnostic_checks": ["员工目前已经在哪些任务中使用 AI，哪些做法值得沉淀？", "不同角色是否有清晰的入口、模板和人工复核责任？", "谁负责收集问题、更新提示与知识，并复盘使用结果？"], "evidence": ["员工使用调研和角色旅程", "角色化模板、培训记录和问题复盘台账"]},
    "deloitte-genai-enterprise-2024": {"authority": "企业生成式 AI 规模化研究", "key_points": ["用价值、可行性和组织准备度组合筛选场景，优先选择能在短周期验证的工作流。", "从实验走向规模化需要流程重构、数据基础、业务负责人和阶段性评审。", "试点应设置明确的进入、扩展和停止条件，避免把一次演示误判为可复制能力。"], "diagnostic_checks": ["场景是否同时满足价值清晰、数据可得和负责人明确？", "试点是否有阶段闸门、验收样本和扩展条件？", "成功后要复制到哪些岗位、渠道或第二个场景？"], "evidence": ["用例组合表和优先级评分", "阶段评审记录、试点复盘和扩展清单"]},
    "ibm-ai-adoption-2023": {"authority": "企业 AI 采用调查", "key_points": ["企业采用 AI 的共同条件包括清晰业务场景、可用数据、基础设施和具备相关技能的团队。", "准备度评估应连接到具体工作流和负责人，不能只用工具数量代表成熟度。", "从一个高频场景开始积累样本、模板和复盘记录，有利于后续复制。"], "diagnostic_checks": ["是否有一个明确的高频场景和业务负责人？", "数据、权限、系统出口和基础设施是否满足小范围试点？", "团队是否有配置、使用、复核和改进所需的技能？"], "evidence": ["AI 场景清单、负责人和准备度评分", "数据清单、系统接入说明和技能培训记录"]},
    "accenture-genai-2023": {"authority": "行业与工作任务研究", "key_points": ["把生成式 AI 影响拆到客户旅程、运营链路和岗位任务，能更准确地寻找增收、降本和提效切口。", "收益兑现依赖人机协作、流程重构和组织采用，不宜只比较模型回答好不好。", "业务设计应同时保留客户体验、员工判断和持续改进的责任人。"], "diagnostic_checks": ["客户旅程或运营链路中，哪一步最适合先做增强？", "AI 输出如何进入现有流程，谁复核并承担结果责任？", "试点是否记录客户体验、员工时间和流程周转变化？"], "evidence": ["客户旅程或流程地图", "人机分工说明、验收样本和复盘指标"]},
    "state-council-ai-plan-2017": {"authority": "中国人工智能产业政策", "key_points": ["强调人工智能与实体经济、制造业和服务业融合，推动行业应用落地。", "把技术、应用、人才和基础设施作为协同建设的长期条件。", "企业可将政策方向转译为行业场景清单、能力路线和人才计划。"], "diagnostic_checks": ["企业的 AI 场景是否与主营业务和行业数字化方向一致？", "是否把数据、系统、人才和流程改造纳入同一张路线图？", "试点是否有从单点应用走向业务能力建设的下一步？"], "evidence": ["企业 AI 转型路线图和场景清单", "数据、系统、人才与预算的协同计划"]},
}


def hydrate_source(source: dict) -> dict:
    return {**source, "category": SOURCE_CATEGORIES.get(source["id"], "治理与风险底座"), **SOURCE_DETAILS.get(source["id"], {})}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


MAX_UPLOAD_BYTES = 20_000_000
MAX_MATERIAL_BYTES = 5_000_000
ALLOWED_MATERIAL_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".docx"}


def extract_material_text(filename: str, raw: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension == ".docx":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            xml = archive.read("word/document.xml")
        root = ET.fromstring(xml)
        return "\n".join(text for text in (node.text or "" for node in root.iter()) if text.strip())
    if extension == ".json":
        return json.dumps(json.loads(raw.decode("utf-8-sig")), ensure_ascii=False, indent=2)
    return raw.decode("utf-8-sig", errors="replace")


def deidentify_material(text: str) -> tuple[str, int]:
    patterns = [
        (r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已脱敏]"),
        (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[邮箱已脱敏]"),
        (r"(?<!\d)\d{16,19}(?!\d)", "[账号已脱敏]"),
        (r"(?<!\d)[1-9]\d{5}(18|19|20)\d{2}(0[1-9]|1[0-2])([0-2]\d|3[0-1])\d{3}[0-9Xx](?!\d)", "[证件号已脱敏]"),
        (r"(?im)(姓名|联系人|负责人)\s*[:：]\s*[\u4e00-\u9fa5]{2,4}", r"\1：[姓名已脱敏]"),
        (r"(?im)(地址|住址)\s*[:：].*", r"\1：[地址已脱敏]"),
    ]
    redacted = text
    count = 0
    for pattern, replacement in patterns:
        redacted, replaced = re.subn(pattern, replacement, redacted)
        count += replaced
    return redacted[:1_000_000], count


def material_public_view(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "filename": row["filename"], "mime_type": row["mime_type"], "size": row["size"], "redaction_count": row["redaction_count"], "created_at": row["created_at"], "analysis": json.loads(row["analysis_json"] or "{}")}


def material_analysis_view(row: sqlite3.Row) -> dict:
    """Expose redacted text only to the local rule-based report builder."""
    material = material_public_view(row)
    material["text"] = row["redacted_text"]
    return material


def session_materials(conn: sqlite3.Connection, session_id: str) -> tuple[list[dict], list[dict]]:
    rows = conn.execute("SELECT * FROM materials WHERE session_id = ? ORDER BY created_at", (session_id,)).fetchall()
    return ([material_public_view(row) for row in rows], [material_analysis_view(row) for row in rows])


def parse_multipart_files(content_type: str, body: bytes) -> list[dict]:
    envelope = (
        f"Content-Type: {content_type}\r\n"
        "MIME-Version: 1.0\r\n\r\n"
    ).encode("latin-1", errors="replace") + body
    message = BytesParser(policy=email_policy).parsebytes(envelope)
    if not message.is_multipart():
        return []
    files = []
    for part in message.iter_parts():
        disposition = part.get_content_disposition()
        if disposition != "form-data" or part.get_param("name", header="content-disposition") != "files":
            continue
        filename = part.get_filename() or ""
        files.append({"filename": filename, "content_type": part.get_content_type(), "raw": part.get_payload(decode=True) or b""})
    return files


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, company_name TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
          role TEXT NOT NULL, content TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
          FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS answers (
          session_id TEXT NOT NULL, question_id TEXT NOT NULL, answer TEXT NOT NULL,
          PRIMARY KEY(session_id, question_id), FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS reports (
          id TEXT PRIMARY KEY, session_id TEXT NOT NULL, company_name TEXT NOT NULL, industry TEXT NOT NULL,
          created_at TEXT NOT NULL, score INTEGER NOT NULL, readiness TEXT NOT NULL, summary TEXT NOT NULL,
          current_state TEXT NOT NULL, diagnosis_basis TEXT NOT NULL DEFAULT '[]', improvement_areas TEXT NOT NULL DEFAULT '[]', recommendations TEXT NOT NULL, timeline TEXT NOT NULL,
          pricing TEXT NOT NULL, guardrails TEXT NOT NULL, decision TEXT NOT NULL DEFAULT '', confidence TEXT NOT NULL DEFAULT '', value_case TEXT NOT NULL DEFAULT '{}',
          seven_day_plan TEXT NOT NULL DEFAULT '[]', evidence_to_collect TEXT NOT NULL DEFAULT '[]', pricing_logic TEXT NOT NULL DEFAULT '[]', uploaded_materials TEXT NOT NULL DEFAULT '[]', data_analysis TEXT NOT NULL DEFAULT '{}', is_sample INTEGER NOT NULL DEFAULT 0,
          FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS knowledge_sources (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, issuer TEXT NOT NULL, year TEXT NOT NULL,
          scope TEXT NOT NULL, url TEXT NOT NULL, tags TEXT NOT NULL,
          category TEXT NOT NULL DEFAULT '治理与风险底座',
          authority TEXT NOT NULL DEFAULT '', key_points TEXT NOT NULL DEFAULT '[]',
          diagnostic_checks TEXT NOT NULL DEFAULT '[]', evidence TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS materials (
          id TEXT PRIMARY KEY, session_id TEXT NOT NULL, filename TEXT NOT NULL, mime_type TEXT NOT NULL,
          size INTEGER NOT NULL, redacted_text TEXT NOT NULL, redaction_count INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL, analysis_json TEXT NOT NULL DEFAULT '{}', FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute("PRAGMA foreign_keys = ON")
    report_columns = {row["name"] for row in conn.execute("PRAGMA table_info(reports)")}
    for column, definition in (("diagnosis_basis", "TEXT NOT NULL DEFAULT '[]'"), ("improvement_areas", "TEXT NOT NULL DEFAULT '[]'"), ("sources", "TEXT NOT NULL DEFAULT '[]'"), ("decision", "TEXT NOT NULL DEFAULT ''"), ("confidence", "TEXT NOT NULL DEFAULT ''"), ("value_case", "TEXT NOT NULL DEFAULT '{}'"), ("seven_day_plan", "TEXT NOT NULL DEFAULT '[]'"), ("evidence_to_collect", "TEXT NOT NULL DEFAULT '[]'"), ("pricing_logic", "TEXT NOT NULL DEFAULT '[]'"), ("uploaded_materials", "TEXT NOT NULL DEFAULT '[]'"), ("data_analysis", "TEXT NOT NULL DEFAULT '{}'")):
        if column not in report_columns:
            conn.execute(f"ALTER TABLE reports ADD COLUMN {column} {definition}")
    source_columns = {row["name"] for row in conn.execute("PRAGMA table_info(knowledge_sources)")}
    for column, definition in (("category", "TEXT NOT NULL DEFAULT '治理与风险底座'"), ("authority", "TEXT NOT NULL DEFAULT ''"), ("key_points", "TEXT NOT NULL DEFAULT '[]'"), ("diagnostic_checks", "TEXT NOT NULL DEFAULT '[]'"), ("evidence", "TEXT NOT NULL DEFAULT '[]'")):
        if column not in source_columns:
            conn.execute(f"ALTER TABLE knowledge_sources ADD COLUMN {column} {definition}")
    material_columns = {row["name"] for row in conn.execute("PRAGMA table_info(materials)")}
    if "analysis_json" not in material_columns:
        conn.execute("ALTER TABLE materials ADD COLUMN analysis_json TEXT NOT NULL DEFAULT '{}'")
    seed_knowledge_sources(conn)
    # Keep the three built-in cases aligned with the current report templates.
    conn.execute("DELETE FROM reports WHERE is_sample = 1")
    seed_samples(conn)
    conn.commit()
    conn.close()


def seed_knowledge_sources(conn: sqlite3.Connection) -> None:
    for source in KNOWLEDGE_SOURCES:
        source = hydrate_source(source)
        conn.execute(
            """INSERT OR REPLACE INTO knowledge_sources(id, title, issuer, year, scope, url, tags, category, authority, key_points, diagnostic_checks, evidence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (source["id"], source["title"], source["issuer"], source["year"], source["scope"], source["url"], json.dumps(source["tags"], ensure_ascii=False), source.get("category", "治理与风险底座"), source.get("authority", ""), json.dumps(source.get("key_points", []), ensure_ascii=False), json.dumps(source.get("diagnostic_checks", []), ensure_ascii=False), json.dumps(source.get("evidence", []), ensure_ascii=False)),
        )


def sample_payloads() -> list[dict]:
    return [
        {
            "company_name": "拾光家居",
            "industry": "定制家居，为连锁门店提供空间设计与报价",
            "team": "21–80 人，有职能负责人",
            "bottleneck": "销售跟进与报价",
            "process_volume": "每天 10–50 次",
            "data": "有共享文件夹，但格式不统一",
            "tools": "有系统，但只能人工导出表格",
            "risk": "涉及客户联系方式、订单或服务记录",
            "owner": "业务负责人牵头，每周 2–4 小时",
            "adoption": "个别人偶尔使用通用工具",
        },
        {
            "company_name": "岸线冷链",
            "industry": "生鲜冷链运输，为餐饮连锁提供仓配服务",
            "team": "81–300 人，部门分工清晰",
            "bottleneck": "客服答疑与工单",
            "process_volume": "每天 50 次以上",
            "data": "有业务系统，能导出结构化数据",
            "tools": "有接口/API或数据团队可对接",
            "risk": "涉及客户联系方式、订单或服务记录",
            "owner": "专人牵头，每周 4 小时以上",
            "adoption": "已有 1–2 个流程在使用，但没有统一规范",
        },
        {
            "company_name": "青禾医疗",
            "industry": "医疗器械经销，为区域医院提供设备与培训",
            "team": "1–20 人，老板/业务兼任",
            "bottleneck": "内部知识查找与培训",
            "process_volume": "每周或每月集中处理",
            "data": "资料分散在个人电脑和群聊",
            "tools": "还没有系统，主要靠群聊和文件",
            "risk": "涉及合同、财务、医疗等敏感资料",
            "owner": "老板亲自牵头，每周 2 小时以内",
            "adoption": "还没有正式使用",
        },
    ]


def generate_report(a: dict, report_id: str | None = None) -> dict:
    name = a.get("company_name", "待命名企业") or "待命名企业"
    industry = a.get("industry", "综合服务") or "综合服务"
    bottleneck = a.get("bottleneck", "内部知识查找与培训")
    data_state = a.get("data", "资料分散在个人电脑和群聊")
    process_volume = a.get("process_volume", "每天 10 次以内")
    owner = a.get("owner", "暂时没有明确负责人")
    risk = a.get("risk", "目前不清楚，需要先排查")
    adoption = a.get("adoption", "还没有正式使用")
    uploaded_materials = a.get("_materials", [])
    material_context = a.get("_material_context", [])
    material_findings = []
    material_signal_map = (
        (("报价", "报价规则"), ("订单", "订单记录"), ("客户", "客户服务记录"), ("工单", "工单记录"),
         ("faq", "FAQ"), ("常见问题", "常见问题"), ("合同", "合同"), ("培训", "培训资料"),
         ("产品", "产品资料"), ("采购", "采购资料"), ("库存", "库存资料"), ("营销", "营销资料")),
    )
    for material in material_context:
        text = str(material.get("text", "")).lower()
        signals = [label for keyword, label in material_signal_map[0] if keyword.lower() in text]
        if signals:
            unique_signals = list(dict.fromkeys(signals))[:4]
            material_findings.append(f"{material['filename']}：脱敏文本出现" + "、".join(unique_signals) + "线索，需由业务负责人核对对应字段和版本。")
    data_analysis = aggregate_material_analysis(material_context)
    integration = a.get("tools", "还没有系统，主要靠群聊和文件")
    integration_advice = {
        "还没有系统，主要靠群聊和文件": "先整理字段和导出模板，再讨论系统接入。",
        "有系统，但只能人工导出表格": "先用人工导出的表格跑通试点，避免一开始改造全链路。",
        "可以按固定格式导出，已有负责人": "适合先做固定格式导出，再评估轻量自动同步。",
        "有接口/API或数据团队可对接": "可以评估 API 或数据团队对接，但仍需保留权限和人工审核。",
    }.get(integration, "先确认字段、权限和导出方式，再讨论系统接入。")
    legacy_data_levels = {"资料分散在个人电脑和群聊": 1, "有共享文件夹，但格式不统一": 2, "有业务系统，能导出结构化数据": 3, "已有知识库或数据团队": 4}
    if data_state in legacy_data_levels:
        data_level = legacy_data_levels[data_state]
    elif "目前没有" in data_state:
        data_level = 1
    elif "零散" in data_state or "分散" in data_state:
        data_level = 2
    elif "成套" in data_state:
        data_level = 3
    else:
        data_level = 2
    owner_level = {"老板亲自牵头，每周 2 小时以内": 2, "业务负责人牵头，每周 2–4 小时": 3, "专人牵头，每周 4 小时以上": 4, "暂时没有明确负责人": 1}.get(owner, 1)
    frequency_level = {"每天 10 次以内": 1, "每天 10–50 次": 2, "每天 50 次以上": 3, "每周或每月集中处理": 1}.get(process_volume, 1)
    adoption_level = {"还没有正式使用": 1, "个别人偶尔使用通用工具": 2, "已有 1–2 个流程在使用，但没有统一规范": 3, "已有企业内部 AI 工具或数据团队": 4}.get(adoption, 1)
    risk_penalty = 6 if risk in {"涉及合同、财务、医疗等敏感资料", "目前不清楚，需要先排查"} else 0
    score = min(92, max(30, 30 + data_level * 6 + owner_level * 5 + frequency_level * 4 + adoption_level * 3 - risk_penalty))
    if risk == "目前不清楚，需要先排查":
        readiness = "先做数据与权限排查，再启动小范围试点"
    else:
        readiness = "可在 2–4 周内启动小范围试点" if score >= 65 else "建议先完成资料整理，再启动小范围试点"
    bottleneck_map = {
        "销售跟进与报价": ("销售资料、报价规则和客户跟进依赖个人经验，响应口径难以保持一致。", ["报价与方案助手", "销售跟进提醒助手", "案例检索助手"]),
        "客服答疑与工单": ("客服重复回答占用一线时间，问题分流与升级规则主要靠人工判断。", ["客服知识助手", "工单分流助手", "服务复盘助手"]),
        "客流、订单与履约运营": ("客流、订单、缺货和履约异常分散在不同表格或系统里，经营人员需要手工汇总后才能判断下一步。", ["经营日报助手", "补货提醒助手", "异常订单助手"]),
        "内部知识查找与培训": ("资料分散且新员工缺少统一入口，关键知识很难被及时复用。", ["企业知识助手", "新人培训教练", "制度问答助手"]),
        "内容生产与营销运营": ("选题、素材和审核流程分散在多人手中，内容交付节奏受人工排期影响。", ["内容选题助手", "品牌文案助手", "发布审核助手"]),
    }
    lead_issue, titles = bottleneck_map.get(bottleneck, bottleneck_map["内部知识查找与培训"])
    rec_templates = {
        "销售与报价": [
            ("报价与方案助手", "把产品参数、报价规则、历史方案放进受控知识库，销售输入客户需求后生成可审核的方案初稿。", "资料检索 → 参数校验 → 生成方案 → 人工确认", "业务负责人", "2–3 周", "¥2.5万–4.5万"),
            ("销售跟进提醒助手", "从 CRM 或表格读取商机状态，按规则生成下一步跟进清单与客户沟通草稿。", "读取商机 → 判断阶段 → 生成任务 → 写回待办", "销售主管", "2–4 周", "¥2万–4万"),
            ("案例检索助手", "按行业、客群和预算检索已交付案例，回答依据带出处，避免销售凭记忆承诺。", "提问 → 过滤标签 → 返回案例 → 标记引用", "市场/销售", "1–2 周", "¥1.5万–3万"),
        ],
        "客服与工单": [
            ("客服知识助手", "连接产品手册、服务条款和历史 FAQ，先给客服建议，再由人工发送。", "识别问题 → 检索依据 → 生成草稿 → 人工发送", "客服主管", "2–3 周", "¥2.5万–4.5万"),
            ("工单分流助手", "根据问题类型、紧急程度和区域自动打标签，给出负责组和升级建议。", "解析工单 → 打标 → 分派 → 记录理由", "运营负责人", "2–4 周", "¥2万–4万"),
            ("服务复盘助手", "每周汇总工单主题、未解决问题和知识缺口，形成可审阅的复盘页。", "汇总记录 → 聚类 → 标记缺口 → 输出周报", "客服/运营", "1–2 周", "¥1.5万–3万"),
        ],
        "客流与订单": [
            ("经营日报助手", "汇总客流量、订单、缺货、退款和履约数据，生成带异常标记的经营日报，供负责人复核。", "读取日报 → 对比趋势 → 标记异常 → 输出复盘", "运营负责人", "2–3 周", "¥2.5万–4.5万"),
            ("补货提醒助手", "根据销量、缺货记录和补货规则生成补货清单，不直接修改库存或下采购单。", "读取库存 → 匹配规则 → 生成清单 → 人工确认", "供应链/门店负责人", "2–4 周", "¥2万–4万"),
            ("异常订单助手", "对延误、退款、缺货和配送异常进行分类，给出客服、门店或配送组的升级建议。", "解析订单 → 分类异常 → 推荐责任组 → 留痕复盘", "客服/运营", "1–2 周", "¥1.5万–3万"),
        ],
        "企业知识助手": [
            ("企业知识助手", "将制度、产品资料和项目文档整理为有来源的问答入口，回答不确定时明确提示。", "上传资料 → 切分与标注 → 检索 → 返回出处", "知识管理员", "2–4 周", "¥2.5万–5万"),
            ("新人培训教练", "按岗位拆解学习路径，基于资料出题并记录错题，培训负责人可查看进度。", "选择岗位 → 学习问答 → 生成练习 → 人工复核", "HR/部门负责人", "3–5 周", "¥3万–6万"),
            ("制度问答助手", "围绕报销、请假和合规流程提供有版本号的回答，遇到敏感事项转人工。", "识别制度 → 匹配版本 → 给出步骤 → 引导审批", "行政/HR", "1–2 周", "¥1.5万–3万"),
        ],
        "内容与运营助手": [
            ("内容选题助手", "基于品牌主题、客户问答和历史数据形成一周选题池，保留人工选题权。", "输入主题 → 聚合素材 → 生成选题 → 排期", "市场负责人", "1–2 周", "¥1.5万–3万"),
            ("品牌文案助手", "按品牌语气生成多版本初稿，并引用产品事实，发布前由编辑审核。", "选择渠道 → 读取事实 → 生成初稿 → 审核", "内容编辑", "2–3 周", "¥2万–4万"),
            ("发布审核助手", "检查敏感词、事实来源和必填信息，给出修改清单，不自动发布。", "提交文案 → 规则检查 → 标记问题 → 人工确认", "运营/法务", "1–2 周", "¥1.5万–3万"),
        ],
    }
    selected_priority_key = {"销售跟进与报价": "销售与报价", "客服答疑与工单": "客服与工单", "客流、订单与履约运营": "客流与订单", "内部知识查找与培训": "企业知识助手", "内容生产与营销运营": "内容与运营"}.get(bottleneck, "企业知识助手")
    best_data_type = next((item for item in data_analysis.get("detected_types", []) if item.get("confidence", 0) >= 0.65), None)
    data_priority_key = DATA_TYPE_TO_PRIORITY.get(best_data_type["type"]) if best_data_type else None
    priority_key = data_priority_key or selected_priority_key
    priority_to_bottleneck = {"销售与报价": "销售跟进与报价", "客服与工单": "客服答疑与工单", "客流与订单": "客流、订单与履约运营", "企业知识助手": "内部知识查找与培训", "内容与运营": "内容生产与营销运营"}
    effective_bottleneck = priority_to_bottleneck.get(priority_key, bottleneck)
    if data_priority_key and data_priority_key != selected_priority_key:
        data_adjustment = f"上传资料识别为“{best_data_type['label']}”，与问答选择的“{bottleneck}”不完全一致，建议首个试点优先验证“{effective_bottleneck}”，原选择保留为备选。"
    elif data_priority_key:
        data_adjustment = f"上传资料识别为“{best_data_type['label']}”，与问答选择的“{bottleneck}”一致，建议优先用上传数据做首轮验证。"
    else:
        data_adjustment = "当前上传资料没有形成可确认的结构化数据类型，建议先补充字段和真实样本，再调整首个试点。"
    lead_issue, titles = bottleneck_map.get(effective_bottleneck, bottleneck_map["内部知识查找与培训"])
    value_plan = {
        "销售与报价": {"path": "增收 · 提速", "hypothesis": "让销售更快拿到可信的方案和下一步动作，把更多时间留给客户沟通。", "measures": ["报价响应时长", "方案人工修改次数", "跟进任务完成情况"]},
        "客服与工单": {"path": "降本 · 提升服务", "hypothesis": "减少重复检索和错误分流，让客服把时间放到复杂问题和客户关系上。", "measures": ["首次响应时长", "重复问题处理工时", "升级与转人工记录"]},
        "客流与订单": {"path": "增收 · 降损 · 提速", "hypothesis": "让运营更快看到客流、订单和履约异常，把人工汇总时间留给补货、服务和经营决策。", "measures": ["日报整理耗时", "异常发现到处理的时长", "缺货、退款和延误复盘完成情况"]},
        "企业知识助手": {"path": "提速 · 降低新人上手成本", "hypothesis": "让员工更快找到有出处的答案，把经验沉淀为可复用的工作资产。", "measures": ["知识检索耗时", "回答引用完整度", "新人独立处理任务时间"]},
        "内容与运营": {"path": "提速 · 扩大触达", "hypothesis": "缩短选题、起草和审核的周转时间，把人工精力留给策略和创意判断。", "measures": ["单条内容制作周期", "人工审核轮次", "按期发布完成情况"]},
    }[priority_key]
    recs = []
    for index, (title, scenario, flow, owner_name, duration, price) in enumerate(rec_templates.get(priority_key, rec_templates["企业知识助手"])):
        fit_score = min(95, max(45, score + (10 if index == 0 else 4) - (2 if risk_penalty else 0)))
        fit_reason = "与上传资料识别出的数据方向直接对应，适合先做第一条验证路径。" if index == 0 and data_priority_key else "与本次选定的业务焦点直接对应，适合先做第一条验证路径。" if index == 0 else "作为相邻路径保留，用于比较不同流程的投入与可复制性。"
        data_basis = ""
        if data_analysis.get("detected_types"):
            top_type = data_analysis["detected_types"][0]
            matching_fields = "、".join(top_type.get("fields", [])[:4])
            data_basis = f"数据依据：{top_type['label']}，文件 {', '.join(top_type.get('files', [])[:2])}，字段 {matching_fields}。"
        recs.append({"title": title, "scenario": scenario, "flow": flow, "owner": owner_name, "duration": duration, "price": price, "fit_score": fit_score, "fit_reason": fit_reason, "data_basis": data_basis, "value_path": value_plan["path"], "value_hypothesis": value_plan["hypothesis"], "measures": value_plan["measures"], "next": "先选 20–30 条真实样本做验收，再决定是否接入更多系统。"})
    state = [
        f"业务焦点：{lead_issue}",
        f"问答选择：{bottleneck}；资料分析后的建议焦点：{effective_bottleneck}。{data_adjustment}",
        f"流程频次：{process_volume}，适合先用真实样本验证问题分类、人工复核和异常退出条件。",
        f"资料基础：{data_state}，当前更适合先做小范围受控知识库。",
        f"组织条件：{a.get('team', '团队规模待补充')}，由“{owner}”牵头时更容易保持验收节奏。",
        f"数据接入：{integration}。{integration_advice}",
        f"风险边界：{risk}，建议在试点前确定资料权限、脱敏规则和人工确认节点。",
        f"AI 采用现状：{adoption}，决定试点需要先补培训、规范还是直接进入原型。",
        f"上传资料：已收到 {len(uploaded_materials)} 份本地脱敏副本，原文件不留存。" if uploaded_materials else "上传资料：本轮尚未上传企业资料，建议补充一份脱敏 SOP、报价、FAQ 或工单样本。",
    ]
    if material_findings:
        state.append("资料线索（待人工核对）：" + "；".join(material_findings))
    diagnosis_basis = [
        f"经营价值依据：本次把“{effective_bottleneck}”映射为“{value_plan['path']}”，结合问答焦点和上传资料识别结果确定首个验证方向，先用真实任务验证价值假设，不把行业研究当成收益承诺。",
        f"落地可行性依据：结合“{process_volume}”的频次、“{data_state}”的资料条件和“{integration}”的数据出口，判断当前适合先做受控试点，再决定是否深度接入系统。",
        f"规模化依据：团队为“{a.get('team', '团队规模待补充')}”，由“{owner}”牵头，当前 AI 采用为“{adoption}”，后续要用真实样本、人工修改记录和培训反馈确认能否复制到第二个场景。",
        f"边界依据：当前回答为“{risk}”，因此先落实资料权限、脱敏、人工确认和异常退出条件，再扩大模型可调用的数据与系统范围。",
        f"企业事实依据：本轮上传了 {len(uploaded_materials)} 份资料，后续以脱敏副本和人工核对结果作为知识整理与验收输入。" if uploaded_materials else "企业事实依据：当前主要依赖访谈回答，正式试点前仍需用企业资料和真实样本校验判断。",
    ]
    if material_findings:
        diagnosis_basis.append("资料参与方式：系统仅基于本地脱敏文本提取主题线索，不把未核对的资料内容当作事实；正式试点前需由业务负责人逐条确认。")
    if data_analysis.get("record_count"):
        diagnosis_basis.append(f"结构化数据依据：已分析 {data_analysis['files_analyzed']} 份资料、{data_analysis['record_count']} 条记录，报告中的字段和记录引用仅用于定位样本，不代表收益承诺。")
    improvement_areas = []
    if data_level <= 2:
        improvement_areas.append("资料与知识基础：统一产品、制度、报价或服务资料，补充版本号、负责人和 20–30 条脱敏验收样本。")
    if integration not in {"可以按固定格式导出，已有负责人", "有接口/API或数据团队可对接"}:
        improvement_areas.append("数据接入条件：先确认字段、导出模板和权限负责人，第一阶段使用人工导出或轻量接口跑通闭环。")
    if owner_level <= 2:
        improvement_areas.append("组织投入条件：指定业务负责人和验收人，每周固定投入，避免试点只停留在老板或个人演示。")
    if adoption_level <= 2:
        improvement_areas.append("AI 采用基础：先统一允许使用的工具、提示模板和人工复核规则，再让试点团队形成稳定使用习惯。")
    if risk in {"涉及合同、财务、医疗等敏感资料", "目前不清楚，需要先排查"}:
        improvement_areas.append("边界与审核条件：完成敏感字段清单、脱敏规则、最小权限、人工接管和异常退出条件。")
    if frequency_level <= 1:
        improvement_areas.append("场景频次与价值验证：先确认真实使用频次和人工基线，避免把低频工作做成过重的平台项目。")
    if not improvement_areas:
        improvement_areas.append("持续评测与复制条件：保留试点样本、使用记录和复盘指标，再选择第二个相邻场景扩展。")
    decision = "先做数据与权限排查" if risk == "目前不清楚，需要先排查" else "建议启动小范围试点" if score >= 65 else "建议先补基础再试点"
    confidence = "中高" if score >= 70 and risk not in {"目前不清楚，需要先排查", "涉及合同、财务、医疗等敏感资料"} else "中" if score >= 55 else "中低"
    evidence_to_collect = [
        "20–30 条脱敏真实任务样本，以及人工处理结果作为基线",
        f"{value_plan['measures'][0]}、{value_plan['measures'][1]}和{value_plan['measures'][2]}的试点前记录",
        "资料版本、字段清单、权限负责人和人工接管记录",
    ]
    if uploaded_materials:
        evidence_to_collect.insert(0, "人工核对已生成的脱敏副本，确认没有遗漏姓名、手机号、邮箱、证件号和账号信息")
    seven_day_plan = [
        {"day": "第 1 天", "title": "确认一条业务链", "detail": f"由业务负责人确认“{bottleneck}”的输入、输出和不允许自动执行的环节。"},
        {"day": "第 2–3 天", "title": "准备真实样本", "detail": "整理 20–30 条脱敏样本，记录人工基线、常见例外和需要引用的资料版本。"},
        {"day": "第 4–5 天", "title": "跑通人工复核原型", "detail": "用现有导出文件或受控知识库跑一轮，记录引用完整度、人工修改和转人工原因。"},
        {"day": "第 6–7 天", "title": "做扩展决策", "detail": "业务负责人根据样本结果决定继续试点、先补基础，或停止该场景并换下一条业务链。"},
    ]
    pricing_logic = [
        f"本次估算以 1 个试点场景为基准，资料条件为“{data_state}”，系统条件为“{integration}”。",
        f"工作量主要由资料整理、流程配置、{owner}的审核投入和“{risk}”带来的权限与脱敏要求决定。",
        "价格区间是实施成本估算，接入 CRM/ERP、私有化部署和持续运营需要重新拆分报价。",
    ]
    pricing_basis = ["按 1 个试点场景、1 个知识源、1 个审核角色估算", "包含需求梳理、提示词与流程配置、基础页面、验收样例和 1 次培训", "接入 CRM/ERP、权限体系、私有化部署和持续运营需单独报价", "敏感数据场景会增加脱敏、权限、审计和合规评审工作量"]
    timeline = [{"phase": "第 1 周", "title": "定范围", "detail": "确认 1 个高频场景，收集 20–30 条真实样本，标出敏感字段和人工接管条件。"}, {"phase": "第 2 周", "title": "做原型", "detail": "整理有版本号的知识源，配置对话流程，跑通引用、人工审核和异常转人工。"}, {"phase": "第 3–4 周", "title": "试点复盘", "detail": "邀请 3–8 位业务同事试用，记录错误类型、拒答和升级情况，再决定是否扩展接入。"}]
    summary = f"{name} 的当前建议是“{decision}”。结合问答和上传资料，优先从“{effective_bottleneck}”切入，把重复判断变成一条可审核的流程，先验证“{value_plan['path']}”这条价值假设，再逐步接入系统。"
    source_ids = ["mckinsey-genai-economic-2023", "mckinsey-state-ai-2025", "stanford-ai-index-2025", "deloitte-genai-enterprise-2024", "wef-future-jobs-2025", "nist-ai-rmf-1", "iso-42001-2023", "iso-23894-2023", "iso-27001-2022", "gen-ai-interim-2023", "nist-genai-profile-2024", "oecd-ai-principles-2024"]
    if risk in {"涉及客户联系方式、订单或服务记录", "涉及合同、财务、医疗等敏感资料", "目前不清楚，需要先排查"}:
        source_ids += ["pipl-2021", "data-security-law-2021"]
    sources = sorted(
        [hydrate_source(source) for source in KNOWLEDGE_SOURCES if source["id"] in source_ids],
        key=lambda source: (0 if source.get("category") in {"经营价值与转型", "规模化与组织", "战略与政策"} else 1, -int(source["year"]), source["id"]),
    )
    return {"id": report_id or f"rpt_{uuid.uuid4().hex[:10]}", "company_name": name, "industry": industry, "created_at": now(), "score": score, "readiness": readiness, "summary": summary, "decision": decision, "confidence": confidence, "value_case": {"path": value_plan["path"], "hypothesis": value_plan["hypothesis"], "measures": value_plan["measures"]}, "uploaded_materials": uploaded_materials, "data_analysis": data_analysis, "current_state": state, "diagnosis_basis": diagnosis_basis, "improvement_areas": improvement_areas, "recommendations": recs, "timeline": timeline, "seven_day_plan": seven_day_plan, "evidence_to_collect": evidence_to_collect, "pricing": pricing_basis, "pricing_logic": pricing_logic, "guardrails": ["本报告只做工作量与实施成本估算，不承诺收益数字。", "涉及客户、医疗、财务等敏感信息时，先做脱敏与权限分级。", "所有对外发送、写回系统和高风险决策保留人工确认。"], "sources": sources}


def store_report(conn: sqlite3.Connection, report: dict, session_id: str, is_sample: int = 0) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO reports
        (id, session_id, company_name, industry, created_at, score, readiness, summary, current_state, diagnosis_basis, improvement_areas, recommendations, timeline, pricing, guardrails, decision, confidence, value_case, seven_day_plan, evidence_to_collect, pricing_logic, uploaded_materials, data_analysis, sources, is_sample)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (report["id"], session_id, report["company_name"], report["industry"], report["created_at"], report["score"], report["readiness"], report["summary"], json.dumps(report["current_state"], ensure_ascii=False), json.dumps(report.get("diagnosis_basis", []), ensure_ascii=False), json.dumps(report.get("improvement_areas", []), ensure_ascii=False), json.dumps(report["recommendations"], ensure_ascii=False), json.dumps(report["timeline"], ensure_ascii=False), json.dumps(report["pricing"], ensure_ascii=False), json.dumps(report["guardrails"], ensure_ascii=False), report.get("decision", ""), report.get("confidence", ""), json.dumps(report.get("value_case", {}), ensure_ascii=False), json.dumps(report.get("seven_day_plan", []), ensure_ascii=False), json.dumps(report.get("evidence_to_collect", []), ensure_ascii=False), json.dumps(report.get("pricing_logic", []), ensure_ascii=False), json.dumps(report.get("uploaded_materials", []), ensure_ascii=False), json.dumps(report.get("data_analysis", {}), ensure_ascii=False), json.dumps(report.get("sources", []), ensure_ascii=False), is_sample),
    )


def report_from_row(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "session_id": row["session_id"], "company_name": row["company_name"], "industry": row["industry"], "created_at": row["created_at"], "score": row["score"], "readiness": row["readiness"], "summary": row["summary"], "decision": row["decision"] or "建议先补基础再试点", "confidence": row["confidence"] or "中", "value_case": json.loads(row["value_case"] or "{}"), "uploaded_materials": json.loads(row["uploaded_materials"] or "[]"), "data_analysis": json.loads(row["data_analysis"] or "{}"), "current_state": json.loads(row["current_state"]), "diagnosis_basis": json.loads(row["diagnosis_basis"] or "[]"), "improvement_areas": json.loads(row["improvement_areas"] or "[]"), "recommendations": json.loads(row["recommendations"]), "timeline": json.loads(row["timeline"]), "seven_day_plan": json.loads(row["seven_day_plan"] or "[]"), "evidence_to_collect": json.loads(row["evidence_to_collect"] or "[]"), "pricing": json.loads(row["pricing"]), "pricing_logic": json.loads(row["pricing_logic"] or "[]"), "guardrails": json.loads(row["guardrails"]), "sources": json.loads(row["sources"] or "[]"), "is_sample": bool(row["is_sample"])}


def seed_samples(conn: sqlite3.Connection) -> None:
    for index, answers in enumerate(sample_payloads(), 1):
        session_id = f"sample_session_{index}"
        conn.execute("INSERT OR IGNORE INTO sessions(id, company_name, status, created_at, updated_at) VALUES (?, ?, 'complete', ?, ?)", (session_id, answers["company_name"], now(), now()))
        report = generate_report(answers, f"sample_report_{index}")
        store_report(conn, report, session_id, 1)


def markdown_report(report: dict) -> str:
    value_case = report.get("value_case", {})
    lines = [f"# {report['company_name']} · 企业 AI 转型快速诊断报告", "", f"> 生成时间：{report['created_at']}  | 诊断评分：{report['score']}/100  | {report['readiness']}", "", "## 一句话结论", report["summary"], "", "## 决策结论", f"- 建议动作：{report.get('decision', '')}", f"- 依据可信度：{report.get('confidence', '')}", f"- 价值方向：{value_case.get('path', '')}", f"- 价值假设：{value_case.get('hypothesis', '')}", "", "## 现状判断"]
    lines += [f"- {item}" for item in report["current_state"]]
    lines += ["", "## 已上传资料"]
    if report.get("uploaded_materials"):
        lines += [f"- {item['filename']} · {item['size']} bytes · 脱敏 {item['redaction_count']} 处 · 原始文件未保存" for item in report["uploaded_materials"]]
        lines.append("- 资料线索仅来自本地脱敏文本，正式使用前请人工核对脱敏副本和版本。")
    else:
        lines.append("- 本轮未上传资料，报告主要依据访谈回答和公开知识库。")
    data_analysis = report.get("data_analysis", {})
    lines += ["", "## 数据分析与引用"]
    if data_analysis.get("record_count"):
        lines.append(f"- 已分析 {data_analysis.get('files_analyzed', 0)} 份资料、{data_analysis.get('record_count', 0)} 条结构化记录。")
        lines += [f"- 字段：{item['name']} · 类型 {item.get('kind', 'text')} · 非空 {item.get('non_empty', 0)} · 文件：{'、'.join(item.get('files', []))}" for item in data_analysis.get('field_inventory', [])]
        lines += [f"- 识别方向：{item['label']} · 字段：{'、'.join(item.get('fields', []))} · 文件：{'、'.join(item.get('files', []))}" for item in data_analysis.get("detected_types", [])]
        lines += [f"- 指标：{item['file']} / {item['field']} · 记录数 {item['count']} · 平均 {item['average']} · 最小 {item['min']} · 最大 {item['max']}" for item in data_analysis.get("metrics", [])]
        lines += [f"- 引用：{item['file']} · 第 {item['record_number']} 条记录 · 字段 {item['field']} · {item['value']}" for item in data_analysis.get("citations", [])]
    else:
        lines.append("- 本轮没有可解析的结构化字段或记录，暂不做数值分析。")
    lines += ["", "## 判断依据"] + [f"- {item}" for item in report.get("diagnosis_basis", [])]
    lines += ["", "## 当前需要加强"] + [f"- {item}" for item in report.get("improvement_areas", [])]
    lines += ["", "## 3 个可落地的智能体建议"]
    for i, rec in enumerate(report["recommendations"], 1):
        lines += [f"### {i}. {rec['title']}", rec["scenario"], f"- 适配度：{rec.get('fit_score', '')}/100", f"- 适配理由：{rec.get('fit_reason', '')}", f"- 价值路径：{rec.get('value_path', '')}", f"- 价值假设：{rec.get('value_hypothesis', '')}", f"- 验收指标：{'、'.join(rec.get('measures', []))}", f"- 流程：{rec['flow']}", f"- 牵头：{rec['owner']}", f"- 工期：{rec['duration']}", f"- 价格区间：{rec['price']}", f"- 下一步：{rec['next']}", ""]
    lines += ["## 7 天验证计划"]
    for item in report.get("seven_day_plan", []):
        lines.append(f"- **{item['day']} · {item['title']}**：{item['detail']}")
    lines += ["", "## 需要准备的证据"] + [f"- {item}" for item in report.get("evidence_to_collect", [])]
    lines += ["## 工期建议"]
    for phase in report["timeline"]:
        lines.append(f"- **{phase['phase']} · {phase['title']}**：{phase['detail']}")
    lines += ["", "## 价格依据"] + [f"- {item}" for item in report["pricing"] + report.get("pricing_logic", [])]
    lines += ["", "## 边界与风险"] + [f"- {item}" for item in report["guardrails"]]
    lines += ["", "## 诊断依据"]
    for source in report.get("sources", []):
        lines += [f"### {source['title']}", f"- 来源：{source['issuer']} · {source['year']}", f"- 核心范围：{source['scope']}"]
        lines += [f"- 核心要求：{item}" for item in source.get("key_points", [])]
        lines += [f"- 诊断核对：{item}" for item in source.get("diagnostic_checks", [])]
        lines += [f"- 建议留存：{item}" for item in source.get("evidence", [])]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(min(length, 200_000)) or b"{}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            self.send_json({"ok": True, "database": "sqlite", "file": DB_PATH.name})
            return
        conn = db()
        try:
            if path == "/api/questions":
                self.send_json({"questions": [question_for(index) for index in range(len(QUESTIONS))]})
                return
            if path == "/api/knowledge":
                rows = conn.execute("SELECT * FROM knowledge_sources ORDER BY CASE category WHEN '经营价值与转型' THEN 0 WHEN '规模化与组织' THEN 1 WHEN '战略与政策' THEN 2 ELSE 3 END, year DESC, id").fetchall()
                self.send_json({"sources": [{"id": row["id"], "title": row["title"], "issuer": row["issuer"], "year": row["year"], "scope": row["scope"], "url": row["url"], "tags": json.loads(row["tags"]), "category": row["category"], "authority": row["authority"], "key_points": json.loads(row["key_points"]), "diagnostic_checks": json.loads(row["diagnostic_checks"]), "evidence": json.loads(row["evidence"])} for row in rows]})
                return
            if path == "/api/samples":
                rows = conn.execute("SELECT * FROM reports WHERE is_sample = 1 ORDER BY id").fetchall()
                self.send_json({"reports": [report_from_row(row) for row in rows]})
                return
            if path.startswith("/api/reports/"):
                report_id = path.split("/")[-1]
                row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
                if row is None:
                    self.send_json({"error": "report not found"}, 404)
                    return
                report = report_from_row(row)
                if urlparse(self.path).query and "download" in parse_qs(urlparse(self.path).query):
                    body = markdown_report(report).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{report_id}.md")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_json({"report": report})
                return
            if path.startswith("/api/sessions/") and "/materials/" in path:
                parts = path.strip("/").split("/")
                session_id, material_id = parts[2], parts[4]
                row = conn.execute("SELECT * FROM materials WHERE id = ? AND session_id = ?", (material_id, session_id)).fetchone()
                if row is None:
                    self.send_json({"error": "material not found"}, 404)
                    return
                body = row["redacted_text"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                download_name = quote(f"{Path(row['filename']).stem}-脱敏副本.txt")
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{download_name}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path.startswith("/api/sessions/") and path.endswith("/materials"):
                session_id = path.split("/")[-2]
                session = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if session is None:
                    self.send_json({"error": "session not found"}, 404)
                    return
                rows = conn.execute("SELECT * FROM materials WHERE session_id = ? ORDER BY created_at", (session_id,)).fetchall()
                self.send_json({"materials": [material_public_view(row) for row in rows]})
                return
            if path.startswith("/api/sessions/"):
                session_id = path.split("/")[-1]
                session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if session is None:
                    self.send_json({"error": "session not found"}, 404)
                    return
                messages = conn.execute("SELECT role, content, step, created_at FROM messages WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
                answers = {row["question_id"]: row["answer"] for row in conn.execute("SELECT question_id, answer FROM answers WHERE session_id = ?", (session_id,))}
                report_row = conn.execute("SELECT * FROM reports WHERE session_id = ? ORDER BY created_at DESC LIMIT 1", (session_id,)).fetchone()
                materials, _ = session_materials(conn, session_id)
                self.send_json({"session": dict(session), "messages": [dict(row) for row in messages], "answers": answers, "materials": materials, "report": report_from_row(report_row) if report_row else None})
                return
            self.serve_static(path)
        finally:
            conn.close()

    def serve_static(self, path: str):
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        candidate = (STATIC_DIR / relative).resolve()
        if STATIC_DIR not in candidate.parents and candidate != STATIC_DIR:
            self.send_error(403)
            return
        if not candidate.exists() or not candidate.is_file():
            self.send_error(404)
            return
        data = candidate.read_bytes()
        content_type = "text/html; charset=utf-8" if candidate.suffix == ".html" else "text/css; charset=utf-8" if candidate.suffix == ".css" else "application/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_material_upload(self, session_id: str) -> None:
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length <= 0 or content_length > MAX_UPLOAD_BYTES:
            self.send_json({"error": "上传总大小不能超过 20 MB"}, 413)
            return
        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("multipart/form-data"):
            self.send_json({"error": "请使用文件上传表单"}, 400)
            return
        conn = db()
        try:
            session = conn.execute("SELECT id, status FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if session is None:
                self.send_json({"error": "session not found"}, 404)
                return
            if session["status"] != "active":
                self.send_json({"error": "诊断已完成，不能继续上传"}, 409)
                return
            fields = parse_multipart_files(content_type, self.rfile.read(content_length))
            if not fields:
                self.send_json({"error": "请选择至少一个资料文件"}, 400)
                return
            saved = []
            for field in fields:
                filename = Path(field["filename"]).name
                extension = Path(filename).suffix.lower()
                if not filename or extension not in ALLOWED_MATERIAL_EXTENSIONS:
                    self.send_json({"error": f"不支持 {extension or '该'} 文件格式，请使用 TXT、Markdown、CSV、JSON 或 DOCX"}, 415)
                    return
                raw = field["raw"][:MAX_MATERIAL_BYTES + 1]
                if len(raw) > MAX_MATERIAL_BYTES:
                    self.send_json({"error": f"文件 {filename} 超过 5 MB"}, 413)
                    return
                try:
                    extracted = extract_material_text(filename, raw)
                except (UnicodeDecodeError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError):
                    self.send_json({"error": f"文件 {filename} 无法读取，请先转成可编辑文本"}, 422)
                    return
                redacted, redaction_count = deidentify_material(extracted)
                analysis = analyze_material(filename, redacted)
                material_id = f"mat_{uuid.uuid4().hex[:12]}"
                created = now()
                conn.execute("INSERT INTO materials(id, session_id, filename, mime_type, size, redacted_text, redaction_count, created_at, analysis_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (material_id, session_id, filename, field["content_type"] or "application/octet-stream", len(raw), redacted, redaction_count, created, json.dumps(analysis, ensure_ascii=False)))
                row = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
                saved.append(material_public_view(row))
            conn.commit()
            self.send_json({"materials": saved, "message": "资料已在本机完成脱敏，原文件未保存。请继续人工核对脱敏副本。"})
        finally:
            conn.close()

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/api/sessions/") and path.endswith("/materials"):
            self.handle_material_upload(path.split("/")[-2])
            return
        try:
            incoming = self.read_json()
        except (ValueError, json.JSONDecodeError):
            self.send_json({"error": "invalid json"}, 400)
            return
        conn = db()
        try:
            if path == "/api/sessions":
                session_id = f"sess_{uuid.uuid4().hex[:12]}"
                created = now()
                conn.execute("INSERT INTO sessions(id, company_name, status, created_at, updated_at) VALUES (?, '', 'active', ?, ?)", (session_id, created, created))
                first = question_for(0)
                conn.execute("INSERT INTO messages(session_id, role, content, step, created_at) VALUES (?, 'assistant', ?, 0, ?)", (session_id, first["label"], created))
                conn.commit()
                self.send_json({"session_id": session_id, "question": first, "step": 0})
                return
            if path.startswith("/api/sessions/") and path.endswith("/answer"):
                parts = path.strip("/").split("/")
                session_id = parts[2]
                question_id = str(incoming.get("question_id", ""))
                value = str(incoming.get("value", "")).strip()
                session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
                question_index = next((i for i, question in enumerate(QUESTIONS) if question["id"] == question_id), -1)
                if session is None or question_index < 0 or not value:
                    self.send_json({"error": "invalid answer"}, 400)
                    return
                if session["status"] != "active":
                    report_row = conn.execute("SELECT * FROM reports WHERE session_id = ? ORDER BY created_at DESC LIMIT 1", (session_id,)).fetchone()
                    if report_row is not None:
                        self.send_json({"done": True, "report": report_from_row(report_row), "progress": 100})
                    else:
                        self.send_json({"error": "session is not active"}, 409)
                    return
                existing_answers = {row["question_id"]: row["answer"] for row in conn.execute("SELECT question_id, answer FROM answers WHERE session_id = ?", (session_id,))}
                if question_id in existing_answers:
                    if existing_answers[question_id] != value:
                        self.send_json({"error": "this answer was already saved with a different value"}, 409)
                        return
                    next_index = max((next((i for i, question in enumerate(QUESTIONS) if question["id"] == answer_id), -1) for answer_id in existing_answers), default=-1) + 1
                    if next_index < len(QUESTIONS):
                        question = question_for(next_index, existing_answers)
                        self.send_json({"done": False, "question": question, "step": next_index, "progress": round(next_index / len(QUESTIONS) * 100)})
                    else:
                        materials, material_context = session_materials(conn, session_id)
                        existing_answers["_materials"] = materials
                        existing_answers["_material_context"] = material_context
                        report = generate_report(existing_answers)
                        report["session_id"] = session_id
                        self.send_json({"done": True, "report": report, "progress": 100})
                    return
                if question_index != len(existing_answers):
                    self.send_json({"error": "please answer questions in order"}, 409)
                    return
                conn.execute("INSERT OR REPLACE INTO answers(session_id, question_id, answer) VALUES (?, ?, ?)", (session_id, question_id, value))
                conn.execute("INSERT INTO messages(session_id, role, content, step, created_at) VALUES (?, 'user', ?, ?, ?)", (session_id, value, question_index, now()))
                answers = {row["question_id"]: row["answer"] for row in conn.execute("SELECT question_id, answer FROM answers WHERE session_id = ?", (session_id,))}
                if question_id == "company_name":
                    conn.execute("UPDATE sessions SET company_name = ?, updated_at = ? WHERE id = ?", (value, now(), session_id))
                next_index = question_index + 1
                if next_index < len(QUESTIONS):
                    question = question_for(next_index, answers)
                    conn.execute("INSERT INTO messages(session_id, role, content, step, created_at) VALUES (?, 'assistant', ?, ?, ?)", (session_id, question["label"], next_index, now()))
                    conn.commit()
                    self.send_json({"done": False, "question": question, "step": next_index, "progress": round(next_index / len(QUESTIONS) * 100)})
                    return
                materials, material_context = session_materials(conn, session_id)
                answers["_materials"] = materials
                answers["_material_context"] = material_context
                report = generate_report(answers)
                report["session_id"] = session_id
                store_report(conn, report, session_id)
                conn.execute("UPDATE sessions SET status = 'complete', updated_at = ? WHERE id = ?", (now(), session_id))
                conn.execute("INSERT INTO messages(session_id, role, content, step, created_at) VALUES (?, 'assistant', ?, ?, ?)", (session_id, '诊断完成，已生成报告', len(QUESTIONS), now()))
                conn.commit()
                self.send_json({"done": True, "report": report, "progress": 100})
                return
            self.send_json({"error": "not found"}, 404)
        finally:
            conn.close()


if __name__ == "__main__":
    init_db()
    port = 8787
    print(f"企业 AI 转型快速诊断: http://localhost:{port}")
    # Bind locally and on the current LAN so the same responsive page can be opened on a phone.
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
