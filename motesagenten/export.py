"""Sparar mötestexten och protokollet som Word (.docx), PDF eller vanlig textfil."""
import os
import re
import sys
from pathlib import Path

from .llm import fmt_time, label, protocol_text, transcript_text

FORMATS = ("docx", "pdf", "txt")


# ---------- Innehållet, oberoende av format ----------
def _protocol_blocks(m: dict) -> list[tuple]:
    p = m.get("protocol") or {}
    arr = lambda v: v if isinstance(v, list) else []  # noqa: E731
    B: list[tuple] = [("title", "Protokoll – " + (p.get("titel") or m.get("title") or "Möte"))]
    meta = [f"Datum: {m.get('createdAt', '')[:10]}", f"Längd: {fmt_time(m.get('durationMs', 0))}"]
    if arr(p.get("deltagare")):
        meta.append("Närvarande: " + ", ".join(map(str, p["deltagare"])))
    B += [("meta", x) for x in meta]
    if p.get("sammanfattning"):
        B += [("h", "Sammanfattning"), ("p", p["sammanfattning"])]
    for i, x in enumerate(arr(p.get("punkter"))):
        B += [("h", f"§ {i + 1} {x.get('rubrik', '')}".strip()), ("p", x.get("text", ""))]
    if arr(p.get("beslut")):
        B += [("h", "Beslut")] + [("bullet", str(b)) for b in p["beslut"]]
    if arr(p.get("atgarder")):
        rows = [[str(a.get("vad") or ""), str(a.get("vem") or "Ej angivet"), str(a.get("nar") or "Ej angivet")] for a in p["atgarder"]]
        B += [("h", "Åtgärder"), ("table", ["Vad", "Vem", "När"], rows)]
    if arr(p.get("oppna_fragor")):
        B += [("h", "Öppna frågor")] + [("bullet", str(b)) for b in p["oppna_fragor"]]
    if p.get("nasta_mote"):
        B += [("h", "Nästa möte"), ("p", str(p["nasta_mote"]))]
    B.append(("note", "Skrivet av MötesAgenten med en språkmodell på datorn. Kontrollera namn och siffror."))
    return B


def _text_blocks(m: dict) -> list[tuple]:
    B: list[tuple] = [("title", "Mötestext – " + (m.get("title") or "Möte")),
                      ("meta", f"Datum: {m.get('createdAt', '')[:10]}"), ("meta", f"Längd: {fmt_time(m.get('durationMs', 0))}")]
    B += [("utt", fmt_time(u["start"]), label(m, u["speaker"]), u.get("text", "")) for u in m.get("utterances", [])]
    return B


# ---------- Word ----------
def _docx(blocks: list[tuple], path: Path) -> None:
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    for b in blocks:
        kind = b[0]
        if kind == "title":
            doc.add_heading(b[1], level=0)
        elif kind == "meta":
            doc.add_paragraph(b[1]).paragraph_format.space_after = Pt(0)
        elif kind == "h":
            doc.add_heading(b[1], level=2)
        elif kind == "p":
            doc.add_paragraph(b[1])
        elif kind == "bullet":
            doc.add_paragraph(b[1], style="List Bullet")
        elif kind == "table":
            t = doc.add_table(rows=1, cols=len(b[1]))
            t.style = "Table Grid"
            for c, h in zip(t.rows[0].cells, b[1]):
                c.text = ""
                c.paragraphs[0].add_run(h).bold = True
            for row in b[2]:
                for c, v in zip(t.add_row().cells, row):
                    c.text = v
        elif kind == "utt":
            para = doc.add_paragraph()
            para.paragraph_format.space_after = Pt(4)
            r = para.add_run(f"[{b[1]}] ")
            r.font.color.rgb = RGBColor(0x5B, 0x6A, 0x74)
            para.add_run(f"{b[2]}: ").bold = True
            para.add_run(b[3])
        elif kind == "note":
            r = doc.add_paragraph().add_run(b[1])
            r.italic, r.font.size = True, Pt(9)
    doc.save(str(path))


# ---------- PDF ----------
def _font_files() -> tuple[str, str] | None:
    """Ett typsnitt med å, ä, ö och tecken som – och •. Windows har Segoe UI och Arial."""
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for reg, bold in ((win / "segoeui.ttf", win / "segoeuib.ttf"), (win / "arial.ttf", win / "arialbd.ttf"),
                      (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))):
        if reg.exists() and bold.exists():
            return str(reg), str(bold)
    return None


def _latin1(s: str) -> str:
    s = s.replace("–", "-").replace("—", "-").replace("•", "-").replace("’", "'").replace("“", '"').replace("”", '"')
    return s.encode("latin-1", "replace").decode("latin-1")


def _pdf(blocks: list[tuple], path: Path) -> None:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    pdf = FPDF(format="A4")
    pdf.set_margins(20, 18, 20)
    pdf.set_auto_page_break(True, 18)
    fonts = _font_files()
    if fonts:
        pdf.add_font("Text", "", fonts[0])
        pdf.add_font("Text", "B", fonts[1])
        fam, clean = "Text", (lambda s: s)
    else:
        fam, clean = "Helvetica", _latin1
    pdf.set_title(clean(blocks[0][1]))
    pdf.set_creator("MötesAgenten" if fonts else "MotesAgenten")
    pdf.add_page()
    W = pdf.epw
    grey, ink = (91, 106, 116), (23, 35, 43)

    def text(s, size=11, style="", color=ink, h=None, after=1.5):
        pdf.set_font(fam, style, size)
        pdf.set_text_color(*color)
        pdf.multi_cell(W, h or size * 0.5, clean(s), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(after)

    prev = None
    for b in blocks:
        kind = b[0]
        if prev == "meta" and kind != "meta":
            pdf.ln(3)
        prev = kind
        if kind == "title":
            text(b[1], 18, "B", after=3)
        elif kind == "meta":
            text(b[1], 10, color=grey, after=0.5)
        elif kind == "h":
            pdf.ln(3)
            text(b[1], 13, "B", after=1)
        elif kind == "p":
            text(b[1])
        elif kind == "bullet":
            pdf.set_font(fam, "", 11)
            pdf.set_text_color(*ink)
            pdf.cell(6, 5.5, clean("•"))
            pdf.multi_cell(W - 6, 5.5, clean(b[1]), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif kind == "table":
            pdf.set_font(fam, "", 10)
            pdf.set_text_color(*ink)
            with pdf.table(col_widths=(55, 25, 20), headings_style=FontFace(emphasis="BOLD"), line_height=5.5) as t:
                t.row([clean(h) for h in b[1]])
                for row in b[2]:
                    t.row([clean(v) for v in row])
            pdf.ln(2)
        elif kind == "utt":
            pdf.set_font(fam, "", 9)
            pdf.set_text_color(*grey)
            pdf.cell(14, 5.5, b[1])
            pdf.set_font(fam, "B", 11)
            pdf.set_text_color(*ink)
            pdf.multi_cell(W - 14, 5.5, clean(b[2]), new_x="LMARGIN", new_y="NEXT")
            pdf.set_x(pdf.l_margin + 14)
            pdf.set_font(fam, "", 11)
            pdf.multi_cell(W - 14, 5.5, clean(b[3]), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif kind == "note":
            pdf.ln(4)
            text(b[1], 8.5, color=grey)
    pdf.output(str(path))


# ---------- Samlat ----------
EXPORT_DIR = Path.home() / "Documents" / "MötesAgenten"


def documents_dir() -> Path:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    return EXPORT_DIR


def export(m: dict, what: str, fmt: str, folder: Path | None = None) -> Path:
    if what not in ("protocol", "text") or fmt not in FORMATS:
        raise ValueError("Okänt val för export.")
    if what == "protocol" and not m.get("protocol"):
        raise ValueError("Det finns inget protokoll att spara.")
    if what == "text" and not m.get("utterances"):
        raise ValueError("Det finns ingen text att spara.")
    title = (m.get("protocol") or {}).get("titel") if what == "protocol" else None
    name = re.sub(r'[\\/:*?"<>|]', "-", title or m.get("title") or "Möte").strip()[:90]
    suffix = "Protokoll" if what == "protocol" else "Text"
    base = (folder or documents_dir()) / f"{m.get('createdAt', '')[:10]} {name} - {suffix}"
    for n in range(1, 20):
        path = base.with_name(base.name + (f" ({n})" if n > 1 else "") + "." + fmt)
        try:
            if fmt == "txt":
                body = protocol_text(m) if what == "protocol" else transcript_text(m)
                path.write_text(body, encoding="utf-8-sig")  # BOM så att Anteckningar visar å, ä, ö rätt
            else:
                blocks = _protocol_blocks(m) if what == "protocol" else _text_blocks(m)
                (_docx if fmt == "docx" else _pdf)(blocks, path)
            return path
        except PermissionError:  # filen är öppen i Word eller PDF-läsaren: spara med nytt namn
            continue
    raise RuntimeError("Kunde inte spara filen. Stäng den i Word eller PDF-läsaren och försök igen.")


def open_file(path: Path) -> None:
    """Öppnar filen i Word, PDF-läsaren eller Anteckningar."""
    if sys.platform == "win32":
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError:
            pass
