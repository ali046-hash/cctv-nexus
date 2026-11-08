"""Generate PDF reports for incident, cash count, and tip count."""
from io import BytesIO
from typing import List, Tuple, Optional
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm, cm
from reportlab.lib import colors
from pathlib import Path
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.fonts import addMapping
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    Image as RLImage, PageBreak, KeepTogether,
)


_FONT_DIR = Path(__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont("TR", str(_FONT_DIR / "LiberationSans-Regular.ttf")))
pdfmetrics.registerFont(TTFont("TR-Bold", str(_FONT_DIR / "LiberationSans-Bold.ttf")))
addMapping("TR", 0, 0, "TR")
addMapping("TR", 1, 0, "TR-Bold")
addMapping("TR", 0, 1, "TR")
addMapping("TR", 1, 1, "TR-Bold")

NAVY = colors.HexColor("#0F172A")
AMBER = colors.HexColor("#F59E0B")
LIGHT_GREY = colors.HexColor("#E2E8F0")
GREY_TEXT = colors.HexColor("#475569")



def _shrink(data: bytes, max_px: int = 1000) -> BytesIO:
    """Downscale photos to keep PDFs small and fast."""
    from PIL import Image, ImageOps
    try:
        im = ImageOps.exif_transpose(Image.open(BytesIO(data)))
        im.thumbnail((max_px, max_px))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        out = BytesIO()
        im.save(out, "JPEG", quality=80, optimize=True)
        out.seek(0)
        return out
    except Exception:
        return BytesIO(data)




def _hu(v) -> int:
    try:
        return int(round(float(v or 0) + 1e-9))
    except Exception:
        return 0


def _tr(v) -> str:
    return f"{float(v or 0):,.0f}".replace(",", ".")


def _base_styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="Header", fontName="TR-Bold", fontSize=18,
        textColor=NAVY, spaceAfter=4, leading=22,
    ))
    styles.add(ParagraphStyle(
        name="SubHeader", fontName="TR-Bold", fontSize=9,
        textColor=AMBER, spaceAfter=8, leading=11,
    ))
    styles.add(ParagraphStyle(
        name="Body", fontName="TR", fontSize=9,
        textColor=NAVY, leading=13,
    ))
    styles.add(ParagraphStyle(
        name="SmallGrey", fontName="TR", fontSize=8,
        textColor=GREY_TEXT, leading=10,
    ))
    return styles


def _brand_header(story, styles, title: str, subtitle: str = ""):
    story.append(Paragraph("SURVEILLANCE · CCTV NEXUS", styles["SubHeader"]))
    story.append(Paragraph(title, styles["Header"]))
    if subtitle:
        story.append(Paragraph(subtitle, styles["SmallGrey"]))
    story.append(Spacer(1, 6 * mm))


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("TR", 7)
    canvas.setFillColor(GREY_TEXT)
    canvas.drawString(
        15 * mm, 10 * mm,
        f"CCTV NEXUS   ·   Page {doc.page}",
    )
    canvas.restoreState()


def _stream(build_fn) -> bytes:
    buf = BytesIO()
    build_fn(buf)
    return buf.getvalue()


def _photo_grid(images):
    cell_w, cell_h = 60 * mm, 45 * mm
    cells = []
    for _fname, data in images or []:
        try:
            img = RLImage(_shrink(data))
            img._restrictSize(cell_w - 3 * mm, cell_h - 3 * mm)
            cells.append(img)
        except Exception:
            continue
    if not cells:
        return None
    rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
    rows[-1] += [""] * (3 - len(rows[-1]))
    t = Table(rows, colWidths=[cell_w] * 3, rowHeights=[cell_h] * len(rows))
    boxes = [("BOX", (i % 3, i // 3), (i % 3, i // 3), 0.5, colors.HexColor("#94A3B8")) for i in range(len(cells))]
    t.setStyle(TableStyle(boxes + [
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return t


def export_log_pdf(log: dict, images=None) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                                topMargin=12 * mm, bottomMargin=15 * mm, title="CCTV Log")
        body12 = ParagraphStyle("lb12", fontName="TR", fontSize=12, leading=15, textColor=NAVY)
        title = Table([[Paragraph("<b>CCTV LOG</b>", ParagraphStyle(
            "lt", fontName="TR-Bold", fontSize=16, leading=20, textColor=colors.HexColor("#FEF3C7"), alignment=1))]],
            colWidths=[180 * mm])
        title.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY),
                                   ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        story = [title, Spacer(1, 5 * mm)]
        rows = [
            ["Kategori", str(log.get("category", "")).upper(), "Yazan", str(log.get("created_by", "")).upper()],
            ["Tarih", log.get("date", ""), "Saat", log.get("time", "")],
            ["Vardiya", log.get("shift", ""), "Öncelik", log.get("priority", "")],
            ["Lokasyon", log.get("location", ""), "", ""],
        ]
        t = Table(rows, colWidths=[28 * mm, 62 * mm, 28 * mm, 62 * mm])
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "TR"), ("FONTSIZE", (0, 0), (-1, -1), 12),
            ("FONTNAME", (0, 0), (0, -1), "TR-Bold"), ("FONTNAME", (2, 0), (2, -1), "TR-Bold"),
            ("BACKGROUND", (0, 0), (0, -1), LIGHT_GREY), ("BACKGROUND", (2, 0), (2, -1), LIGHT_GREY),
            ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story += [t, Spacer(1, 5 * mm)]
        story.append(Paragraph("MESAJ", ParagraphStyle("lm", fontName="TR-Bold", fontSize=12, textColor=AMBER, leading=15, spaceAfter=4)))
        msg = (log.get("message") or "—").replace("\n", "<br/>")
        story.append(Paragraph(msg, ParagraphStyle("le", parent=body12, borderColor=NAVY, borderWidth=1,
                                                   borderPadding=8, leftIndent=8, rightIndent=8, spaceBefore=8)))
        grid = _photo_grid(images)
        if grid:
            story += [Spacer(1, 8 * mm), grid]
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return _stream(build)


# ---------------- Incident (single) ----------------

def export_incident_pdf(report: dict, images: Optional[List[Tuple[str, bytes]]] = None) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=15 * mm, rightMargin=15 * mm,
            topMargin=12 * mm, bottomMargin=15 * mm,
            title=f"Incident {report.get('report_no', '')}",
        )
        body12 = ParagraphStyle("b12", fontName="TR", fontSize=12, leading=15, textColor=NAVY)
        story = []

        title_tbl = Table(
            [[Paragraph("<b>INCIDENT REPORT</b>", ParagraphStyle(
                "t", fontName="TR-Bold", fontSize=16, leading=20, textColor=colors.HexColor("#FEF3C7"), alignment=1,
            ))]],
            colWidths=[180 * mm],
        )
        title_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), NAVY),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(title_tbl)
        story.append(Spacer(1, 4 * mm))

        no_tbl = Table([["Report No", str(report.get("report_no", "")).zfill(2)]], colWidths=[32 * mm, 28 * mm], hAlign="RIGHT")
        no_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), LIGHT_GREY),
            ("FONTNAME", (0, 0), (-1, -1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 12),
            ("GRID", (0, 0), (-1, -1), 0.8, NAVY),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(no_tbl)
        story.append(Spacer(1, 4 * mm))

        parties = [p for p in (report.get("parties") or []) if (p.get("role") or p.get("name"))]
        value = report.get("value", "")
        try:
            value = f"${_tr(float(value))}" if str(value).strip() != "" else ""
        except (TypeError, ValueError):
            pass
        left = [
            ["Location", report.get("location", "")],
            ["Date", report.get("date", "")],
            ["Time", report.get("time", "")],
            ["Subject", report.get("subject", "")],
            ["Value", value],
            ["Correct", report.get("correct", "")],
        ]
        right = [[p.get("role", ""), p.get("name", "")] for p in parties]
        n = max(len(left), len(right))
        left += [["", ""]] * (n - len(left))
        right += [["", ""]] * (n - len(right))
        P = lambda s: Paragraph(str(s or ""), body12)  # noqa: E731
        data = [[l[0], P(l[1]), r[0], P(r[1])] for l, r in zip(left, right)]
        t = Table(data, colWidths=[28 * mm, 62 * mm, 28 * mm, 62 * mm])
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 12),
            ("BACKGROUND", (0, 0), (0, -1), LIGHT_GREY),
            ("BACKGROUND", (2, 0), (2, -1), LIGHT_GREY),
            ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t)
        story.append(Spacer(1, 5 * mm))

        story.append(Paragraph("EXPLANATION", ParagraphStyle("sh", fontName="TR-Bold", fontSize=12, textColor=AMBER, leading=15, spaceAfter=4)))
        exp = (report.get("explanation") or "—").replace("\n", "<br/>")
        exp_style = ParagraphStyle("exp", parent=body12, borderColor=NAVY, borderWidth=1, borderPadding=8, leftIndent=8, rightIndent=8, spaceBefore=8)
        story.append(Paragraph(exp, exp_style))

        member = (report.get("team_member") or "").strip()
        if member:
            story.append(Spacer(1, 8 * mm))
            sig_tbl = Table([["Surveillance Team Member"], [member]], colWidths=[80 * mm], hAlign="CENTER")
            sig_tbl.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), "TR"),
                ("FONTNAME", (0, 1), (-1, 1), "TR-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 10),
                ("FONTSIZE", (0, 1), (-1, 1), 12),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#64748B")),
                ("LINEABOVE", (0, 0), (-1, 0), 1, NAVY),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ]))
            story.append(sig_tbl)

        # Photos: small thumbnails in a 3-column grid at the bottom
        if images:
            story.append(Spacer(1, 6 * mm))
            story.append(Paragraph("PHOTOS", ParagraphStyle("ph", fontName="TR-Bold", fontSize=12, textColor=AMBER, leading=15, spaceAfter=4)))
            grid = _photo_grid(images)
            if grid:
                story.append(grid)

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Cash Count (single) ----------------

def export_cash_pdf(session: dict) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A4),
            leftMargin=12 * mm, rightMargin=12 * mm,
            topMargin=12 * mm, bottomMargin=12 * mm,
            title=f"Cash Count {session.get('date', '')}",
        )
        styles = _base_styles()
        story = []
        _brand_header(
            story, styles,
            f"Cash Count — {session.get('date', '')}",
            "Fill · Credit · Drop · Result · Hold",
        )

        # Per-game summary
        games = session.get("games") or []
        rows = [["Game", "Fill", "Credit", "Drop", "Result", "Hold %"]]
        tot_f = tot_c = tot_d = 0.0
        for g in games:
            f = float(g.get("fill", 0) or 0)
            c = float(g.get("credit", 0) or 0)
            d = float(g.get("drop", 0) or 0)
            r = c + d - f
            tot_f += f; tot_c += c; tot_d += d  # noqa: E702
            hold = (r / d * 100) if d else 0
            rows.append([
                g.get("name", ""),
                f"{_tr(f)}", f"{_tr(c)}", f"{_tr(d)}",
                f"{_tr(r)}", f"{hold:.2f}%",
            ])
        tot_r = tot_c + tot_d - tot_f
        rows.append([
            "TOTAL",
            f"{_tr(tot_f)}", f"{_tr(tot_c)}", f"{_tr(tot_d)}",
            f"{_tr(tot_r)}",
            f"{(tot_r / tot_d * 100) if tot_d else 0:.2f}%",
        ])

        t = Table(rows, colWidths=[45 * mm, 30 * mm, 30 * mm, 30 * mm, 35 * mm, 25 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
            ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(t)
        story.append(Spacer(1, 6 * mm))

        # Casino result summary (matches Result sheet in Excel)
        lg_drop = tot_d
        lg_result = tot_r
        slot_drop = float(session.get("slot_drop", 0) or 0)
        slot_result = float(session.get("slot_result", 0) or 0)
        cash_game_result = float(session.get("cash_game_result", 0) or 0)
        total_casino = lg_result + slot_result + cash_game_result
        hold = (lg_result / lg_drop * 100) if lg_drop else 0

        def _m(v):
            s = f"${_tr(abs(v))}"
            return f"-{s}" if v < 0 else s

        summary_rows = [[
            "Live Game Drop", "Live Game Result", "Slot Result",
            "Slot Drop", "Cash Game Result", "Hold %",
        ], [
            _m(lg_drop), _m(lg_result), _m(slot_result),
            _m(slot_drop), _m(cash_game_result), f"{hold:.2f}%",
        ]]
        st = Table(summary_rows, colWidths=[42 * mm] * 6)
        neg_cells = [(i, 1) for i, v in enumerate([lg_drop, lg_result, slot_result, slot_drop, cash_game_result]) if v < 0]
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FEF3C7")),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTNAME", (0, 1), (-1, 1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 9),
            ("FONTSIZE", (0, 1), (-1, 1), 11),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ] + [("TEXTCOLOR", (c, 1), (c, 1), colors.HexColor("#B91C1C")) for (c, _) in neg_cells]
        st.setStyle(TableStyle(style))
        story.append(st)
        story.append(Spacer(1, 4 * mm))

        total_tbl = Table(
            [["TOTAL CASINO RESULT", _m(total_casino)]],
            colWidths=[90 * mm, 162 * mm],
        )
        total_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), NAVY),
            ("TEXTCOLOR", (0, 0), (0, 0), colors.HexColor("#FEF3C7")),
            ("TEXTCOLOR", (1, 0), (1, 0), colors.HexColor("#FCA5A5" if total_casino < 0 else "#FDE68A")),
            ("FONTNAME", (0, 0), (-1, -1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (0, 0), 12),
            ("FONTSIZE", (1, 0), (1, 0), 18),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#F59E0B")),
        ]))
        story.append(total_tbl)
        story.append(Spacer(1, 6 * mm))

        # Rates
        rates = session.get("rates") or {}
        rates_line = (
            f"Rates for $:   TL {rates.get('try', 0)}   ·   € {rates.get('eur', 0)}   ·   £ {rates.get('gbp', 0)}"
        )
        story.append(Paragraph(rates_line, styles["SmallGrey"]))

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Tip Count (single) ----------------

def export_tip_pdf(session: dict) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=15 * mm, rightMargin=15 * mm,
            topMargin=15 * mm, bottomMargin=15 * mm,
            title=f"Tip Count {session.get('date', '')}",
        )
        styles = _base_styles()
        story = []
        _brand_header(
            story, styles,
            f"Tip Count — {session.get('date', '')}",
            "Tips totals per game / box",
        )

        rates = session.get("rates") or {}
        story.append(Paragraph(
            f"Rates for $:   € {rates.get('eur', 0)}   ·   ₺ {rates.get('try', 0)}   ·   £ {rates.get('gbp', 0)}",
            styles["SmallGrey"],
        ))
        story.append(Spacer(1, 5 * mm))

        rows = [["Game / Box", "Tip ($)", "€", "₺", "£", "Total ($)"]]
        eur_rate = float(rates.get("eur", 0) or 0)
        try_rate = float(rates.get("try", 0) or 0)
        gbp_rate = float(rates.get("gbp", 0) or 0)
        grand = 0.0
        for item in session.get("items", []) or []:
            usd = float(item.get("usd", 0) or 0)
            eur = float(item.get("eur", 0) or 0)
            chip = float(item.get("chip", 0) or 0)
            try_ = float(item.get("try", 0) or 0)
            gbp = float(item.get("gbp", 0) or 0)
            total = usd + chip + (eur * eur_rate) + (try_ / try_rate if try_rate else 0) + (gbp * gbp_rate)
            total = _hu(total)
            grand += total
            rows.append([
                item.get("name", ""),
                f"{_tr(usd)}", f"{_tr(eur)}", f"{_tr(try_)}", f"{_tr(gbp)}", f"{_tr(total)}",
            ])
        rows.append(["GRAND TOTAL", "", "", "", "", f"{_tr(grand)}"])

        t = Table(rows, colWidths=[55 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm, 32 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
            ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(t)

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Monthly aggregate PDFs ----------------

def export_incidents_monthly_pdf(month: str, rows: List[dict]) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A4),
            leftMargin=12 * mm, rightMargin=12 * mm,
            topMargin=12 * mm, bottomMargin=12 * mm,
            title=f"Incidents {month}",
        )
        styles = _base_styles()
        story = []
        _brand_header(
            story, styles, f"Incident Reports — {month}",
            f"{len(rows)} report(s) archived",
        )

        body_cell = ParagraphStyle("mcell", fontName="TR", fontSize=8, leading=10)
        data = [["No", "Date", "Time", "Location", "Subject", "Value", "Correct", "By", "Team", "Photos"]]
        total_value = 0.0
        for r in rows:
            v = float(r.get("value", 0) or 0)
            total_value += v
            data.append([
                str(r.get("report_no", "")).zfill(2),
                r.get("date", ""), r.get("time", ""),
                Paragraph(str(r.get("location", "")), body_cell),
                Paragraph(str(r.get("subject", "")), body_cell),
                f"{_tr(v)}" if v else "-",
                r.get("correct", ""),
                Paragraph(str(r.get("created_by", "")), body_cell),
                Paragraph(str(r.get("team_member", "")), body_cell),
                str(len(r.get("images") or [])),
            ])
        data.append([
            "TOTAL", "", "", "", f"{len(rows)} reports",
            f"{_tr(total_value)}", "", "", "", "",
        ])

        t = Table(data, colWidths=[12 * mm, 22 * mm, 16 * mm, 24 * mm, 55 * mm, 20 * mm, 18 * mm, 24 * mm, 40 * mm, 15 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
            ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t)

        # Explanations page
        story.append(PageBreak())
        story.append(Paragraph("EXPLANATIONS", styles["SubHeader"]))
        for r in rows:
            no = str(r.get("report_no", "")).zfill(2)
            hdr = f"<b>#{no}</b>  ·  {r.get('date', '')}  ·  {r.get('subject', '')}"
            story.append(Paragraph(hdr, styles["Body"]))
            story.append(Paragraph(
                (r.get("explanation") or "—").replace("\n", "<br/>"),
                styles["SmallGrey"],
            ))
            story.append(Spacer(1, 4 * mm))

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


def export_cash_monthly_pdf(month: str, rows: List[dict]) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=15 * mm, rightMargin=15 * mm,
            topMargin=15 * mm, bottomMargin=15 * mm,
            title=f"Cash Count {month}",
        )
        styles = _base_styles()
        story = []
        _brand_header(story, styles, f"Cash Count — {month}", f"{len(rows)} day(s)")

        data = [["Date", "Fill", "Credit", "Drop", "Result", "By"]]
        tot_f = tot_c = tot_d = 0.0
        for r in rows:
            f = c = d = 0.0
            for g in r.get("games") or []:
                f += float(g.get("fill", 0) or 0)
                c += float(g.get("credit", 0) or 0)
                d += float(g.get("drop", 0) or 0)
            result = c + d - f
            tot_f += f; tot_c += c; tot_d += d  # noqa: E702
            data.append([
                r.get("date", ""),
                f"{_tr(f)}", f"{_tr(c)}", f"{_tr(d)}", f"{_tr(result)}",
                r.get("created_by", ""),
            ])
        data.append([
            "TOTAL",
            f"{_tr(tot_f)}", f"{_tr(tot_c)}", f"{_tr(tot_d)}",
            f"{_tr(tot_c + tot_d - tot_f)}", "",
        ])

        t = Table(data, colWidths=[28 * mm, 30 * mm, 30 * mm, 30 * mm, 34 * mm, 28 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
            ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
            ("ALIGN", (1, 0), (-2, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(t)
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


def export_tip_monthly_pdf(month: str, rows: List[dict]) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=15 * mm, rightMargin=15 * mm,
            topMargin=15 * mm, bottomMargin=15 * mm,
            title=f"Tip Count {month}",
        )
        styles = _base_styles()
        story = []
        _brand_header(story, styles, f"Tip Count — {month}", f"{len(rows)} day(s)")

        data = [["Date", "USD", "EUR", "TRY", "GBP", "Grand Total ($)", "By"]]
        grand = 0.0
        for r in rows:
            rates = r.get("rates") or {}
            eur_r = float(rates.get("eur", 0) or 0)
            try_r = float(rates.get("try", 0) or 0)
            gbp_r = float(rates.get("gbp", 0) or 0)
            usd_t = eur_t = try_t = gbp_t = 0.0
            total = 0
            for it in r.get("items") or []:
                usd = float(it.get("usd", 0) or 0)
                chip = float(it.get("chip", 0) or 0)
                eur = float(it.get("eur", 0) or 0)
                try_ = float(it.get("try", 0) or 0)
                gbp = float(it.get("gbp", 0) or 0)
                usd_t += usd + chip; eur_t += eur; try_t += try_; gbp_t += gbp  # noqa: E702
                total += _hu(usd + chip + eur * eur_r + (try_ / try_r if try_r else 0) + gbp * gbp_r)
            grand += total
            data.append([
                r.get("date", ""),
                f"{_tr(usd_t)}", f"{_tr(eur_t)}", f"{_tr(try_t)}", f"{_tr(gbp_t)}",
                f"{_tr(total)}", r.get("created_by", ""),
            ])
        data.append(["GRAND TOTAL", "", "", "", "", f"{_tr(grand)}", ""])

        t = Table(data, colWidths=[26 * mm, 22 * mm, 22 * mm, 22 * mm, 22 * mm, 30 * mm, 26 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
            ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
            ("ALIGN", (1, 0), (-2, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(t)
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Blacklist (single) ----------------

def export_blacklist_pdf(record: dict, images=None) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=A4,
            leftMargin=15 * mm, rightMargin=15 * mm,
            topMargin=15 * mm, bottomMargin=15 * mm,
            title=f"Blacklist {record.get('details_no', '')}",
        )
        styles = _base_styles()
        story = []

        # Title bar (dark)
        title_tbl = Table(
            [[Paragraph("<b>BLACKLİST TALEP FORMU</b>", ParagraphStyle(
                "t", fontName="TR-Bold", fontSize=16, leading=20, textColor=colors.HexColor("#FEF3C7"),
                alignment=1, spaceAfter=0,
            ))]],
            colWidths=[180 * mm],
        )
        title_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), NAVY),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(title_tbl)
        story.append(Spacer(1, 4 * mm))

        # Top row: 3 photo slots + Details # (same as the form)
        details_no = str(record.get("details_no", "")).zfill(2)
        details_tbl = Table(
            [["Details"], [details_no]],
            colWidths=[28 * mm],
        )
        details_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), LIGHT_GREY),
            ("FONTNAME", (0, 0), (-1, -1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("FONTSIZE", (0, 1), (-1, 1), 14),
            ("BOX", (0, 0), (-1, -1), 1, NAVY),
            ("GRID", (0, 0), (-1, -1), 0.5, NAVY),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        slot_w, slot_h = 48 * mm, 36 * mm
        valid = []
        for item in (images or [])[:3]:
            try:
                img = RLImage(_shrink(item[1]))
                img._restrictSize(slot_w - 2 * mm, slot_h - 2 * mm)
                valid.append(img)
            except Exception:
                pass
        n = len(valid)
        cells = valid + [""] * (3 - n)
        top_tbl = Table([cells + [details_tbl]], colWidths=[slot_w, slot_w, slot_w, 36 * mm], rowHeights=[slot_h])
        style = [
            ("BACKGROUND", (0, 0), (2, 0), colors.white),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 1),
            ("RIGHTPADDING", (0, 0), (-1, -1), 1),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]
        for i in range(n):
            style.append(("BOX", (i, 0), (i, 0), 1.2, NAVY))
            style.append(("BACKGROUND", (i, 0), (i, 0), colors.HexColor("#F8FAFC")))
        top_tbl.setStyle(TableStyle(style))
        story.append(top_tbl)
        story.append(Spacer(1, 5 * mm))

        guests = record.get("guests") or []
        while len(guests) < 3:
            guests.append({"name": "", "guest_id": ""})

        data = [
            ["Location", record.get("location", ""), "Talep Eden", record.get("talep_eden", "")],
            ["Date", record.get("date", ""), "Guest Name", guests[0].get("name", "")],
            ["Subject", record.get("subject", ""), "Guest Id", guests[0].get("guest_id", "")],
            ["Karar", record.get("karar", ""), "Guest Name", guests[1].get("name", "")],
            ["", "", "Guest Id", guests[1].get("guest_id", "")],
            ["", "", "Guest Name", guests[2].get("name", "")],
            ["", "", "Guest Id", guests[2].get("guest_id", "")],
        ]
        t = Table(data, colWidths=[28 * mm, 62 * mm, 28 * mm, 62 * mm])
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "TR"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, 0), (0, 3), LIGHT_GREY),
            ("BACKGROUND", (2, 0), (2, -1), LIGHT_GREY),
            ("FONTNAME", (0, 0), (0, 3), "TR-Bold"),
            ("FONTNAME", (2, 0), (2, -1), "TR-Bold"),
            ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(t)
        story.append(Spacer(1, 6 * mm))

        # EXPLANATION
        story.append(Paragraph("EXPLANATION", styles["SubHeader"]))
        exp = (record.get("explanation") or "—").replace("\n", "<br/>")
        exp_tbl = Table(
            [[Paragraph(exp, styles["Body"])]],
            colWidths=[180 * mm],
        )
        exp_tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 1, NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(exp_tbl)

        # Hazırlayan signature line (centered)
        hazirlayan = (record.get("hazirlayan") or "").strip()
        if hazirlayan:
            story.append(Spacer(1, 10 * mm))
            sig_tbl = Table(
                [["Hazırlayan"], [hazirlayan]],
                colWidths=[80 * mm],
                hAlign="CENTER",
            )
            sig_tbl.setStyle(TableStyle([
                ("FONTNAME", (0, 0), (-1, -1), "TR"),
                ("FONTNAME", (0, 1), (-1, 1), "TR-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("FONTSIZE", (0, 1), (-1, 1), 11),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#64748B")),
                ("LINEABOVE", (0, 0), (-1, 0), 1, NAVY),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(sig_tbl)

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Incident statistics (admin) ----------------

_MONTH_ABBR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]


def _stats_table(data, col_widths, subtotal_rows=()):
    t = Table(data, colWidths=col_widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "TR"),
        ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_GREY),
        ("FONTNAME", (0, -1), (-1, -1), "TR-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in subtotal_rows:
        style += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#FEF3C7")), ("FONTNAME", (0, i), (-1, i), "TR-Bold")]
    t.setStyle(TableStyle(style))
    return t


def _breakdown_rows(groups, with_role):
    data, subs = [], []
    for g in groups:
        subs.append(len(data) + 1)
        head = [g.get("role", "")] if with_role else []
        data.append(head + [g["name"], "TOPLAM", str(g["count"]), f"{_tr(g['value'])}"])
        for s in g["subjects"]:
            data.append(([""] if with_role else []) + ["", s["subject"], str(s["count"]), f"{_tr(s['value'])}"])
    return data, subs


def export_incident_stats_pdf(stats: dict) -> bytes:
    def build(buf):
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A4),
            leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
            title="Incident Statistics",
        )
        styles = _base_styles()
        story = []
        scope = stats["month"] or f"{stats['year']} (Tüm Yıl)"
        _brand_header(
            story, styles, f"Incident İstatistikleri — {scope}",
            f"{stats['scope_count']} rapor · Toplam değer {_tr(stats['scope_value'])} USD",
        )

        story.append(Paragraph(f"SURVEILLANCE PERSONELİ — AYLIK INCIDENT SAYISI ({stats['year']})", styles["SubHeader"]))
        data = [["Personel"] + _MONTH_ABBR + ["Toplam"]]
        for w in stats["writers"]:
            data.append([w["name"]] + [str(c) if c else "-" for c in w["counts"]] + [str(w["total"])])
        data.append(["TOPLAM"] + [str(c) for c in stats["month_totals"]] + [str(stats["grand_total"])])
        story.append(_stats_table(data, [50 * mm] + [16 * mm] * 12 + [20 * mm]))
        story.append(Spacer(1, 6 * mm))

        story.append(Paragraph(f"RAPOR YAZILAN PERSONEL — SUBJECT & USD ({scope})", styles["SubHeader"]))
        rows, subs = _breakdown_rows(stats["parties"], True)
        tot = sum(g["count"] for g in stats["parties"])
        data = [["Rol", "Personel", "Subject", "Rapor", "USD Değer"]] + rows + [["TOPLAM", "", "", str(tot), "—"]]
        story.append(_stats_table(data, [35 * mm, 65 * mm, 90 * mm, 25 * mm, 40 * mm], subs))
        story.append(Paragraph("Not: Bir raporda birden fazla personel varsa raporun USD değeri her personele tam olarak yazılır.", styles["SmallGrey"]))
        story.append(Spacer(1, 6 * mm))

        story.append(Paragraph(f"RAPORU YAZAN SURVEILLANCE PERSONELİ — SUBJECT & USD ({scope})", styles["SubHeader"]))
        rows, subs = _breakdown_rows(stats["writer_subjects"], False)
        data = [["Personel", "Subject", "Rapor", "USD Değer"]] + rows + [
            ["TOPLAM", "", str(stats["scope_count"]), f"{_tr(stats['scope_value'])}"]]
        story.append(_stats_table(data, [80 * mm, 110 * mm, 25 * mm, 40 * mm], subs))

        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


def export_visitors_pdf(month: str, rows: List[dict], summary: dict) -> bytes:
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics.charts.barcharts import VerticalBarChart

    def money(v, d=2):
        s = f"{float(v or 0):,.{d}f}"
        return "$" + s.replace(",", "X").replace(".", ",").replace("X", ".")

    def build(buf):
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                                topMargin=15 * mm, bottomMargin=15 * mm, title=f"Player Visit {month}")
        styles = _base_styles()
        story = []
        _brand_header(story, styles, f"Player Visit — {month}",
                      f"Toplam Ziyaretçi: {_tr(summary.get('visitors'))}   ·   Toplam Result: {money(summary.get('result'), 0)}   ·   Kişi Başı: {money(summary.get('avg'))}")

        vals = [float(r.get("avg") or 0) for r in rows]
        d = Drawing(180 * mm, 55 * mm)
        ch = VerticalBarChart()
        ch.x, ch.y, ch.width, ch.height = 12 * mm, 8 * mm, 165 * mm, 42 * mm
        ch.data = [vals or [0]]
        ch.categoryAxis.categoryNames = [str(i + 1) for i in range(len(vals))]
        ch.categoryAxis.labels.fontName = ch.valueAxis.labels.fontName = "TR"
        ch.categoryAxis.labels.fontSize = ch.valueAxis.labels.fontSize = 6
        ch.bars.strokeWidth = 0
        for i, v in enumerate(vals):
            ch.bars[(0, i)].fillColor = colors.HexColor("#10B981") if v >= 0 else colors.HexColor("#F43F5E")
        d.add(ch)
        story += [d, Spacer(1, 4 * mm)]

        data = [["Tarih", "Ziyaretçi", "Cash Count Result", "Kişi Başı", "Durum"]]
        for r in rows:
            has = r.get("avg") is not None
            data.append([r.get("date", ""), _tr(r.get("count")) if r.get("count") else "—",
                         money(r.get("result"), 0) if r.get("result") is not None else "—",
                         money(r.get("avg")) if has else "—",
                         ("Kazanç" if r["avg"] >= 0 else "Kayıp") if has else ""])
        t = Table(data, colWidths=[30 * mm, 28 * mm, 45 * mm, 40 * mm, 27 * mm], repeatRows=1)
        st = [
            ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"), ("FONTNAME", (0, 1), (-1, -1), "TR"),
            ("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("ALIGN", (-1, 0), (-1, -1), "CENTER"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        for i, r in enumerate(rows, start=1):
            if r.get("avg") is not None:
                st.append(("TEXTCOLOR", (3, i), (4, i), colors.HexColor("#047857") if r["avg"] >= 0 else colors.HexColor("#BE123C")))
        t.setStyle(TableStyle(st))
        story.append(t)
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Manager Takip (monthly attendance) ----------------
# Excel: ORT = ÇIKIŞ + (ÇIKIŞ < GİRİŞ) − GİRİŞ ; TOTAL = SUM(ORT) ;
#        ÇALŞ.GÜN = COUNTIF(ÇIKIŞ, "<>") ; ORT = TOTAL / ÇALŞ.GÜN

TR_MONTH_NAMES = ["OCAK", "ŞUBAT", "MART", "NİSAN", "MAYIS", "HAZİRAN",
                  "TEMMUZ", "AĞUSTOS", "EYLÜL", "EKİM", "KASIM", "ARALIK"]
TR_DAY_SHORT = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


def shift_minutes(entry: Optional[dict]) -> int:
    if not entry:
        return 0
    s, e = _dl_min(entry.get("in")), _dl_min(entry.get("out"))
    if s is None or e is None:
        return 0
    return e - s + (1440 if e < s else 0)


def _hm(mins: float, hours_unbounded: bool = True) -> str:
    total = int(round(float(mins or 0)))
    return f"{total // 60}:{total % 60:02d}" if hours_unbounded else f"{total // 60:02d}:{total % 60:02d}"


def export_manager_shifts_pdf(doc: dict) -> bytes:
    import calendar
    from datetime import date as _date

    month = doc.get("month", "")
    y, m = map(int, month.split("-"))
    ndays = calendar.monthrange(y, m)[1]
    managers = doc.get("managers") or []
    entries = doc.get("entries") or {}
    per_page = 6  # managers per page (3 columns each)

    def build(buf):
        pdf = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                                topMargin=10 * mm, bottomMargin=13 * mm, title=f"Manager Takip {month}")
        styles = _base_styles()
        story = []
        groups = [managers[i:i + per_page] for i in range(0, len(managers), per_page)] or [[]]
        for gi, group in enumerate(groups):
            if gi:
                story.append(PageBreak())
            _brand_header(story, styles, f"Manager Takip — {TR_MONTH_NAMES[m - 1]} {y}",
                          "Giriş / çıkış saatleri · ORT = çıkış − giriş (gece vardiyası +24 saat)")
            if not group:
                story.append(Paragraph("Bu ay için manager eklenmemiş.", styles["Body"]))
                continue
            head1 = ["TARİH"] + sum([[mg["name"], "", ""] for mg in group], [])
            head2 = [""] + ["GİRİŞ", "ÇIKIŞ", "ORT"] * len(group)
            data = [head1, head2]
            totals = {mg["id"]: [0, 0] for mg in group}  # minutes, worked days
            weekend_rows = []
            for d in range(1, ndays + 1):
                wd = _date(y, m, d).weekday()
                row = [f"{d:02d}.{m:02d} {TR_DAY_SHORT[wd]}"]
                for mg in group:
                    e = (entries.get(mg["id"]) or {}).get(f"{d:02d}") or {}
                    mins = shift_minutes(e)
                    if e.get("out"):
                        totals[mg["id"]][1] += 1
                    totals[mg["id"]][0] += mins
                    row += [e.get("in", ""), e.get("out", ""), _hm(mins, False) if (e.get("in") or e.get("out")) else ""]
                data.append(row)
                if wd >= 5:
                    weekend_rows.append(len(data) - 1)
            data.append(["TOTAL"] + sum([["", "", _hm(totals[mg["id"]][0])] for mg in group], []))
            data.append(["ÇALŞ.GÜN"] + sum([[str(totals[mg["id"]][1]), "", ""] for mg in group], []))
            data.append(["ORT"] + sum([["", "", _hm(totals[mg["id"]][0] / totals[mg["id"]][1]) if totals[mg["id"]][1] else "—"] for mg in group], []))

            date_w = 24 * mm
            col_w = (277 * mm - date_w) / (3 * len(group))
            col_w = min(col_w, 15 * mm)
            t = Table(data, colWidths=[date_w] + [col_w] * (3 * len(group)), repeatRows=2)
            st = [
                ("FONTNAME", (0, 0), (-1, -1), "TR"), ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("FONTNAME", (0, 0), (-1, 1), "TR-Bold"), ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), AMBER), ("BACKGROUND", (0, 1), (-1, 1), LIGHT_GREY),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#94A3B8")),
                ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ("FONTNAME", (0, -3), (-1, -1), "TR-Bold"), ("BACKGROUND", (0, -3), (-1, -1), colors.HexColor("#FEF3C7")),
            ]
            for i in range(len(group)):
                c = 1 + 3 * i
                st += [("SPAN", (c, 0), (c + 2, 0)), ("BACKGROUND", (c + 2, 2), (c + 2, -4), colors.HexColor("#F1F5F9")),
                       ("SPAN", (c, -2), (c + 2, -2))]
            for r in weekend_rows:
                st.append(("TEXTCOLOR", (0, r), (0, r), colors.HexColor("#B91C1C")))
            t.setStyle(TableStyle(st))
            story.append(t)
        pdf.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)


# ---------------- Dealer Değerlendirme (single) ----------------
# Same formulas as frontend/src/lib/dealerCalc.js (Excel "Dealer Performans 2024 MASTER", sheet Points).

DEALER_PDF_GAMES = [
    ("blackjack", "BlackJack", "Box Sayısı"),
    ("card", "Card Game", "Oyuncu Sayısı"),
    ("roulette", "Roulette", "Oyuncu Sayısı"),
]
_DEALER_THRESHOLD_MIN = 20


def _dl_min(hhmm) -> Optional[int]:
    try:
        h, m = str(hhmm or "").split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def _dl_has_times(r: dict) -> bool:
    return _dl_min(r.get("start")) is not None and _dl_min(r.get("end")) is not None


def _dl_active(r: dict) -> int:
    s, e = _dl_min(r.get("start")), _dl_min(r.get("end"))
    if s is None or e is None:
        return 0
    d = e - s
    return d + 1440 if d < 0 else d  # shift past midnight


def _dl_num(v) -> float:
    try:
        return float(v) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _dl_point(r: dict) -> float:
    days = _dl_active(r) / 1440
    if not days:
        return 0.0
    return (_dl_num(r.get("count")) * _dl_num(r.get("spins")) / 1000) / days


def _dl_hhmm(mins) -> str:
    total = int(float(mins or 0) + 1e-9)
    return f"{total // 60:02d}:{total % 60:02d}"


def _dl_pt(v) -> str:
    return f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dl_filled(r: dict) -> bool:
    return any(r.get(k) not in (None, "") for k in ("count", "spins", "start", "end"))


def _dl_count_eq(r: dict, n: int) -> bool:
    v = r.get("count")
    return v not in (None, "") and _dl_num(v) == n


def export_dealer_eval_pdf(rec: dict) -> bytes:
    games = rec.get("games") or {}
    grid = colors.HexColor("#94A3B8")
    tones = {
        "zero": (colors.HexColor("#C6EFCE"), colors.HexColor("#006100")),
        "low": (colors.HexColor("#FFC7CE"), colors.HexColor("#9C0006")),
        "high": (colors.HexColor("#FFEB9C"), colors.HexColor("#9C5700")),
    }

    def tone(r):
        if not _dl_has_times(r):
            return None
        m = _dl_active(r)
        if m == 0:
            return tones["zero"]
        if m < _DEALER_THRESHOLD_MIN:
            return tones["low"]
        if m > _DEALER_THRESHOLD_MIN:
            return tones["high"]
        return None

    def game_avg(rows):
        filled = [r for r in rows if _dl_num(r.get("count")) > 0 and _dl_has_times(r)]
        return sum(_dl_point(r) for r in filled) / len(filled) if filled else None

    def build(buf):
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=15 * mm, rightMargin=15 * mm,
                                topMargin=12 * mm, bottomMargin=15 * mm,
                                title=f"Dealer Değerlendirme {rec.get('dealer', '')} {rec.get('date', '')}")
        styles = _base_styles()
        story = []
        _brand_header(story, styles, "Dealer Değerlendirme", "Dealer Performans · Points")

        # Header info + per-game average point
        avgs = [(name, game_avg(games.get(key) or [])) for key, name, _ in DEALER_PDF_GAMES]
        head = Table(
            [["Tarih", rec.get("date", ""), "Dealer", rec.get("dealer", "") or "—", "Değerlendiren", rec.get("evaluator", "") or "—"]],
            colWidths=[26 * mm, 30 * mm, 22 * mm, 80 * mm, 32 * mm, 77 * mm])
        head.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "TR"), ("FONTSIZE", (0, 0), (-1, -1), 11),
            ("FONTNAME", (0, 0), (0, -1), "TR-Bold"), ("FONTNAME", (2, 0), (2, -1), "TR-Bold"), ("FONTNAME", (4, 0), (4, -1), "TR-Bold"),
            ("BACKGROUND", (0, 0), (0, -1), LIGHT_GREY), ("BACKGROUND", (2, 0), (2, -1), LIGHT_GREY), ("BACKGROUND", (4, 0), (4, -1), LIGHT_GREY),
            ("TEXTCOLOR", (0, 0), (-1, -1), NAVY), ("GRID", (0, 0), (-1, -1), 0.5, grid),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story += [head, Spacer(1, 3 * mm)]

        avg_tbl = Table([[f"{n} · Ortalama Point" for n, _ in avgs], ["—" if a is None else _dl_pt(a) for _, a in avgs]],
                        colWidths=[89 * mm] * 3)
        avg_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), AMBER),
            ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"), ("FONTNAME", (0, 1), (-1, 1), "TR-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 9), ("FONTSIZE", (0, 1), (-1, 1), 14),
            ("TEXTCOLOR", (0, 1), (-1, 1), NAVY), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("GRID", (0, 0), (-1, -1), 0.5, grid),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story += [avg_tbl, Spacer(1, 6 * mm)]

        for key, name, count_label in DEALER_PDF_GAMES:
            rows = (games.get(key) or [])[:25]
            filled = [(i, r) for i, r in enumerate(rows, start=1) if _dl_filled(r)]

            # Entry rows (Excel B:G) — only rows that were filled in
            entry = [["#", count_label, "Spin / El", "Giriş", "Çıkış", "Aktif Süre", "Point"]]
            entry_style = [
                ("BACKGROUND", (0, 0), (-1, 0), LIGHT_GREY), ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "TR"), ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("TEXTCOLOR", (0, 0), (-1, -1), NAVY), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("ALIGN", (-1, 1), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.4, grid),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
            if not filled:
                entry.append(["", "Veri girilmedi", "", "", "", "", ""])
                entry_style.append(("SPAN", (1, 1), (-1, 1)))
            for row_i, (n, r) in enumerate(filled, start=1):
                has = _dl_has_times(r)
                entry.append([
                    str(n),
                    "" if r.get("count") in (None, "") else f"{_dl_num(r.get('count')):g}",
                    "" if r.get("spins") in (None, "") else f"{_dl_num(r.get('spins')):g}",
                    r.get("start") or "", r.get("end") or "",
                    _dl_hhmm(_dl_active(r)) if has else "00:00",
                    _dl_pt(_dl_point(r)),
                ])
                t = tone(r)
                if t:
                    entry_style += [("BACKGROUND", (5, row_i), (5, row_i), t[0]), ("TEXTCOLOR", (5, row_i), (5, row_i), t[1])]
            entry_t = Table(entry, colWidths=[9 * mm, 24 * mm, 20 * mm, 18 * mm, 18 * mm, 20 * mm, 22 * mm], repeatRows=1)
            entry_t.setStyle(TableStyle(entry_style))

            # Summary 1..8 (Excel H:J — AVERAGEIFS, IFERROR → 0)
            summ = [[count_label, "Avg Point", "Avg Time"]]
            for n in range(1, 9):
                hit = [r for r in rows if _dl_count_eq(r, n)]
                ap = sum(_dl_point(r) for r in hit) / len(hit) if hit else 0
                at = sum(_dl_active(r) for r in hit) / len(hit) if hit else 0
                summ.append([str(n), _dl_pt(ap), _dl_hhmm(at)])
            summ_t = Table(summ, colWidths=[26 * mm, 24 * mm, 20 * mm])
            summ_t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DBEAFE")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#DC2626")),
                ("FONTNAME", (0, 0), (-1, 0), "TR-Bold"), ("FONTNAME", (0, 1), (0, -1), "TR-Bold"),
                ("FONTNAME", (1, 1), (-1, -1), "TR"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TEXTCOLOR", (0, 1), (-1, -1), NAVY), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#93C5FD")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8FAFC"), colors.white]),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))

            title = Table([[name]], colWidths=[267 * mm])
            title.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), NAVY), ("TEXTCOLOR", (0, 0), (-1, -1), AMBER),
                ("FONTNAME", (0, 0), (-1, -1), "TR-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))
            body = Table([[entry_t, summ_t]], colWidths=[140 * mm, 127 * mm])
            body.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "LEFT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3),
            ]))
            story += [KeepTogether([title, body]), Spacer(1, 6 * mm)]

        notes = (rec.get("notes") or "").strip()
        if notes:
            story.append(Paragraph("NOTLAR", ParagraphStyle("dn", fontName="TR-Bold", fontSize=11, textColor=AMBER, leading=14, spaceAfter=4)))
            safe = notes.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
            story.append(Paragraph(safe, ParagraphStyle("dnb", fontName="TR", fontSize=10, leading=13, textColor=NAVY)))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Point = (oyuncu/box × spin/el ÷ 1000) ÷ aktif süre (gün) · Aktif süre: {_DEALER_THRESHOLD_MIN} dk altı kırmızı, üstü sarı"
            f" · Kaydeden: {rec.get('created_by', '')}", styles["SmallGrey"]))
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)

    return _stream(build)
