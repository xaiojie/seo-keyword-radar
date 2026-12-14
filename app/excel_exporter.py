from __future__ import annotations

import io
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

NAVY = "1B365D"
BLUE_SUB = "2C5282"
ICE_BLUE = "EBF3FA"
LIGHT_GRAY = "F7FAFC"
BORDER_GRAY = "D9E2EC"
WHITE = "FFFFFF"

FILL_RED = PatternFill("solid", fgColor="FDE8E8")
FONT_RED = Font(name="PingFang SC", size=10, bold=True, color="9B1C1C")
FILL_AMBER = PatternFill("solid", fgColor="FEF3C7")
FONT_AMBER = Font(name="PingFang SC", size=10, bold=True, color="92400E")
FILL_GREEN = PatternFill("solid", fgColor="DEF7EC")
FONT_GREEN = Font(name="PingFang SC", size=10, bold=True, color="03543F")
FILL_OWN = PatternFill("solid", fgColor="E1EFFE")
FONT_OWN = Font(name="PingFang SC", size=10, bold=True, color="1E429F")

FILL_HEADER = PatternFill("solid", fgColor=NAVY)
FONT_HEADER = Font(name="PingFang SC", size=10, bold=True, color=WHITE)
FILL_SECTION = PatternFill("solid", fgColor=BLUE_SUB)
FONT_SECTION = Font(name="PingFang SC", size=11, bold=True, color=WHITE)
FILL_TITLE = PatternFill("solid", fgColor="0F2544")
FONT_TITLE = Font(name="PingFang SC", size=14, bold=True, color=WHITE)
FILL_ZEBRA = PatternFill("solid", fgColor=LIGHT_GRAY)
FONT_BODY = Font(name="PingFang SC", size=10, color="1F2937")
FONT_BOLD = Font(name="PingFang SC", size=10, bold=True, color="111827")

THIN = Side(style="thin", color=BORDER_GRAY)
BORDER_ALL = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _style_header(ws, row_idx: int, col_count: int) -> None:
    ws.row_dimensions[row_idx].height = 25
    for c in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = FILL_HEADER
        cell.font = FONT_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_ALL


def _style_section(ws, row_idx: int, col_count: int, text: str) -> None:
    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=col_count)
    cell = ws.cell(row=row_idx, column=1, value=text)
    cell.fill = FILL_SECTION
    cell.font = FONT_SECTION
    cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[row_idx].height = 24
    for c in range(1, col_count + 1):
        ws.cell(row=row_idx, column=c).border = BORDER_ALL


def _write_kw_sheet(wb: Workbook, sheet_name: str, rows: List[Dict[str, Any]]) -> None:
    ws = wb.create_sheet(title=sheet_name)
    headers = [
        ("序号", None, 7),
        ("关键词", "keyword", 32),
        ("语言", "lang", 7),
        ("综合热度分", "heat_score", 12),
        ("覆盖引擎数", "engines_count", 11),
        ("命中词根数", "seeds_count", 11),
        ("总出现次数", "hits", 11),
        ("最高下拉排名", "best_rank", 12),
        ("平均排名", "avg_rank", 10),
        ("来源引擎", "engines", 28),
        ("核心搜索意图", "primary_intent", 18),
        ("自有站覆盖状态", "coverage_status", 16),
        ("竞品TDK命中数", "comp_tdk_hits", 14),
        ("竞品正文命中数", "comp_body_hits", 14),
        ("SEO优化优先级", "priority", 16),
        ("全意图标签", "all_intents", 28),
        ("触发种子示例", "sample_seeds", 30),
    ]
    ws.append([h[0] for h in headers])
    _style_header(ws, 1, len(headers))

    for idx, r in enumerate(rows, start=1):
        vals = [idx] + [r.get(h[1], "") for h in headers[1:]]
        ws.append(vals)
        er = idx + 1
        ws.row_dimensions[er].height = 20
        is_zebra = idx % 2 == 0
        for c, (label, _, _) in enumerate(headers, 1):
            cell = ws.cell(row=er, column=c)
            cell.border = BORDER_ALL
            cell.font = FONT_BODY
            if is_zebra:
                cell.fill = FILL_ZEBRA
            if label in ("序号", "语言", "综合热度分", "覆盖引擎数", "命中词根数", "总出现次数", "最高下拉排名", "平均排名", "自有站覆盖状态", "竞品TDK命中数", "竞品正文命中数", "SEO优化优先级"):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")
            if label == "关键词":
                cell.font = FONT_BOLD
            elif label == "综合热度分":
                cell.number_format = "0.0"
                cell.font = FONT_BOLD
            elif label == "平均排名":
                cell.number_format = "0.00"
            elif label == "自有站覆盖状态":
                sv = str(cell.value)
                if "缺失" in sv:
                    cell.fill = FILL_RED
                    cell.font = FONT_RED
                elif "正文" in sv:
                    cell.fill = FILL_AMBER
                    cell.font = FONT_AMBER
                else:
                    cell.fill = FILL_GREEN
                    cell.font = FONT_GREEN
            elif label == "SEO优化优先级":
                sv = str(cell.value)
                if sv.startswith("P0"):
                    cell.fill = FILL_RED
                    cell.font = FONT_RED
                elif sv.startswith("P1"):
                    cell.fill = FILL_AMBER
                    cell.font = FONT_AMBER
                elif sv.startswith("已覆盖"):
                    cell.fill = FILL_GREEN
                    cell.font = FONT_GREEN

    for c, (_, _, w) in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, len(rows) + 1)}"


def _write_audit_sheet(wb: Workbook, audits: List[Dict[str, Any]]) -> None:
    ws = wb.create_sheet(title="竞品SEO对比审计")
    headers = [
        ("站点名称", "name", 24),
        ("来源", "source", 12),
        ("URL", "url", 38),
        ("HTTP状态", "http_status", 12),
        ("技术SEO分", "tech_score", 11),
        ("Title", "title", 38),
        ("Title长度", "title_len", 10),
        ("Meta Keywords", "meta_keywords", 40),
        ("Meta Description", "meta_description", 44),
        ("Desc长度", "desc_len", 10),
        ("H1", "h1", 32),
        ("H2列表(前8)", "h2_list", 42),
        ("Canonical", "canonical", 30),
        ("Hreflang数", "hreflang_count", 11),
        ("结构化数据Schema", "schemas", 32),
        ("正文字符数", "body_len", 12),
    ]
    ws.append([h[0] for h in headers])
    _style_header(ws, 1, len(headers))

    for idx, a in enumerate(audits, start=1):
        vals = [a.get(h[1], "") for h in headers]
        ws.append(vals)
        er = idx + 1
        ws.row_dimensions[er].height = 40
        is_own = bool(a.get("is_own"))
        for c, (label, _, _) in enumerate(headers, 1):
            cell = ws.cell(row=er, column=c)
            cell.border = BORDER_ALL
            cell.font = FONT_OWN if is_own else FONT_BODY
            if is_own:
                cell.fill = FILL_OWN
            elif idx % 2 == 0:
                cell.fill = FILL_ZEBRA
            if label in ("来源", "HTTP状态", "技术SEO分", "Title长度", "Desc长度", "Hreflang数", "正文字符数"):
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            if label == "正文字符数":
                cell.number_format = "#,##0"
            elif label == "HTTP状态" and not is_own:
                if str(cell.value) == "200":
                    cell.fill = FILL_GREEN
                    cell.font = FONT_GREEN
                else:
                    cell.fill = FILL_RED
                    cell.font = FONT_RED

    for c, (_, _, w) in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, len(audits) + 1)}"


def build_task_excel_bytes(
    task: Dict[str, Any],
    keywords: List[Dict[str, Any]],
    audits: List[Dict[str, Any]],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "总览与优化建议"

    summary = task.get("summary") or {}
    advice = task.get("advice") or {}
    tdk = advice.get("tdk_rewrite") or {}

    ws.merge_cells("A1:F1")
    ws["A1"].value = f"SEO 关键词全网爬取与对比分析报告 — {task.get('name', '')}"
    ws["A1"].fill = FILL_TITLE
    ws["A1"].font = FONT_TITLE
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 32

    ws.merge_cells("A2:F2")
    ws["A2"].value = (
        f"目标页面：{task.get('target_url', '')}  |  核心词：{', '.join(task.get('core_keywords', []))}  |  "
        f"完成时间：{task.get('completed_at') or task.get('created_at', '')}"
    )
    ws["A2"].fill = PatternFill("solid", fgColor=ICE_BLUE)
    ws["A2"].font = Font(name="PingFang SC", size=9.5, italic=True, color=BLUE_SUB)
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 22

    kw_end = max(2, len(keywords) + 1)
    top50_end = min(51, kw_end)
    top50_denom = max(1, top50_end - 1)

    row = 4
    _style_section(ws, row, 6, "一、 核心指标与覆盖率看板（动态公式联动全量词库）")
    row += 1
    for c, h in enumerate(["核心指标", "当前实测值", "行业参考标准", "说明 / 诊断", "优化状态", "数据联动"], 1):
        ws.cell(row=row, column=c, value=h)
    _style_header(ws, row, 6)

    kpis = [
        ("全网采集有效词总量", f"=COUNTA('全量词库'!B2:B{kw_end})", "≥ 300 词", "多搜索引擎去重过滤后词库", "基准词池", "公式自动统计"),
        ("中文 / 英文词数分布", f"=COUNTIF('全量词库'!C2:C{kw_end},\"zh\")", "按目标市场", f"英文词数：{summary.get('en_keywords', 0)} 词", "语言结构", "动态统计"),
        ("Top 50 高热词覆盖率", f"=COUNTIF('全量词库'!L2:L{top50_end},\"*覆盖*\")/{top50_denom}", "≥ 35% ~ 50%", "核心高热词在自有页 TDK/正文中的覆盖比例", "P0 关注", "0.0%"),
        ("TDK / 标题精确覆盖词数", f"=COUNTIF('全量词库'!L2:L{kw_end},\"TDK*\")", "≥ 20 词", "在 Title/Keywords/Description/H1-H3 命中的词数", "核心权重位", "动态统计"),
        ("P0 高优缺失词数 (热度≥45)", f"=COUNTIF('全量词库'!O2:O{kw_end},\"P0*\")", "越少越好", "高搜索热度但当前页面完全缺失的核心词", "P0 紧急", "详见P0缺口表"),
        ("自有页技术 SEO 得分", "='竞品SEO对比审计'!E2", "≥ 80 / 100", f"Schema：{summary.get('own_schemas') or '无'} | 正文：{summary.get('own_body_len', 0)}字", "技术体检", "联动审计表"),
    ]
    for i, item in enumerate(kpis, 1):
        rn = row + i
        ws.row_dimensions[rn].height = 24
        for c, val in enumerate(item, 1):
            cell = ws.cell(row=rn, column=c, value=val)
            cell.border = BORDER_ALL
            cell.font = FONT_BOLD if c in (1, 2) else FONT_BODY
            if i % 2 == 0:
                cell.fill = FILL_ZEBRA
            cell.alignment = Alignment(horizontal="center" if c in (2, 3, 5, 6) else "left", vertical="center", wrap_text=True)
            if item[5] == "0.0%" and c == 2:
                cell.number_format = "0.0%"
            elif c == 2:
                cell.number_format = "#,##0"
            if c == 5 and "P0" in str(val):
                cell.fill = FILL_RED
                cell.font = FONT_RED

    # Section 2: TDK Rewrite
    row = row + len(kpis) + 2
    _style_section(ws, row, 6, f"二、 TDK & H1 改写建议（生成方式：{advice.get('model', '规则引擎')}）")
    row += 1
    for c, h in enumerate(["优化字段", "当前线上内容", "建议修改后内容", "改写说明与预期收益", "优先级", "操作建议"], 1):
        ws.cell(row=row, column=c, value=h)
    _style_header(ws, row, 6)

    tdk_rows = [
        ("Title", tdk.get("current_title", ""), tdk.get("suggested_title", ""), tdk.get("reasons", ""), "P0 必改", "直接替换 <title>"),
        ("Meta Keywords", tdk.get("current_keywords", ""), tdk.get("suggested_keywords", ""), "补齐高热核心词与同义词", "P0 必改", "替换 meta keywords"),
        ("Meta Description", tdk.get("current_description", ""), tdk.get("suggested_description", ""), "融入高转化修饰词与P0缺口词", "P0 必改", "替换 meta description"),
        ("H1 主标题", tdk.get("current_h1", ""), tdk.get("suggested_h1", ""), "与 Title 形成语义互补，避免重复", "P1 推荐", "更新首屏 <h1>"),
    ]
    for i, item in enumerate(tdk_rows, 1):
        rn = row + i
        ws.row_dimensions[rn].height = 46
        for c, val in enumerate(item, 1):
            cell = ws.cell(row=rn, column=c, value=val)
            cell.border = BORDER_ALL
            cell.font = FONT_BOLD if c in (1, 3) else FONT_BODY
            if i % 2 == 0:
                cell.fill = FILL_ZEBRA
            cell.alignment = Alignment(horizontal="center" if c in (1, 5, 6) else "left", vertical="center", wrap_text=True)
            if c == 5:
                cell.fill = FILL_RED if "P0" in str(val) else FILL_AMBER
                cell.font = FONT_RED if "P0" in str(val) else FONT_AMBER

    # Section 3: Content Plan & FAQ
    content_plan = advice.get("content_plan") or []
    if content_plan:
        row = row + len(tdk_rows) + 2
        _style_section(ws, row, 6, "三、 专题页 / 博客截流内容排期建议")
        row += 1
        for c, h in enumerate(["序号", "建议标题", "目标截流词", "页面类型", "流量机会说明", "状态"], 1):
            ws.cell(row=row, column=c, value=h)
        _style_header(ws, row, 6)
        for i, cp in enumerate(content_plan, 1):
            rn = row + i
            ws.row_dimensions[rn].height = 30
            vals = [i, cp.get("title", ""), cp.get("target_keyword", ""), cp.get("page_type", ""), cp.get("reason", ""), "待排期"]
            for c, val in enumerate(vals, 1):
                cell = ws.cell(row=rn, column=c, value=val)
                cell.border = BORDER_ALL
                cell.font = FONT_BOLD if c in (2, 3) else FONT_BODY
                cell.alignment = Alignment(horizontal="center" if c in (1, 4, 6) else "left", vertical="center", wrap_text=True)

    widths = [22, 34, 42, 34, 14, 18]
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A3"

    p0_gaps = [k for k in keywords if k["coverage_status"] == "完全缺失(Gap)"][:150]
    _write_kw_sheet(wb, "P0核心缺口", p0_gaps)
    _write_kw_sheet(wb, "全量词库", keywords)
    _write_audit_sheet(wb, audits)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
