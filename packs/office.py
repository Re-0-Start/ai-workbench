"""Bounded, passive Office/PDF and tabular operations for the local workbench."""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
import csv
from datetime import date, time, timedelta
from decimal import Decimal, localcontext
from io import BytesIO, StringIO
import json
import math
from pathlib import PurePosixPath
import re
import unicodedata
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

__all__ = ["SPECS", "run"]

_MIB = 1024**2
_ROWS, _COLS, _CELLS = 10000, 128, 120000
_CHARS = 4 * _MIB
_FILE = {"type": "string", "format": "file"}
_TEXT = {"type": "string", "minLength": 1, "maxLength": 128}
_NAMES = {"type": "array", "items": _TEXT, "minItems": 1, "maxItems": _COLS}
_TRUE = {"type": "boolean", "default": True}
_FALSE = {"type": "boolean", "default": False}
_MAP = {"type": "object", "additionalProperties": True}
_PAGES = {"type": "string", "minLength": 1, "maxLength": 1400,
          "description": "页码从 1 开始。如 1,4-2,6，可倒序和重复，默认全部"}
_SHEET_NAME = {"type": "string", "minLength": 1, "maxLength": 31,
               "description": "Excel 工作表名，默认第一张可见表"}
_ENCODING = {"type": "string", "enum": ["utf-8-sig", "gb18030", "utf-16"], "default": "utf-8-sig",
             "description": "CSV/TSV 输入编码。utf-8-sig 兼容普通 UTF-8"}
_TABULAR = {
    "src": {**_FILE, "description": "CSV、TSV、XLSX 或 JSON。第一行列名或 JSON 记录数组"},
    "sheet": _SHEET_NAME, "encoding": _ENCODING,
    "delimiter": {"type": "string", "enum": [",", ";", "\t", "|"],
                  "description": "输入字段分隔符，默认按扩展名使用逗号或制表符"},
}
_TABLE_OUT = ["data", "csv", "rows", "columns", "escaped"]
_TABULAR_ENGINE = "csv + json + openpyxl"
_XLSX_REQ = ["py:openpyxl", "py:defusedxml"]
_EXTRACT = ["data", "text", "preview"]
_SECTION = {
    "type": "object", "properties": {
        "heading": _TEXT,
        "paragraphs": {"type": "array", "items": {"type": "string", "maxLength": 5000}, "maxItems": 80},
        "bullets": {"type": "array", "items": {"type": "string", "maxLength": 500}, "maxItems": 50},
        "table": {"type": "array", "minItems": 1, "maxItems": 200,
                  "items": {"type": "array", "items": {"type": "string", "maxLength": 512},
                            "minItems": 1, "maxItems": 10}},
        "page_break": _FALSE,
    },
}
_SLIDE = {
    "type": "object", "required": ["title"], "properties": {
        "title": {"type": "string", "minLength": 1, "maxLength": 66},
        "bullets": {"type": "array", "minItems": 1, "maxItems": 6,
                    "items": {"type": "string", "minLength": 1, "maxLength": 100}},
        "table": {"type": "array", "minItems": 1, "maxItems": 8,
                  "items": {"type": "array", "items": {"type": "string", "maxLength": 48},
                            "minItems": 1, "maxItems": 5}},
        "notes": {"type": "string", "maxLength": 5000},
    },
}
_SHEET = {
    "type": "object", "required": ["name", "columns", "records"], "properties": {
        "name": _SHEET_NAME, "columns": _NAMES,
        "records": {"type": "array", "items": _MAP, "maxItems": _ROWS,
                    "description": "以列名为键，值为字符串、数字、布尔或 null。公式文本只按字符串写入"},
        "chart": {"type": "object", "required": ["category", "value"], "properties": {
            "category": _TEXT, "value": _TEXT, "title": _TEXT,
            "kind": {"type": "string", "enum": ["column", "line"], "default": "column"},
        }},
    },
}


def _spec(summary, engine, tags, inputs, required, outputs, requires, example):
    return {"summary": summary, "engine": engine, "tags": tags, "inputs": inputs,
            "required": required, "outputs": outputs, "requires": requires, "example": example}


SPECS = {
    "word.create": _spec(
        "生成带标题、清单和表格的 Word 报告 / create DOCX report",
        "python-docx", ["Word", "文档", "周报", "模板", "表格", "DOCX"],
        {"title": _TEXT, "subtitle": {"type": "string", "maxLength": 500},
         "sections": {"type": "array", "items": _SECTION, "minItems": 1, "maxItems": 80}},
        ["title", "sections"], ["document", "sections"], ["py:docx", "py:lxml"],
        {"title": "{{团队}} 周报", "sections": [{"heading": "交付", "bullets": ["完成初稿", "等待校对"]}]}),
    "word.extract": _spec(
        "按顺序提取 Word 段落、表格、页眉和页脚 / DOCX to text and JSON",
        "python-docx", ["Word", "段落", "DOCX", "表格", "提取", "页眉"],
        {"src": _FILE}, ["src"], _EXTRACT + ["paragraphs", "tables"],
        ["py:docx", "py:lxml", "py:defusedxml"], {"src": "report.docx"}),
    "slides.create": _spec(
        "生成宽屏 PowerPoint 演示文稿及演讲备注 / create PPTX slides",
        "python-pptx", ["PPT", "PPTX", "简报", "幻灯片", "演讲备注", "PowerPoint"],
        {"title": {"type": "string", "minLength": 1, "maxLength": 90},
         "subtitle": {"type": "string", "maxLength": 128},
         "slides": {"type": "array", "items": _SLIDE, "minItems": 1, "maxItems": 50,
                    "description": "另含自动生成的封面。每张内容页选择 bullets 或 table 中的一种"}},
        ["title", "slides"], ["presentation", "slides"], ["py:pptx", "py:lxml", "py:PIL"],
        {"title": "项目复盘", "slides": [{"title": "结论", "bullets": ["交付提前两天"], "notes": "提及试点范围"}]}),
    "slides.extract": _spec(
        "逐页读取幻灯片文字、表格和演讲备注 / PPTX slide and notes extraction",
        "python-pptx", ["PPT", "PPTX", "幻灯片", "备注", "演示文稿", "PowerPoint"],
        {"src": _FILE}, ["src"], _EXTRACT + ["slides"],
        ["py:pptx", "py:lxml", "py:PIL", "py:defusedxml"], {"src": "brief.pptx"}),
    "office.fill": _spec(
        "保留原有版式填充 Word 或 PPT 模板 / fill DOCX or PPTX placeholders",
        "lxml + defusedxml", ["Word", "PPTX", "DOCX", "套打", "模板替换", "邮件合并"],
        {"src": _FILE, "values": {**_MAP, "description": "替换 {{字段}} 的单行字符串映射，支持跨格式分段"},
         "strict": {**_TRUE, "description": "缺少模板字段时报错。关闭后保留未填标签"}},
        ["src", "values"], ["document", "replacements", "unused", "missing"],
        ["py:lxml", "py:defusedxml"], {"src": "template.docx", "values": {"团队": "设计组"}}),
    "excel.create": _spec(
        "生成多工作表、筛选、冻结标题及可编辑图表 / create XLSX workbook and charts",
        "openpyxl", ["Excel", "XLSX", "折线图", "柱状图", "电子表格", "报表"],
        {"sheets": {"type": "array", "items": _SHEET, "minItems": 1, "maxItems": 24}},
        ["sheets"], ["workbook", "sheets", "rows"], ["py:openpyxl"],
        {"sheets": [{"name": "销量", "columns": ["城市", "件数"], "records": [{"城市": "广州", "件数": 30}],
                     "chart": {"category": "城市", "value": "件数", "kind": "column"}}]}),
    "excel.extract": _spec(
        "列出工作表并读取行、日期和公式文本或缓存值 / inspect XLSX worksheet",
        "openpyxl", ["Excel", "XLSX", "公式", "只读", "数据提取", "工作表"],
        {"src": _FILE, "sheet": _SHEET_NAME,
         "formulas": {"type": "string", "enum": ["literal", "cached"], "default": "literal",
                      "description": "literal 返回公式文本。cached 仅读取上次缓存值，可能为 null"},
         "start_row": {"type": "integer", "minimum": 1, "maximum": _ROWS + 1, "default": 1},
         "max_rows": {"type": "integer", "minimum": 1, "maximum": _ROWS + 1, "default": 1000}},
        ["src"], ["data", "sheets", "sheet", "rows", "truncated"], _XLSX_REQ,
        {"src": "sales.xlsx", "sheet": "销量", "max_rows": 200}),
    "table.convert": _spec(
        "转换 CSV、TSV、JSON 和 Excel，保护文本字段 / safe tabular conversion",
        _TABULAR_ENGINE, ["CSV", "Excel", "TSV", "JSON", "转码", "GB18030", "导出"],
        {**_TABULAR, "format": {"type": "string", "enum": ["csv", "tsv", "json", "xlsx"]}},
        ["src", "format"], ["file", "rows", "columns", "escaped"], _XLSX_REQ,
        {"src": "orders.csv", "encoding": "gb18030", "format": "xlsx"}),
    "table.clean": _spec(
        "清理空白、缺失值、重复记录和列名 / clean and deduplicate table",
        _TABULAR_ENGINE, ["CSV", "清洗", "Excel", "去重", "列选择", "缺失值", "规范化"],
        {**_TABULAR, "trim": _TRUE, "collapse_space": _FALSE, "drop_blank": _TRUE,
         "null_tokens": {"type": "array", "items": _TEXT, "maxItems": 50},
         "numeric": {**_NAMES, "description": "转换为数字的列。非空值无法解析时报错"},
         "dedupe_by": {**_NAMES, "description": "按指定列去重，保留第一条。默认不去重"},
         "ignore_case": {**_FALSE, "description": "对去重键忽略大小写"},
         "select": {**_NAMES, "description": "按原列名选择并排序"},
         "rename": {**_MAP, "description": "原列名到新列名的字符串映射"}},
        ["src"], _TABLE_OUT + ["blank_rows", "duplicates"], _XLSX_REQ,
        {"src": "orders.csv", "dedupe_by": ["订单号"], "numeric": ["金额"], "null_tokens": ["N/A"]}),
    "table.profile": _spec(
        "检测空值、重复行、唯一值与数值分布 / data quality profile",
        _TABULAR_ENGINE, ["数据质量", "描述统计", "CSV", "Excel", "缺失率", "中位数"],
        _TABULAR, ["src"], ["data", "report", "rows", "columns", "duplicates"], _XLSX_REQ,
        {"src": "orders.csv"}),
    "table.aggregate": _spec(
        "按一列或多列分组汇总、计算均值中位数和极值 / group by and aggregate",
        _TABULAR_ENGINE, ["汇总", "统计", "分组", "透视", "CSV", "Excel"],
        {**_TABULAR, "group_by": _NAMES, "value": _TEXT}, ["src", "value"], _TABLE_OUT, _XLSX_REQ,
        {"src": "orders.csv", "group_by": ["地区"], "value": "金额"}),
    "table.report": _spec(
        "从同一份表格生成 Excel 图表、Word 报告及 PPT 简报 / publish a local Office report set",
        "openpyxl + python-docx + python-pptx", ["月报", "周报", "Excel", "PPT", "Word", "CSV", "图表", "报告"],
        {**_TABULAR, "title": {"type": "string", "minLength": 1, "maxLength": 36},
         "group_by": _TEXT, "value": _TEXT,
         "top": {"type": "integer", "minimum": 1, "maximum": 6, "default": 6,
                 "description": "简报按合计降序展示的分组数，Excel 和 JSON 保留所有组"}},
        ["src", "title", "group_by", "value"],
        ["data", "workbook", "document", "presentation", "rows", "groups", "shown", "missing"],
        [*_XLSX_REQ, "py:docx", "py:pptx", "py:lxml", "py:PIL"],
        {"src": "orders.csv", "title": "门店月报", "group_by": "城市", "value": "件数", "top": 5}),
    "table.join": _spec(
        "按复合键关联两张表，核对未匹配行 / join tables and reconcile keys",
        _TABULAR_ENGINE, ["CSV", "关联", "查找", "对账", "Excel", "VLOOKUP"],
        {"left": _FILE, "right": _FILE, "keys": _NAMES, "left_sheet": _SHEET_NAME,
         "right_sheet": _SHEET_NAME, "encoding": _ENCODING,
         "how": {"type": "string", "enum": ["left", "inner", "full"], "default": "left"},
         "allow_many": {**_FALSE, "description": "允许右表重复键和多对多展开，仍受输出行数限制"}},
        ["left", "right", "keys"], _TABLE_OUT + ["matched_left", "left_only", "right_only"], _XLSX_REQ,
        {"left": "orders.csv", "right": "customers.xlsx", "keys": ["客户号"], "how": "left"}),
    "pdf.extract": _spec(
        "按页提取 PDF 文本、尺寸和旋转角，列出无文本页 / extract PDF pages and text",
        "pypdf", ["PDF", "页码", "文本", "摘录", "扫描件", "旋转"],
        {"src": _FILE, "pages": _PAGES}, ["src"], _EXTRACT + ["pages", "total_pages", "pages_without_text"],
        ["py:pypdf"], {"src": "report.pdf", "pages": "1,3-5"}),
    "pdf.compose": _spec(
        "合并、选页、重排和旋转 PDF / merge, reorder and rotate PDF pages",
        "pypdf", ["PDF", "旋转", "合并", "裁选", "抽页", "排序"],
        {"parts": {"type": "array", "minItems": 1, "maxItems": 24, "items": {
            "type": "object", "required": ["src"], "properties": {
                "src": _FILE, "pages": _PAGES,
                "rotate": {"type": "integer", "enum": [0, 90, 180, 270], "default": 0}}}}},
        ["parts"], ["pdf", "pages"], ["py:pypdf"],
        {"parts": [{"src": "cover.pdf"}, {"src": "body.pdf", "pages": "1-3", "rotate": 90}]}),
    "pdf.split": _spec(
        "按固定页数拆分 PDF 并打包 / split PDF into a ZIP archive",
        "pypdf + zipfile", ["PDF", "拆分", "逐页", "分卷", "ZIP"],
        {"src": _FILE, "pages_per_file": {"type": "integer", "minimum": 1, "maximum": 300, "default": 1}},
        ["src"], ["archive", "parts", "pages"], ["py:pypdf"], {"src": "report.pdf", "pages_per_file": 5}),
}


def _read(path, suffixes, limit=16 * _MIB):
    if path.suffix.lower() not in suffixes or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"输入须为 {' / '.join(suffixes)}，大小在 1 字节至 {limit // _MIB} MiB 之间")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("输入文件过大")
    return raw


def _save(ctx, name, raw):
    if len(raw) > 32 * _MIB:
        raise ValueError("输出文件超过 32 MiB，请缩小处理范围")
    path = ctx.out(name)
    path.write_bytes(raw)
    return str(path)


def _json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def _extracted(ctx, stem, data, text, **summary):
    from aiwb.base import suspicious
    if len(text) > _CHARS:
        raise ValueError("提取文本超过 4 百万字符，请拆分文件或减少选页")
    return {"data": _save(ctx, stem + ".json", _json_bytes(data)),
            "text": _save(ctx, stem + ".txt", text.encode("utf-8")),
            "preview": "[预览含敏感标记，已隐藏]" if suspicious(text[:800]) else text[:400], **summary}


def _valid_text(value, maximum=32767):
    if (not isinstance(value, str) or len(value) > maximum or
            re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value)):
        raise ValueError(f"文本包含无效字符，或长度超过 {maximum}")
    return value


def _width(value):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in value)


def _xml_check(raw, editing, budget):
    from defusedxml.ElementTree import iterparse
    from xml.etree.ElementTree import ParseError
    depth = 0
    try:
        for event, node in iterparse(BytesIO(raw), ("start", "end"), forbid_dtd=True,
                                     forbid_entities=True, forbid_external=True):
            if event == "end":
                depth -= 1
                if editing and node.tag.endswith("}instrText") and not re.fullmatch(
                        r"(?i)\s*(?:page|numpages|sectionpages|section)(?:\s+\\\*\s+(?:arabic|mergeformat))*\s*",
                        node.text or ""):
                    raise ValueError("填充模板只支持常用页码和节编号域")
                node.clear()
                continue
            depth += 1
            budget -= 1
            if depth > 80 or budget < 0 or len(node.attrib) > 256:
                raise ValueError("Office XML 过于复杂")
            tag = node.tag.rsplit("}", 1)[-1].lower()
            if tag == "relationship":
                kind = node.get("Type", "").rsplit("/", 1)[-1].lower()
                target = node.get("Target", "")
                external = (node.get("TargetMode", "").lower() == "external" or
                            re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:|^[/\\]{2}", target.strip()))
                if external and (editing or kind != "hyperlink"):
                    raise ValueError("不接受外部资源关系，填充模板时也须移除外部超链接")
                if kind in ("oleobject", "package", "control", "attachedtemplate", "externallink",
                            "vbaproject", "afchunk", "webextension", "subdocument"):
                    raise ValueError("不接受嵌入对象或活动内容")
            if tag in ("default", "override") and re.search(
                    r"vba|macroenabled|activex|oleobject|macrosheet|externalLink|binary",
                    node.get("ContentType", ""), re.I):
                raise ValueError("Office 包含宏或嵌入的二进制内容")
            if tag in ("oleobject", "altchunk", "control", "objectembed", "webextension"):
                raise ValueError("不接受活动控件或嵌入对象")
            if editing and tag == "fldsimple":
                raise ValueError("模板中存在未支持的简单域")
            if editing and tag in ("hlinkclick", "hlinkhover") and node.get("action"):
                raise ValueError("填充模板不保留主动点击操作")
            if tag == "gridspan":
                for key, val in node.attrib.items():
                    if key.endswith("}val") and not 1 <= int(val) <= 128:
                        raise ValueError("表格合并跨度过大")
            if tag in ("row", "c") and "spreadsheetml" in node.tag:
                coordinate = node.get("r")
                if not coordinate:
                    continue
                if tag == "row":
                    if not 1 <= int(coordinate) <= _ROWS + 1:
                        raise ValueError("工作表超过 10001 行")
                else:
                    cell = re.fullmatch(r"([A-Z]{1,2})([1-9][0-9]{0,4})", coordinate.upper())
                    if (not cell or int(cell[2]) > _ROWS + 1 or
                            (len(cell[1]) == 2 and cell[1] > "DX")):
                        raise ValueError("单元格超出 A1:DX10001 的范围")
    except ParseError as exc:
        raise ValueError("Office XML 格式无效") from exc
    return budget


def _package(path, suffixes, *, editing=False):
    """Preflight the exact bytes passed to the parser. Never extract ZIP members to disk."""
    raw = _read(path, suffixes)
    root = {".xlsx": "xl/workbook.xml", ".docx": "word/document.xml",
            ".pptx": "ppt/presentation.xml"}[path.suffix.lower()]
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist()) > 1500:
                raise ValueError("Office 包内文件过多")
            names = set()
            total, budget = 0, 500000
            for part in archive.infolist():
                name = part.filename.lower()
                total += part.file_size
                if (name in names or "\\" in name or ":" in name or name.startswith("/") or
                        ".." in PurePosixPath(name).parts or name != part.orig_filename.lower()):
                    raise ValueError("Office 包中存在重复或无效路径")
                names.add(name)
                if (part.flag_bits & 1 or part.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or part.file_size > 12 * _MIB or total > 32 * _MIB
                        or part.file_size > max(256 * 1024, part.compress_size * 200)):
                    raise ValueError("Office 包加密、压缩比过高或解压体积过大")
                if part.is_dir():
                    continue
                if re.search(r"(?:^|/)(?:embeddings|activex|externallinks|macrosheets|_xmlsignatures|"
                             r"customui|webextensions|ctrlprops)/|vbaproject", name):
                    raise ValueError("不支持含嵌入文件、宏、外部引用或签名的 Office 包")
                payload = archive.read(part)
                if len(payload) != part.file_size or payload.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
                    raise ValueError("嵌套压缩包或嵌入对象不受支持")
                if name.endswith((".xml", ".rels", ".vml")):
                    budget = _xml_check(payload, editing, budget)
                elif re.fullmatch(r"(?:ppt|word|xl)/printersettings/printersettings\d+\.bin", name) and len(payload) <= 131072:
                    continue
                elif not name.endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff",
                                        ".wmf", ".emf", ".wdp", ".webp")):
                    raise ValueError("Office 包包含未支持的附加部件")
            if not {root, "[content_types].xml", "_rels/.rels"}.issubset(names):
                raise ValueError("文件扩展名与 Office 文档结构不匹配")
    except (BadZipFile, EOFError, NotImplementedError) as exc:
        raise ValueError("Office 压缩包无效或已损坏") from exc
    return BytesIO(raw)


_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAW_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_LABEL = r"[\w.-]{1,80}"
_TOKEN = r"\{\{[ \t]{0,16}(" + _LABEL + r")[ \t]{0,16}\}\}"


def _replace_runs(nodes, values, state):
    """Map character offsets back to the original run, keeping each run's formatting."""
    pieces, ends, size = [], [], 0
    for node in nodes:
        pieces.append(node.text or "")
        size += len(pieces[-1])
        ends.append(size)
    matches = list(re.finditer(_TOKEN, "".join(pieces)))
    if not matches:
        return
    if len(matches) > 1000:
        raise ValueError("单段模板标签过多")
    for match in reversed(matches):
        key = match[1]
        if key not in values:
            state["missing"].add(key)
            continue
        replacement = values[key]
        state["used"].add(key)
        state["count"] += 1
        state["length"] += len(replacement)
        if state["count"] > 10000 or state["length"] > _MIB:
            raise ValueError("模板替换内容过多")
        start = bisect_right(ends, match.start())
        stop = bisect_right(ends, match.end() - 1)
        first = match.start() - (ends[start - 1] if start else 0)
        last = match.end() - (ends[stop - 1] if stop else 0)
        prefix, suffix = pieces[start][:first], pieces[stop][last:]
        pieces[start] = prefix + replacement
        if start == stop:
            pieces[start] += suffix
        else:
            pieces[start + 1:stop] = [""] * (stop - start - 1)
            pieces[stop] = suffix
    for node, value in zip(nodes, pieces):
        if (node.text or "") != value:
            node.text = value
            if value.strip() != value:
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _fill(p, ctx):
    from lxml import etree
    path, values = ctx.file(p["src"]), p["values"]
    if not values or len(values) > 300:
        raise ValueError("请提供 1 至 300 个替换字段")
    for key, value in values.items():
        if not re.fullmatch(_LABEL, key) or re.search(r"[\t\r\n]", _valid_text(value, 4096)):
            raise ValueError("字段名只能用字母、汉字、数字、点、连字符和下划线，替换文本须为单行")
    raw = _package(path, (".docx", ".pptx"), editing=True)
    output = BytesIO()
    state = {"used": set(), "missing": set(), "count": 0, "length": 0}
    part_pattern = (r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml"
                    r"|ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml")
    with ZipFile(raw) as source, ZipFile(output, "w", ZIP_DEFLATED) as dest:
        for name in source.namelist():
            payload = source.read(name)
            if re.fullmatch(part_pattern, name):
                root = etree.fromstring(payload, etree.XMLParser(resolve_entities=False, no_network=True))
                before = state["count"]
                for ns in (_WORD_NS, _DRAW_NS):
                    for para in root.iter(ns + "p"):
                        group = []
                        for node in para.iterdescendants():
                            if node.tag == ns + "t":
                                if next(node.iterancestors(ns + "p"), None) is para:
                                    group.append(node)
                            elif node.tag in (ns + "br", ns + "tab", ns + "fldChar", ns + "p", ns + "cr"):
                                _replace_runs(group, values, state)
                                group = []
                        _replace_runs(group, values, state)
                if before != state["count"]:
                    payload = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
            dest.writestr(name, payload)
    if p.get("strict", True) and state["missing"]:
        raise ValueError("模板中有未提供值的字段，请补全 values 或设置 strict=false")
    return {"document": _save(ctx, "filled" + path.suffix.lower(), output.getvalue()),
            "replacements": state["count"], "unused": sorted(set(values) - state["used"]),
            "missing": sorted(state["missing"])}


def _matrix(rows):
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("每张表的所有行必须有相同且非零的列数")
    return len(rows), len(rows[0])


def _word_create(p, ctx):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    doc = Document()
    doc.core_properties.title = _valid_text(p["title"], 128)
    doc.core_properties.author = "AI Workbench"
    page = doc.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.2)
    page.top_margin = page.bottom_margin = Cm(2)
    for name, size, color in (("Normal", 11, "243746"), ("Title", 26, "193856"),
                              ("Subtitle", 13, "41627D"), ("Heading 1", 16, "006B66")):
        style = doc.styles[name]
        style.font.name = "Calibri"
        style.font.size, style.font.color.rgb = Pt(size), RGBColor.from_string(color)
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    doc.styles["Normal"].paragraph_format.line_spacing = 1.3
    doc.add_paragraph(p["title"], "Title")
    if p.get("subtitle"):
        doc.add_paragraph(p["subtitle"], "Subtitle")
    total_cells = total_paragraphs = 0
    for section in p["sections"]:
        if not any(section.get(k) for k in ("heading", "paragraphs", "bullets", "table")):
            raise ValueError("每节至少提供一个标题、段落、清单或表格")
        if section.get("page_break"):
            doc.add_page_break()
        if section.get("heading"):
            doc.add_heading(section["heading"], level=1)
        for key, style in (("paragraphs", "Normal"), ("bullets", "List Bullet")):
            for line in section.get(key, ()):
                total_paragraphs += 1
                if total_paragraphs > 2000:
                    raise ValueError("单次最多生成 2000 个段落和列表项")
                doc.add_paragraph(_valid_text(line), style)
        if "table" not in section:
            continue
        rows = section["table"]
        height, width = _matrix(rows)
        total_cells += height * width
        if total_cells > 3000:
            raise ValueError("单次最多生成 3000 个 Word 表格单元格")
        table = doc.add_table(rows=height, cols=width, style="Table Grid")
        for index, (row, values) in enumerate(zip(table.rows, rows)):
            if index == 0:
                row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            for cell, value in zip(row.cells, values):
                para = cell.paragraphs[0]
                para.paragraph_format.space_before = para.paragraph_format.space_after = Pt(4)
                run = para.add_run(_valid_text(value, 512))
                run.font.size = Pt(10)
                if index == 0:
                    run.bold, run.font.color.rgb = True, RGBColor.from_string("FFFFFF")
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "193856" if index == 0 else ("F1F6F9" if index % 2 == 0 else "FFFFFF"))
                cell._tc.get_or_add_tcPr().append(shading)
    output = BytesIO()
    doc.save(output)
    return {"document": _save(ctx, "report.docx", output.getvalue()), "sections": len(p["sections"])}


def _word_blocks(container):
    from docx.table import Table, _Cell
    blocks = []
    for item in container.iter_inner_content():
        if isinstance(item, Table):
            # Iterate actual cells once. Expanding merges into a grid may amplify a single value.
            rows = []
            for row in item.rows:
                cells = [_Cell(tc, item) for tc in row._tr.tc_lst]
                rows.append([_blocks_text(_word_blocks(cell)) for cell in cells])
            blocks.append({"type": "table", "rows": rows})
        elif item.text:
            blocks.append({"type": "paragraph", "style": getattr(item.style, "name", ""), "text": item.text})
    return blocks


def _blocks_text(blocks):
    return "\n".join("\n".join("\t".join(row) for row in entry["rows"])
                     if entry["type"] == "table" else entry["text"] for entry in blocks)


def _word_extract(p, ctx):
    from docx import Document
    doc = Document(_package(ctx.file(p["src"]), (".docx",)))
    blocks = _word_blocks(doc)
    data = {"blocks": blocks, "headers": [], "footers": []}
    for index, section in enumerate(doc.sections, 1):
        for kind in ("header", "footer"):
            for variant in ("", "first_page_", "even_page_"):
                part = getattr(section, variant + kind)
                if not part.is_linked_to_previous:
                    data[kind + "s"].append({"section": index, "variant": variant.rstrip("_") or "default",
                                              "blocks": _word_blocks(part)})
    text = "\n".join(filter(None, [
        *(_blocks_text(part["blocks"]) for part in data["headers"]),
        _blocks_text(blocks), *(_blocks_text(part["blocks"]) for part in data["footers"])]))
    tables = sum(b["type"] == "table" for b in blocks)
    return _extracted(ctx, "word", data, text, paragraphs=len(blocks) - tables, tables=tables)


def _slides_create(p, ctx):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
    from pptx.util import Inches, Pt
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
    deck.core_properties.title, deck.core_properties.author = p["title"], "AI Workbench"
    ink, teal, white, grey = "173651", "00746D", "FFFFFF", "DFEEF2"

    def text_style(para, text, size, color, bold=False):
        para.text = text
        para.font.name = "Microsoft YaHei"
        para.font.size, para.font.bold = Pt(size), bold
        para.font.color.rgb = RGBColor.from_string(color)
        para.space_before = para.space_after = Pt(0)
        para.line_spacing = 1.08

    def frame(slide, x, y, width, height, title=False):
        shape = slide.shapes.title if title else slide.shapes.add_textbox(0, 0, 1, 1)
        shape.left, shape.top = Inches(x), Inches(y)
        shape.width, shape.height = Inches(width), Inches(height)
        area = shape.text_frame
        area.clear()
        area.auto_size = MSO_AUTO_SIZE.NONE
        area.margin_left = area.margin_right = area.margin_top = area.margin_bottom = 0
        area.word_wrap = True
        area.vertical_anchor = MSO_ANCHOR.MIDDLE
        return area.paragraphs[0]

    def single_line(value, width):
        if re.search(r"[\r\n\t]", _valid_text(value)) or _width(value) > width:
            raise ValueError("幻灯片文本过长或包含换行，请精简内容或拆成多张幻灯片")
        return value

    for index, spec in enumerate([p, *p["slides"]]):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(ink if index == 0 else white)
        if index == 0:
            title = single_line(p["title"], 76)
            text_style(frame(slide, 0.85, 1.7, 11.6, 2.6, True), title, 39 if _width(title) <= 60 else 33, white, True)
            if p.get("subtitle"):
                text_style(frame(slide, 0.88, 4.4, 11.4, 1.4), single_line(p["subtitle"], 110), 20, grey)
            continue
        title = single_line(spec["title"], 58)
        text_style(frame(slide, 0.8, 0.4, 11.7, 0.9, True), title, 30 if _width(title) <= 46 else 24, ink, True)
        if bool(spec.get("table")) == bool(spec.get("bullets")):
            raise ValueError("每张内容页须提供 bullets 或 table 中的一种")
        if spec.get("bullets"):
            lines = [single_line(line, 82) for line in spec["bullets"]]
            height = min(1.25, 5.2 / len(lines))
            for i, line in enumerate(lines):
                y = 1.55 + height * i
                text_style(frame(slide, 0.85, y, 0.7, height), f"{i + 1:02d}", 14, teal, True)
                text_style(frame(slide, 1.6, y, 10.9, height), line,
                           18 if _width(line) > 58 or len(lines) > 5 else 22, ink)
        else:
            rows = spec["table"]
            height, width = _matrix(rows)
            table = slide.shapes.add_table(height, width, Inches(0.8), Inches(1.65),
                                           Inches(11.7), Inches(min(5, height * 0.85))).table
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    cell = table.cell(i, j)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(teal if i == 0 else ("EFF6F7" if i % 2 else white))
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    text_style(cell.text_frame.paragraphs[0], single_line(value, 84 // width),
                               15 if width < 4 else 13, white if i == 0 else ink, i == 0)
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = _valid_text(spec["notes"], 5000)
    output = BytesIO()
    deck.save(output)
    return {"presentation": _save(ctx, "brief.pptx", output.getvalue()), "slides": len(deck.slides)}


def _slide_blocks(shapes, title):
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    for shape in shapes:
        if title is not None and shape.shape_id == title.shape_id:
            continue
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _slide_blocks(shape.shapes, None)
        elif shape.has_table:
            yield {"type": "table", "rows": [[cell.text for cell in row.cells] for row in shape.table.rows]}
        elif shape.has_text_frame and shape.text.strip():
            yield {"type": "text", "text": shape.text}


def _slides_extract(p, ctx):
    from pptx import Presentation
    deck = Presentation(_package(ctx.file(p["src"]), (".pptx",)))
    if len(deck.slides) > 300:
        raise ValueError("最多读取 300 张幻灯片")
    data, pages = [], []
    for i, slide in enumerate(deck.slides, 1):
        title_shape = slide.shapes.title
        title = title_shape.text if title_shape is not None else ""
        blocks = list(_slide_blocks(slide.shapes, title_shape))
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        note_text = notes.text if notes is not None else ""
        data.append({"number": i, "title": title, "blocks": blocks, "notes": note_text})
        pages.append("\n".join(filter(None, [f"[{i}] {title}", _blocks_text(blocks),
                                              "备注\n" + note_text if note_text else ""])))
    return _extracted(ctx, "slides", {"slides": data}, "\n\n".join(pages), slides=len(data))


def _scalar(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (float, int)):
        if abs(value) > 10**100 or not math.isfinite(value):
            raise ValueError("只支持有限且绝对值不超过 10^100 的数字")
        return value
    if isinstance(value, str):
        return _valid_text(value)
    raise ValueError("单元格只允许文本、数字、布尔值或 null")


def _columns(names):
    if not isinstance(names, list) or not 1 <= len(names) <= _COLS:
        raise ValueError("表格须包含 1 至 128 个列名")
    for name in names:
        if (not _valid_text(name, 128).strip() or name.strip() != name or
                re.search(r"[\t\r\n]", name)):
            raise ValueError("列名不能为空、包含换行或以空白开头、结尾")
    if len(set(names)) != len(names):
        raise ValueError("列名不能重复")
    return names


def _subset(columns, names):
    if not set(_columns(names)).issubset(columns):
        raise ValueError("引用了表格中不存在的列，请检查列名")
    return names


def _check_shape(rows, cols):
    if rows > _ROWS or cols > _COLS or rows * cols > _CELLS:
        raise ValueError("单表最多 10000 条记录、128 列和 120000 个数据单元格")


def _records(columns, records):
    _columns(columns)
    if not isinstance(records, list):
        raise ValueError("records 必须为记录数组")
    _check_shape(len(records), len(columns))
    result, allowed = [], set(columns)
    total = sum(map(len, columns)) * len(records)
    for row in records:
        if not isinstance(row, dict) or not allowed.issuperset(row):
            raise ValueError("每条记录须为对象，且不能含有 columns 之外的列")
        normalized = {name: _scalar(row.get(name)) for name in columns}
        total += sum(len(v) for v in normalized.values() if isinstance(v, str))
        if total > _CHARS:
            raise ValueError("表格文本总量过大")
        result.append(normalized)
    return columns, result


def _excel_value(value):
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    # Array formulas are objects in openpyxl. Return their formula text only.
    if hasattr(value, "text"):
        value = value.text
    return _scalar(value)


def _sheet_data(path, name=None, *, cached=False, start=1, limit=_ROWS + 1):
    from openpyxl import load_workbook
    raw = _package(path, (".xlsx",))
    book = load_workbook(raw, read_only=True, data_only=cached, keep_links=False)
    try:
        if not 1 <= len(book.worksheets) <= 64:
            raise ValueError("工作簿须包含 1 至 64 个工作表")
        sheets = [{"name": s.title, "state": s.sheet_state, "rows": s.max_row, "columns": s.max_column}
                  for s in book.worksheets]
        sheet = next((s for s in book.worksheets if (s.title == name if name else s.sheet_state == "visible")), None)
        if sheet is None:
            raise ValueError("工作表不存在或没有可见工作表")
        if (sheet.max_row or 0) > _ROWS + 1 or (sheet.max_column or 0) > _COLS:
            raise ValueError("工作表的行列范围过大，请先裁减空白行列")
        if not 1 <= start <= _ROWS + 1 or not 1 <= limit <= _ROWS + 1:
            raise ValueError("起始行与行数必须在 1 至 10001 之间")
        rows, total, width = [], 0, sheet.max_column or 0
        truncated = False
        # Explicit upper bounds avoid expanding a malicious or absent dimension.
        # Read one extra row to detect truncation even when the declared size is stale.
        for values in sheet.iter_rows(min_row=start, max_row=min(_ROWS + 1, start + limit),
                                      max_col=_COLS, values_only=True):
            if len(rows) == limit:
                truncated = True
                break
            end = len(values)
            while end and values[end - 1] is None:
                end -= 1
            width = max(width, end)
            _check_shape(len(rows), width)
            row = [_excel_value(v) for v in values[:end]]
            total += sum(len(v) for v in row if isinstance(v, str))
            if total > _CHARS:
                raise ValueError("单元格文本总量过大，请减少读取行数")
            rows.append(row)
        for row in rows:
            row.extend([None] * (width - len(row)))
        return {"sheet": sheet.title, "sheets": sheets, "start_row": start, "rows": rows,
                "truncated": truncated, "formulas": "cached" if cached else "literal"}
    finally:
        book.close()


def _excel_extract(p, ctx):
    data = _sheet_data(ctx.file(p["src"]), p.get("sheet"), cached=p.get("formulas") == "cached",
                       start=p.get("start_row", 1), limit=p.get("max_rows", 1000))
    return {"data": _save(ctx, "worksheet.json", _json_bytes(data)), "sheet": data["sheet"],
            "sheets": data["sheets"], "rows": len(data["rows"]), "truncated": data["truncated"]}


def _excel_chart(sheet, columns, records, config):
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.utils import get_column_letter
    category, value = _subset(columns, [config["category"], config["value"]])
    if not 1 <= len(records) <= 100 or any(
            type(r[value]) not in (int, float) or type(r[value]) is int and abs(r[value]) >= 10**15
            for r in records):
        raise ValueError("图表须有 1 至 100 行数据，且指标只能包含数字，整数最多 15 位")
    if config.get("kind") == "line":
        chart = LineChart()
    else:
        chart = BarChart()
        chart.type = "col"
    chart.title = config.get("title", value)
    chart.legend = None
    chart.height, chart.width = 9, 16
    chart.add_data(Reference(sheet, min_col=columns.index(value) + 1, min_row=1, max_row=len(records) + 1),
                   titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=columns.index(category) + 1, min_row=2, max_row=len(records) + 1))
    sheet.add_chart(chart, f"{get_column_letter(len(columns)+2)}2")


def _workbook(sheets):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    book.properties.creator = "AI Workbench"
    dark = PatternFill("solid", fgColor="173651")
    stripe = PatternFill("solid", fgColor="F0F6F8")
    heading = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    align = Alignment(vertical="center", wrap_text=True)
    titles, cell_count, row_count = set(), 0, 0
    for info in sheets:
        title = _valid_text(info["name"], 31)
        if (not title.strip() or title.casefold() in titles or title.startswith("'") or title.endswith("'") or
                re.search(r"[\[\]:\\/*?\r\n\t]", title)):
            raise ValueError("Excel 工作表名重复或包含不支持的字符")
        titles.add(title.casefold())
        columns, records = _records(info["columns"], info["records"])
        cell_count += len(columns) * (len(records) + 1)
        row_count += len(records)
        if cell_count > _CELLS + _COLS:
            raise ValueError("工作簿总单元格数量过多")
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False
        sheet.row_dimensions[1].height = 26
        widths = [_width(column) for column in columns]
        for row_index in range(len(records) + 1):
            row = columns if row_index == 0 else [records[row_index - 1][c] for c in columns]
            for col_index, value in enumerate(row, 1):
                # Excel represents only 15 significant digits reliably. Preserve long identifiers.
                if type(value) is int and abs(value) >= 10**15:
                    value = str(value)
                cell = sheet.cell(row_index + 1, col_index, value)
                if isinstance(value, str):
                    # Override openpyxl's heuristic for formulas and error constants.
                    cell.data_type = "s"
                if not row_index:
                    cell.font, cell.fill, cell.alignment = heading, dark, align
                elif row_index % 2 == 0:
                    cell.fill = stripe
                if value is not None and row_index < 150:
                    widths[col_index - 1] = max(widths[col_index - 1], _width(str(value)[:60]))
        for index, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(index)].width = max(11, min(50, width + 4))
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(records) + 1}"
        if "chart" in info:
            _excel_chart(sheet, columns, records, info["chart"])
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue(), row_count


def _excel_create(p, ctx):
    raw, rows = _workbook(p["sheets"])
    return {"workbook": _save(ctx, "workbook.xlsx", raw), "rows": rows, "sheets": len(p["sheets"])}


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 包含重复字段")
    return result


def _table(path, options):
    suffix = path.suffix.lower()
    if options.get("sheet") and suffix != ".xlsx":
        raise ValueError("sheet 只适用于 XLSX 文件")
    if suffix == ".json":
        raw = _read(path, (".json",), 16 * _MIB)
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object)
        if isinstance(data, list) and all(isinstance(row, dict) for row in data):
            columns = list(dict.fromkeys(k for row in data for k in row))
            return _records(columns, data)
        if isinstance(data, dict) and "columns" in data and "records" in data:
            return _records(data["columns"], data["records"])
        raise ValueError("JSON 需要记录数组，或含 columns 和 records 的对象")
    if suffix == ".xlsx":
        data = _sheet_data(path, options.get("sheet"))
        if data["truncated"]:
            raise ValueError("表格行数超出限制")
        rows = iter(data["rows"])
    else:
        raw = _read(path, (".csv", ".tsv"), 8 * _MIB)
        encoding = options.get("encoding", "utf-8-sig")
        delimiter = options.get("delimiter", "\t" if suffix == ".tsv" else ",")
        if encoding not in _ENCODING["enum"] or delimiter not in _TABULAR["delimiter"]["enum"]:
            raise ValueError("不支持的文本编码或分隔符")
        rows = csv.reader(StringIO(raw.decode(encoding), newline=""), delimiter=delimiter, strict=True)
    try:
        header = next(rows, [])
        columns = _columns([str(name).strip() if name is not None else "" for name in header])
        records = []
        for line, row in enumerate(rows, 2):
            if not row:
                row = [None] * len(columns)
            if len(row) != len(columns):
                raise ValueError(f"第 {line} 条记录的字段数与表头不一致")
            _check_shape(len(records) + 1, len(columns))
            records.append(dict(zip(columns, row)))
    except csv.Error as exc:
        raise ValueError("CSV 格式或字段长度无效") from exc
    return _records(columns, records)


def _csv_data(columns, records, delimiter=","):
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter=delimiter, quoting=csv.QUOTE_ALL)
    escaped = 0

    def safe_field(value):
        nonlocal escaped
        if not isinstance(value, str):
            return value
        # Also recognize full-width tokens and leading whitespace or invisible marks.
        first = next((c for c in unicodedata.normalize("NFKC", value)
                      if not c.isspace() and unicodedata.category(c) != "Cf"), "")
        if first in {"=", "+", "-", "@"} or value.startswith(("\t", "\n", "\r")):
            escaped += 1
            return "'" + value
        return value

    writer.writerow(map(safe_field, columns))
    for row in records:
        writer.writerow(safe_field(row[c]) for c in columns)
    return stream.getvalue().encode("utf-8-sig"), escaped


def _table_result(ctx, stem, columns, records, **extra):
    columns, records = _records(columns, records)
    raw, escaped = _csv_data(columns, records)
    return {"data": _save(ctx, stem + ".json", _json_bytes({"columns": columns, "records": records})),
            "csv": _save(ctx, stem + ".csv", raw), "rows": len(records),
            "columns": columns, "escaped": escaped, **extra}


def _convert(p, ctx):
    columns, records = _table(ctx.file(p["src"]), p)
    kind, escaped = p["format"], 0
    if kind in ("csv", "tsv"):
        raw, escaped = _csv_data(columns, records, "\t" if kind == "tsv" else ",")
    elif kind == "json":
        raw = _json_bytes({"columns": columns, "records": records})
    elif kind == "xlsx":
        raw, _ = _workbook([{"name": "Data", "columns": columns, "records": records}])
    else:
        raise ValueError("不支持的目标表格格式")
    return {"file": _save(ctx, "converted." + kind, raw), "rows": len(records),
            "columns": columns, "escaped": escaped}


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()


def _key_value(value, ignore_case=False):
    # Preserve identifiers like "001". Keep booleans distinct from 0 and 1.
    if isinstance(value, bool):
        return (bool, value)
    if ignore_case and isinstance(value, str):
        return value.casefold()
    return value


def _key(row, fields, ignore_case=False):
    return tuple([_key_value(row[name], ignore_case) for name in fields])


def _decimal(value):
    if isinstance(value, bool):
        return None
    text = str(value).strip()
    if len(text) > 100 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?", text):
        return None
    number = Decimal(text)
    return number if number.is_zero() or (-100 <= number.adjusted() <= 100 and number.copy_abs() <= 10**100) else None


def _number(number):
    return int(number) if number == number.to_integral_value() else float(number)


def _clean(p, ctx):
    columns, rows = _table(ctx.file(p["src"]), p)
    numeric, keys = p.get("numeric", []), p.get("dedupe_by", [])
    selected = _subset(columns, p.get("select", columns))
    rename = p.get("rename", {})
    for names, allowed in ((numeric, columns), (keys, columns), (list(rename), selected)):
        if names:
            _subset(allowed, names)
    final_columns = _columns([rename.get(col, col) for col in selected])
    seen, cleaned = set(), []
    blanks = duplicates = 0
    null_tokens = set(p.get("null_tokens", ()))
    for index, row in enumerate(rows, 2):
        for name, value in row.items():
            if isinstance(value, str):
                if p.get("trim", True):
                    value = value.strip()
                if p.get("collapse_space"):
                    value = re.sub(r"\s+", " ", value)
                row[name] = None if value in null_tokens else value
        if p.get("drop_blank", True) and all(_blank(v) for v in row.values()):
            blanks += 1
            continue
        for name in numeric:
            if _blank(row[name]):
                row[name] = None
            else:
                number = _decimal(row[name])
                if number is None:
                    raise ValueError(f"第 {index} 条记录的指定数值列含无效数字")
                converted = _number(number)
                if Decimal(str(converted)) != number:
                    raise ValueError(f"第 {index} 条记录转成数字会损失精度，请保留文本")
                row[name] = converted
        if keys:
            key = _key(row, keys, p.get("ignore_case", False))
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
        cleaned.append({new: row[old] for old, new in zip(selected, final_columns)})
    return _table_result(ctx, "cleaned", final_columns, cleaned, blank_rows=blanks, duplicates=duplicates)


_STAT_COLUMNS = ["count", "missing", "sum", "mean", "median", "min", "max"]


def _stats(numbers, missing):
    if not numbers:
        return {"count": 0, "missing": missing, "sum": 0, "mean": None, "median": None, "min": None, "max": None}
    values = sorted(numbers)
    size = len(values)
    with localcontext() as decimal_context:
        decimal_context.prec = 320
        total = sum(values)
        median = (values[(size - 1) // 2] + values[size // 2]) / 2
        return {"count": size, "missing": missing, "sum": _number(total), "mean": _number(total / size),
                "median": _number(median), "min": _number(values[0]), "max": _number(values[-1])}


def _profile(p, ctx):
    columns, rows = _table(ctx.file(p["src"]), p)
    duplicates = len(rows) - len({_key(row, columns) for row in rows})
    summaries = {}
    lines = [f"数据质量报告    记录 {len(rows)}    列数 {len(columns)}    完全重复 {duplicates}", ""]
    for name in columns:
        values = [row[name] for row in rows if not _blank(row[name])]
        missing = len(rows) - len(values)
        distinct = len({_key_value(v) for v in values})
        numbers = [n for value in values if (n := _decimal(value)) is not None]
        summary = {"count": len(values), "missing": missing, "distinct": distinct,
                   "missing_ratio": (missing / len(rows)) if rows else None, "numeric_count": len(numbers)}
        lines.append(f"{name}    非空 {len(values)}    缺失 {missing}    不同值 {distinct}    可解析为数字 {len(numbers)}")
        if values and len(numbers) == len(values):
            summary.update(_stats(numbers, missing))
            lines.append(f"    最小值 {summary['min']}    中位数 {summary['median']}    "
                         f"平均值 {summary['mean']}    最大值 {summary['max']}")
        summaries[name] = summary
    data = {"rows": len(rows), "duplicates": duplicates, "columns": summaries}
    return {"data": _save(ctx, "profile.json", _json_bytes(data)),
            "report": _save(ctx, "profile.txt", ("\n".join(lines) + "\n").encode("utf-8")),
            "rows": len(rows), "columns": columns, "duplicates": duplicates}


def _summaries(columns, rows, groups, value):
    _subset(columns, [*groups, value])
    output_columns = _columns(groups + _STAT_COLUMNS)
    buckets = defaultdict(list)
    if not groups:
        buckets[()] = []
    for row in rows:
        buckets[_key(row, groups)].append(row)
    result = []
    for records in buckets.values():
        numbers = []
        for record in records:
            if _blank(record[value]):
                continue
            number = _decimal(record[value])
            if number is None:
                raise ValueError("汇总列存在非空且无法解析的数字，请先清洗数据")
            numbers.append(number)
        result.append({**{k: records[0][k] for k in groups}, **_stats(numbers, len(records) - len(numbers))})
    return output_columns, result


def _aggregate(p, ctx):
    columns, rows = _table(ctx.file(p["src"]), p)
    output_columns, result = _summaries(columns, rows, p.get("group_by", []), p["value"])
    return _table_result(ctx, "summary", output_columns, result)


def _short_label(value, limit):
    text = " ".join(str(value).split()) if not _blank(value) else "（空）"
    if _width(text) <= limit:
        return text
    # Retain the full value in the JSON summary and workbook.
    short = ""
    for char in text:
        if _width(short + char) >= limit:
            break
        short += char
    return short + "…"


def _report(p, ctx):
    columns, rows = _table(ctx.file(p["src"]), p)
    key, measure, title, top = p["group_by"], p["value"], p["title"], p.get("top", 6)
    if not _valid_text(title, 36).strip() or re.search(r"[\r\n\t]", title):
        raise ValueError("报告标题须为非空单行文本")
    fields, summaries = _summaries(columns, rows, [key], measure)
    total = _summaries(columns, rows, [], measure)[1][0]
    if not total["count"] or not 1 <= top <= 6:
        raise ValueError("报告至少需要一条有效数值，top 须为 1 至 6")
    summaries.sort(key=lambda r: (not r["count"], -r["sum"]))
    highlights = [r for r in summaries if r["count"]][:top]

    def number(value):
        return str(value) if len(str(value)) <= 13 else format(value, ".6g")

    display = [["分组", "有效条数", "合计", "均值"]]
    for row in highlights:
        display.append([_short_label(row[key], 18), str(row["count"]), number(row["sum"]), number(row["mean"])])
    brief = [
        f"合计 {number(total['sum'])}，有效记录 {total['count']} 条",
        f"均值 {number(total['mean'])}，中位数 {number(total['median'])}",
        f"明细 {len(rows)} 条，分组 {len(summaries)} 个，缺失值 {total['missing']} 条",
    ]
    caption = f"按{_short_label(key, 28)}汇总{_short_label(measure, 28)}"
    ranking = f"合计排名前 {len(highlights)} 组"
    explanation = ("统计仅计入有效数值，缺失值单独列出。排名相同的组按首次出现的顺序排列。"
                   "完整组名和其余分组请查阅工作簿。")
    sheet_labels = ["分组", "有效条数", "缺失条数", "合计", "均值", "中位数", "最小值", "最大值"]
    full_rows = [dict(zip(sheet_labels, [s[col] for col in fields])) for s in summaries]
    chart_rows = [{"分组": row[0], "合计": item["sum"]} for row, item in zip(display[1:], highlights)]
    workbook, _ = _workbook([
        {"name": "分组汇总", "columns": sheet_labels, "records": full_rows},
        {"name": "重点分组", "columns": ["分组", "合计"], "records": chart_rows,
         "chart": {"category": "分组", "value": "合计", "title": caption}},
    ])
    document = _word_create({"title": title, "subtitle": caption, "sections": [
        {"heading": "整体情况", "bullets": brief},
        {"heading": ranking, "table": display},
        {"heading": "统计口径", "paragraphs": [explanation]},
    ]}, ctx)
    deck = _slides_create({"title": title, "subtitle": caption, "slides": [
        {"title": "整体情况", "bullets": brief},
        {"title": ranking, "table": display, "notes": explanation},
    ]}, ctx)
    data = {"columns": fields, "records": summaries, "total": total, "group_by": key, "value": measure}
    return {"data": _save(ctx, "summary.json", _json_bytes(data)),
            "workbook": _save(ctx, "summary.xlsx", workbook), "document": document["document"],
            "presentation": deck["presentation"], "rows": len(rows), "groups": len(summaries),
            "shown": len(highlights), "missing": total["missing"]}


def _join(p, ctx):
    def read(side):
        return _table(ctx.file(p[side]), {"sheet": p.get(side + "_sheet"),
                                          "encoding": p.get("encoding", "utf-8-sig")})

    left_cols, left = read("left")
    right_cols, right = read("right")
    keys = _subset(left_cols, p["keys"])
    _subset(right_cols, keys)
    how = p.get("how", "left")
    added = {c: (c + "_right" if c in left_cols else c) for c in right_cols if c not in keys}
    columns = _columns([*left_cols, *added.values()])

    def match_key(row):
        return None if any(_blank(row[k]) for k in keys) else _key(row, keys)

    index = defaultdict(list)
    for i, row in enumerate(right):
        key = match_key(row)
        if key is not None:
            if index[key] and not p.get("allow_many"):
                raise ValueError("右表存在重复键。如需多对多展开，请显式设置 allow_many=true")
            index[key].append(i)
    matched_right, result = set(), []
    matched_left = 0

    def append(left_row, right_row):
        _check_shape(len(result) + 1, len(columns))
        result.append({**{c: left_row.get(c) for c in left_cols},
                       **{name: right_row.get(c) for c, name in added.items()}})

    for row in left:
        matches = index.get(match_key(row), ())
        if matches:
            matched_left += 1
            matched_right.update(matches)
            for i in matches:
                append(row, right[i])
        elif how != "inner":
            append(row, {})
    if how == "full":
        for i, row in enumerate(right):
            if i not in matched_right:
                append({k: row[k] for k in keys}, row)
    return _table_result(ctx, "joined", columns, result, matched_left=matched_left,
                         left_only=len(left) - matched_left, right_only=len(right) - len(matched_right))


class _OutputBuffer(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > 32 * _MIB:
            raise ValueError("生成文件超出 32 MiB，请缩小页码范围")
        return super().write(data)


def _pdf_graph(root):
    """Check reachable PDF dictionaries without unpacking attached files or raster images."""
    from pypdf.generic import IndirectObject, StreamObject
    queue, seen, remaining = [root], set(), 150000
    blocked_keys = {"/EmbeddedFiles", "/EF", "/AF", "/JS", "/JavaScript", "/AA", "/XFA", "/RichMediaContent"}
    blocked_types = {"/EmbeddedFile", "/Filespec", "/RichMedia", "/FileAttachment", "/Movie", "/Sound", "/3D"}
    blocked_actions = {"/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/GoToR", "/GoToE", "/Rendition"}

    def is_blocked(entry, names):
        if isinstance(entry, IndirectObject):
            entry = entry.get_object()
        return isinstance(entry, str) and entry in names

    while queue:
        item = queue.pop()
        if isinstance(item, IndirectObject):
            item = item.get_object()
        if not isinstance(item, (dict, list)) or id(item) in seen:
            continue
        seen.add(id(item))
        remaining -= 1 + len(item)
        if remaining < 0:
            raise ValueError("PDF 对象图过大")
        if isinstance(item, dict):
            if (blocked_keys.intersection(item) or is_blocked(item.get("/Type"), blocked_types)
                    or is_blocked(item.get("/Subtype"), blocked_types) or is_blocked(item.get("/S"), blocked_actions)
                    or isinstance(item, StreamObject) and "/F" in item):
                raise ValueError("PDF 包含附件、脚本、外部动作或不支持的交互内容")
            queue.extend(item.values())
        else:
            queue.extend(item)


def _reader(path):
    from pypdf import PdfReader
    raw = _read(path, (".pdf",))
    if not raw.startswith(b"%PDF-"):
        raise ValueError("输入缺少 PDF 标头")
    reader = PdfReader(BytesIO(raw), strict=True, root_object_recovery_limit=1000,
                       xref_stream_maximum_entries=50000, xref_rebuild_maximum_entries=50000)
    if reader.is_encrypted:
        raise ValueError("请提供未加密的 PDF")
    _pdf_graph(reader.root_object)
    if not 1 <= len(reader.pages) <= 300:
        raise ValueError("PDF 须有 1 至 300 页")
    return reader


def _page_numbers(selection, count):
    if selection is None:
        return list(range(1, count + 1))
    numbers = []
    for part in selection.split(","):
        match = re.fullmatch(r"\s*([0-9]{1,3})(?:\s*-\s*([0-9]{1,3}))?\s*", part)
        if not match:
            raise ValueError("选页格式示例为 1,3-5,2")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= count or not 1 <= last <= count:
            raise ValueError(f"页码必须在 1 至 {count} 之间")
        step = 1 if last >= first else -1
        numbers.extend(range(first, last + step, step))
        if len(numbers) > 300:
            raise ValueError("单次最多选择 300 页")
    return numbers


def _pdf_extract(p, ctx):
    reader = _reader(ctx.file(p["src"]))
    total_pages = len(reader.pages)
    cache, data, text, empty = {}, [], [], []
    size = decoded = 0
    for number in _page_numbers(p.get("pages"), total_pages):
        if number not in cache:
            page = reader.pages[number - 1]
            contents = page.get_contents()
            if contents is not None:
                decoded += len(contents.get_data())
                if decoded > 24 * _MIB:
                    raise ValueError("解码后的页面内容超过 24 MiB，请减少选页")
            content = (page.extract_text() or "").strip()
            unit = float(page.user_unit)
            width, height = float(page.mediabox.width) * unit, float(page.mediabox.height) * unit
            if not (0 < width < 1e7 and 0 < height < 1e7):
                raise ValueError("PDF 页面尺寸无效")
            cache[number] = {"number": number, "width_pt": round(width, 3), "height_pt": round(height, 3),
                             "rotation": int(page.rotation) % 360, "text": content}
        entry = cache[number]
        size += len(entry["text"])
        if size > _CHARS:
            raise ValueError("PDF 提取文本过长，请减少选页")
        data.append(entry)
        if not entry["text"]:
            empty.append(number)
        text.append(f"[{number}]\n{entry['text']}")
    return _extracted(ctx, "pdf", {"pages": data, "total_pages": total_pages}, "\n\n".join(text),
                      pages=len(data), total_pages=total_pages, pages_without_text=empty)


def _pdf_bytes(pages):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for page, rotate in pages:
        if rotate not in (0, 90, 180, 270):
            raise ValueError("旋转角度须为 0、90、180 或 270")
        copy = writer.add_page(page, excluded_keys=("/Annots", "/AA", "/Metadata", "/B", "/PieceInfo", "/PresSteps"))
        if rotate:
            copy.rotate(rotate)
    buf = _OutputBuffer()
    writer.write(buf)
    return buf.getvalue()


def _pdf_compose(p, ctx):
    readers, pages, total = {}, [], 0
    for part in p["parts"]:
        path = ctx.file(part["src"])
        if path not in readers:
            total += path.stat().st_size
            if total > 32 * _MIB:
                raise ValueError("合并的 PDF 输入合计超过 32 MiB")
            readers[path] = _reader(path)
        reader = readers[path]
        for number in _page_numbers(part.get("pages"), len(reader.pages)):
            pages.append((reader.pages[number - 1], part.get("rotate", 0)))
            if len(pages) > 300:
                raise ValueError("单次最多合并 300 页")
    if not pages:
        raise ValueError("请选择至少一页")
    return {"pdf": _save(ctx, "composed.pdf", _pdf_bytes(pages)), "pages": len(pages)}


def _pdf_split(p, ctx):
    reader = _reader(ctx.file(p["src"]))
    size, total = p.get("pages_per_file", 1), len(reader.pages)
    if not 1 <= size <= 300:
        raise ValueError("每份须包含 1 至 300 页")
    output = _OutputBuffer()
    with ZipFile(output, "w", ZIP_STORED) as archive:
        for index, first in enumerate(range(0, total, size), 1):
            chunk = ((reader.pages[n], 0) for n in range(first, min(first + size, total)))
            archive.writestr(f"part_{index:03d}.pdf", _pdf_bytes(chunk))
    return {"archive": _save(ctx, "split.zip", output.getvalue()),
            "parts": (total + size - 1) // size, "pages": total}


_OPERATIONS = {
    "word.create": _word_create, "word.extract": _word_extract, "office.fill": _fill,
    "slides.create": _slides_create, "slides.extract": _slides_extract,
    "excel.create": _excel_create, "excel.extract": _excel_extract,
    "table.convert": _convert, "table.clean": _clean, "table.join": _join,
    "table.profile": _profile, "table.aggregate": _aggregate, "table.report": _report,
    "pdf.extract": _pdf_extract, "pdf.compose": _pdf_compose, "pdf.split": _pdf_split,
}


def run(op: str, p: dict, ctx) -> dict:
    if op not in _OPERATIONS:
        raise ValueError("未知办公操作")
    handler = _OPERATIONS[op]
    if not op.startswith("pdf."):
        return handler(p, ctx)
    from pypdf import apply_configuration
    from pypdf.errors import PyPdfError
    # Scope the limits to this invocation. Never use an external image decoder.
    with apply_configuration(
        disable_legacy_handling=True, jbig2dec_binary=None,
        maximum_declared_stream_length=16 * _MIB, array_based_stream_maximum_output_length=8 * _MIB,
        lzw_maximum_output_length=8 * _MIB, run_length_maximum_output_length=8 * _MIB,
        zlib_maximum_output_length=8 * _MIB, zlib_maximum_recovery_input_length=_MIB,
        brotli_maximum_output_length=8 * _MIB, image_maximum_buffer_size=8 * _MIB,
        stream_decoding_work_maximum_length=16 * _MIB, stream_parsing_work_maximum_count=250000,
        stream_filters_maximum_length=6, page_tree_maximum_entries=1000, page_tree_maximum_depth=40,
        page_tree_maximum_page_entries=50000, xform_maximum_invocations_per_extraction=250,
    ):
        try:
            return handler(p, ctx)
        except (PyPdfError, RecursionError, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("PDF 损坏、含有不支持的结构或达到解析限制") from exc
