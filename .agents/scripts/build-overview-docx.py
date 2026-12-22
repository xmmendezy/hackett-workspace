#!/usr/bin/env python3
"""Build the workspace overview Word document from its markdown source.

Source: .agents/docs/workspace-overview.md  ->  Output: workspace-overview.docx (workspace root).
Needs python-docx (pip install python-docx). Run from anywhere; paths come from this file's location.
"""
import re
import sys
from pathlib import Path

try:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
except ImportError:
    sys.exit("python-docx is required: pip install python-docx")

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ".agents" / "docs" / "workspace-overview.md"
OUT = ROOT / "workspace-overview.docx"
BRAND = RGBColor(0x24, 0x5C, 0xE8)
INLINE = re.compile(r"(\*\*.+?\*\*|`.+?`|\*[^*\s][^*]*?\*)")


def shade(cell, fill):
    pr = cell._tc.get_or_add_tcPr()
    el = OxmlElement("w:shd")
    el.set(qn("w:val"), "clear")
    el.set(qn("w:color"), "auto")
    el.set(qn("w:fill"), fill)
    pr.append(el)


def add_runs(par, text, bold=False, size=None):
    text = re.sub(r"\[([^\]]+)\]\(#[^)]*\)", r"\1", text)
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = par.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt((size or 10) - 1)
            run.bold = bold
            continue
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = par.add_run(part[1:-1])
            run.italic = True
            run.bold = bold
        else:
            run = par.add_run(part)
            run.bold = bold
        if size:
            run.font.size = Pt(size)


def split_row(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, text in enumerate(header):
        cell = table.rows[0].cells[i]
        shade(cell, "245CE8")
        cell.paragraphs[0].text = ""
        add_runs(cell.paragraphs[0], text, bold=True, size=9)
        for run in cell.paragraphs[0].runs:
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for r, row in enumerate(body):
        cells = table.add_row().cells
        for i in range(len(header)):
            add_runs(cells[i].paragraphs[0], row[i] if i < len(row) else "", size=9)
            if r % 2:
                shade(cells[i], "F2F5FD")
    doc.add_paragraph()


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(2)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    for name, size in (("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11.5)):
        st = doc.styles[name]
        st.font.name = "Calibri"
        st.font.size = Pt(size)
        st.font.color.rgb = BRAND

    lines = SRC.read_text(encoding="utf-8").splitlines()
    i = 0
    first = True
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s or s == "---":
            i += 1
            continue
        if s.startswith("# ") and first:
            first = False
            p = doc.add_paragraph()
            add_runs(p, s[2:], bold=True, size=24)
            for r in p.runs:
                r.font.color.rgb = BRAND
            i += 1
            continue
        m = re.match(r"(#{2,4}) (.*)", s)
        if m:
            doc.add_heading(m.group(2), level=len(m.group(1)) - 1)
            i += 1
            continue
        if s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\|[\s\-:|]+\|$", lines[i].strip()):
                    rows.append(split_row(lines[i]))
                i += 1
            add_table(doc, rows)
            continue
        if s.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            add_runs(p, " ".join(buf))
            pPr = p._p.get_or_add_pPr()
            bd = OxmlElement("w:pBdr")
            left = OxmlElement("w:left")
            for k, v in (("val", "single"), ("sz", "18"), ("space", "8"), ("color", "245CE8")):
                left.set(qn(f"w:{k}"), v)
            bd.append(left)
            pPr.append(bd)
            continue
        m = re.match(r"^(\s*)([-*]) (.*)", line)
        if m:
            p = doc.add_paragraph(style="List Bullet 2" if len(m.group(1)) >= 2 else "List Bullet")
            add_runs(p, m.group(3))
            i += 1
            continue
        m = re.match(r"^\s*(\d+)\. (.*)", line)
        if m:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.8)
            p.paragraph_format.first_line_indent = Cm(-0.5)
            add_runs(p, f"{m.group(1)}. {m.group(2)}")
            i += 1
            continue
        buf = [s]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(\s*([-*]|\d+\.) |#|\||>)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        add_runs(doc.add_paragraph(), " ".join(buf))
    doc.save(OUT)
    print(f"wrote {OUT.name}")


main()
