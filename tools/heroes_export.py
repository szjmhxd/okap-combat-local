#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 data/heroes.json 生成 docs/heroes.md 与 docs/heroes.xlsx。

纯标准库（json / zipfile / xml），不依赖 openpyxl —— 本机 pip 无外网源时常年装不上。

用法：
    python tools/heroes_export.py            # 生成到 docs/
    python tools/heroes_export.py --check    # 只校验 json，不写文件

改了 data/heroes.json 就跑一次，别手改 docs/heroes.md 和 xlsx（会被覆盖）。
"""

import json
import math
import os
import sys
import zipfile
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "heroes.json")
MD_OUT = os.path.join(ROOT, "docs", "heroes.md")
XLSX_OUT = os.path.join(ROOT, "docs", "heroes.xlsx")

SLOT_ORDER = ["普通攻击", "星鸣技", "星决技", "星携技", "星赐"]
SLOT_SHORT = {"普通攻击": "普攻", "星鸣技": "星鸣技", "星决技": "星决技",
              "星携技": "星携技", "星赐": "星赐"}


# ---------------------------------------------------------------- helpers
def load():
    with open(SRC, encoding="utf-8") as f:
        return json.load(f)


def stars(h):
    return "★" * h["star"]


def elems(h):
    return " / ".join(h["elements"])


def tag_names(h):
    return [t["name"] for t in h["tags"]]


def slot_map(h):
    m = {}
    for s in h["skills"]:
        m[SLOT_SHORT.get(s["slot"], s["slot"])] = s["name"]
    return m


def md_cell(text):
    """Markdown 表格单元格：转义竖线、换行压成 <br>。"""
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def sort_skills(skills):
    idx = {s: i for i, s in enumerate(SLOT_ORDER)}
    return sorted(skills, key=lambda s: idx.get(s["slot"], 99))


# ---------------------------------------------------------------- markdown
def build_md(data):
    heroes = data["heroes"]
    src = data["source"]
    gloss = data["tag_glossary"]
    n5 = sum(1 for h in heroes if h["star"] == 5)
    nskill = sum(len(h["skills"]) for h in heroes)

    counts = {}
    for h in heroes:
        for t in tag_names(h):
            counts[t] = counts.get(t, 0) + 1

    L = []
    L.append("# 角色一览 · 战斗定位与技能")
    L.append("")
    L.append("> 数据来源：[biligame AP wiki · 角色一览](%s) 及各角色详情页。" % src["index_url"])
    L.append("> ")
    L.append("> 首抓 %s，%s 复查角色一览仍为 %d 人。" % (src["fetched_at"], src["verified_at"], len(heroes)))
    L.append("> ")
    L.append("> **本文件由 `tools/heroes_export.py` 从 [`data/heroes.json`](../data/heroes.json) 生成，"
             "改数据请改 json 后重跑脚本，不要手改这里。**")
    L.append("> ")
    L.append("> 表格版（3 个 sheet，含筛选与超链接）：[`docs/heroes.xlsx`](heroes.xlsx)")
    L.append("")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    L.append("| 角色数 | %d（5 星 %d / 4 星 %d） |" % (len(heroes), n5, len(heroes) - n5))
    L.append("| 技能条目 | %d |" % nskill)
    L.append("| 战斗定位标签 | %d 种 |" % len(counts))
    L.append("| 快照日期 | %s |" % src["fetched_at"])
    L.append("")
    L.append("**分类** 是角色一览页上的定位大类（赋予 / 爆发 / 猛攻 / 增幅 / 破坏），"
             "**战斗定位** 是角色页「战斗定位」栏的标签，两者不是一回事，别混用。")
    L.append("")

    # ---- 总表
    L.append("## 一、角色总表")
    L.append("")
    L.append("| # | 角色 | 星级 | 属性 | 分类 | 阵营 | 种族 | 战斗定位 | 五技能 |")
    L.append("| ---: | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, h in enumerate(heroes, 1):
        sm = slot_map(h)
        skills = "　".join("%s·%s" % (k, sm[k]) for k in ["普攻", "星鸣技", "星决技", "星携技", "星赐"] if sm.get(k))
        L.append("| %d | [%s](%s) | %s | %s | %s | %s | %s | %s | %s |" % (
            i, h["name"], h["url"], stars(h), elems(h), h["category"],
            " / ".join(h["factions"]) or "无阵营", h["race"],
            " / ".join(tag_names(h)) or "**未填写**", skills))
    L.append("")

    # ---- 定位速查
    L.append("## 二、按战斗定位速查")
    L.append("")
    L.append("| 战斗定位 | 角色数 | 角色 |")
    L.append("| --- | ---: | --- |")
    for tag, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        who = [h["name"] for h in heroes if tag in tag_names(h)]
        L.append("| %s | %d | %s |" % (tag, c, "、".join(who)))
    L.append("")
    L.append("### 标签释义")
    L.append("")
    L.append("| 战斗定位 | 官方说明 |")
    L.append("| --- | --- |")
    for tag, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        L.append("| %s | %s |" % (tag, md_cell(gloss.get(tag, "—"))))
    L.append("")

    # ---- 技能详情
    L.append("## 三、技能详情")
    L.append("")
    L.append("技能数值为**页面默认展示的 Lv.1 值**（wiki 的等级滑块是前端 JS 换数，"
             "静态抓取拿不到 Lv.12 一栏）。需要满级数值请回原页切等级。")
    L.append("")
    for h in heroes:
        summary = "%s · %s · %s · %s · %s" % (
            h["name"], stars(h), elems(h), h["category"], h["race"])
        L.append("<details>")
        L.append("<summary><b>%s</b></summary>" % summary)
        L.append("")
        if h["note"]:
            L.append("> ⚠️ %s" % h["note"])
            L.append("")
        L.append("| 类型 | 技能名 | 消耗 / 冷却 | 描述 |")
        L.append("| --- | --- | --- | --- |")
        for s in sort_skills(h["skills"]):
            L.append("| %s | %s | %s | %s |" % (
                s["slot"], s["name"], s["cost"] or "—", md_cell(s["desc"])))
        L.append("")
        L.append("</details>")
        L.append("")

    # ---- 口径
    L.append("## 四、口径与已知缺漏")
    L.append("")
    L.append("- **技能描述**取自角色页「技能」分栏的静态 HTML，保留原文换行（表格里压成 `<br>`）。")
    L.append("- **消耗 / 冷却** 只对星鸣技（冷却）与星决技（能量消耗）有值，普攻 / 星携技 / 星赐为空。")
    L.append("- **洛卿、源千代** 两页的「战斗定位」标签框是空的（连生命/等级都显示 0，属 wiki 未填条目）："
             "洛卿采用用户提供的页面内容，源千代记作未填写；两者的第 5 技能名仍是占位「被动技能1」。")
    L.append("- wiki 有反爬：直连会拿到约 7.3KB 的空校验页，需带 Chrome UA + 来源页 Referer + 请求间隔 4~5 秒。")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- xlsx
def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _wlen(s):
    return sum(2 if ord(ch) > 127 else 1 for ch in str(s))


def _cell(r, c, val, st):
    ref = "%s%d" % (_col(c), r)
    if isinstance(val, (int, float)):
        return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, st, val)
    v = escape(str(val)).replace("\n", "&#10;")
    return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, st, v)


def _sheet(headers, rows, widths, center_cols, link_cols=(), bold_col=None, star_col=None,
           note_col=None, title=""):
    dim = "A1:%s%d" % (_col(len(headers)), len(rows) + 1)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
           '<dimension ref="%s"/>' % dim,
           '<sheetViews><sheetView workbookViewId="0">'
           '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>',
           '<sheetFormatPr defaultRowHeight="15"/>',
           "<cols>" + "".join('<col min="%d" max="%d" width="%s" customWidth="1"/>' % (i, i, w)
                              for i, w in enumerate(widths, 1)) + "</cols>",
           "<sheetData>",
           '<row r="1" ht="32" customHeight="1">' +
           "".join(_cell(1, i, h, 1) for i, h in enumerate(headers, 1)) + "</row>"]
    for ri, rv in enumerate(rows, 2):
        lines = max([math.ceil(_wlen(v) / max(4.0, widths[i] - 1.5))
                     for i, v in enumerate(rv) if isinstance(v, str)] + [1])
        ht = max(28, min(160, lines * 14.5 + 8))
        cells = []
        for ci, v in enumerate(rv, 1):
            st = 3 if ci in center_cols else 2
            if bold_col and ci == bold_col and v:
                st = 5 if ci in center_cols else 4
            if star_col and ci == star_col and v == 5:
                st = 7
            if ci in link_cols and v:
                st = 6
            if note_col and ci == note_col and v:
                st = 8
            cells.append(_cell(ri, ci, v, st))
        out.append('<row r="%d" ht="%d" customHeight="1">%s</row>' % (ri, round(ht), "".join(cells)))
    out.append("</sheetData>")
    out.append('<autoFilter ref="%s"/>' % dim)
    out.append("</worksheet>")
    return "".join(out)


_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="7">'
    '<font><sz val="10"/><color theme="1"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><b/><sz val="10.5"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><b/><sz val="10"/><color theme="1"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><b/><sz val="10"/><color rgb="FFC06A1B"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><u/><sz val="9"/><color rgb="FF2F6FBF"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><sz val="9"/><color rgb="FF7A8794"/><name val="微软雅黑"/><charset val="134"/></font>'
    '<font><b/><sz val="10"/><color rgb="FFB03030"/><name val="微软雅黑"/><charset val="134"/></font>'
    '</fonts>'
    '<fills count="3">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FF2F4A6B"/><bgColor indexed="64"/></patternFill></fill>'
    '</fills>'
    '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
    '<border><left style="thin"><color rgb="FFD6DEE8"/></left><right style="thin"><color rgb="FFD6DEE8"/></right>'
    '<top style="thin"><color rgb="FFD6DEE8"/></top><bottom style="thin"><color rgb="FFD6DEE8"/></bottom>'
    '<diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="9">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="4" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="5" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '<dxfs count="0"/><tableStyles count="0" defaultTableStyle="TableStyleMedium2" '
    'defaultPivotStyle="PivotStyleLight16"/></styleSheet>'
)


def write_xlsx(data, path):
    heroes = data["heroes"]
    gloss = data["tag_glossary"]

    s1 = [["序号", "角色", "星级", "属性", "分类", "阵营", "种族", "战斗定位（标签）",
           "定位说明", "技能数", "普通攻击", "星鸣技", "星决技", "星携技", "星赐", "页面链接", "备注"]]
    s2 = [["角色", "星级", "技能类型", "技能名称", "消耗 / 冷却", "技能描述"]]
    for i, h in enumerate(heroes, 1):
        sm = slot_map(h)
        s1.append([i, h["name"], h["star"], elems(h), h["category"],
                   " / ".join(h["factions"]) or "无阵营", h["race"],
                   " / ".join(tag_names(h)) or "未填写",
                   "　".join("【%s】%s" % (t["name"], t["desc"]) for t in h["tags"]) or "—",
                   len(h["skills"]),
                   sm.get("普攻", ""), sm.get("星鸣技", ""), sm.get("星决技", ""),
                   sm.get("星携技", ""), sm.get("星赐", ""), h["url"], h["note"]])
        for s in sort_skills(h["skills"]):
            s2.append([h["name"], h["star"], s["slot"], s["name"], s["cost"] or "—", s["desc"]])

    counts = {}
    for h in heroes:
        for t in tag_names(h):
            counts[t] = counts.get(t, 0) + 1
    s3 = [["战斗定位", "官方说明", "角色数", "角色"]]
    for tag, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        s3.append([tag, gloss.get(tag, "—"), c, "、".join(h["name"] for h in heroes if tag in tag_names(h))])

    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          '<workbookPr/><bookViews><workbookView activeTab="0"/></bookViews><sheets>'
          '<sheet name="角色总表" sheetId="1" r:id="rId1"/>'
          '<sheet name="技能明细" sheetId="2" r:id="rId2"/>'
          '<sheet name="定位速查" sheetId="3" r:id="rId3"/>'
          '</sheets></workbook>')
    wbr = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
           '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
           '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
           '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet3.xml"/>'
           '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
           '</Relationships>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
          '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
          '<Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '</Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                 '</Relationships>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>角色战斗定位与技能总表</dc:title>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">2026-12-04T01:00:00Z</dcterms:created>'
            '</cp:coreProperties>')

    if os.path.exists(path):
        os.remove(path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wbr)
        z.writestr("xl/styles.xml", _STYLES)
        z.writestr("xl/worksheets/sheet1.xml",
                   _sheet(s1[0], s1[1:], [6, 11, 6, 10, 7, 20, 11, 25, 42, 7, 15, 15, 15, 15, 15, 30, 40],
                          {1, 3, 4, 5, 10}, link_cols={16}, bold_col=2, star_col=3, note_col=17))
        z.writestr("xl/worksheets/sheet2.xml",
                   _sheet(s2[0], s2[1:], [11, 6, 12, 20, 15, 105], {2, 3}, bold_col=4))
        z.writestr("xl/worksheets/sheet3.xml",
                   _sheet(s3[0], s3[1:], [18, 60, 8, 60], {3}, bold_col=1))


# ---------------------------------------------------------------- main
def main(argv):
    data = load()
    heroes = data["heroes"]
    errs = []
    seen = set()
    for h in heroes:
        if h["name"] in seen:
            errs.append("角色重复：%s" % h["name"])
        seen.add(h["name"])
        if h["star"] not in (4, 5):
            errs.append("星级异常：%s" % h["name"])
        if len(h["skills"]) != 5:
            errs.append("技能数不是 5：%s（%d）" % (h["name"], len(h["skills"])))
        slots = [s["slot"] for s in h["skills"]]
        if sorted(slots) != sorted(SLOT_ORDER):
            errs.append("技能槽位不全：%s %s" % (h["name"], slots))
    for e in errs:
        print("[WARN]", e)
    if "--check" in argv:
        print("checked %d heroes, %d problems" % (len(heroes), len(errs)))
        return 0 if not errs else 1

    md = build_md(data)
    with open(MD_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(md)
    write_xlsx(data, XLSX_OUT)
    print("wrote %s (%.1f KB)" % (MD_OUT, os.path.getsize(MD_OUT) / 1024))
    print("wrote %s (%.1f KB)" % (XLSX_OUT, os.path.getsize(XLSX_OUT) / 1024))
    print("%d 角色 / %d 技能" % (len(heroes), sum(len(h["skills"]) for h in heroes)))
    return 0 if not errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
