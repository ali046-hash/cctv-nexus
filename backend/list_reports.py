"""Filtered list reports of every module as PDF, and sending them by e-mail.

    GET  /api/reports/{kind}/pdf?q=&date_from=&date_to=&month=&category=
    POST /api/reports/{kind}/email   {to, cc, subject, message, filters: {q, date_from, date_to, month, category}}

A report holds exactly the records the list screen shows for the same filters, with the same module
permission: a user who may not open a module cannot export or mail its records. Personal notes
only ever contain the requester's own notes. Each page has the logo, the report title, the filters,
who made it and when, and "Sayfa X / Y".
"""
import asyncio
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

import mailer
import pdf_export  # registers the TR fonts

MAX_ROWS = 5000
LOGO = Path(__file__).resolve().parent / "assets" / "report-logo.png"
NAVY = colors.HexColor("#0B1324")
GOLD = colors.HexColor("#B8892B")
GRID = colors.HexColor("#CBD5E1")
ZEBRA = colors.HexColor("#F4F6FA")
MUTED = colors.HexColor("#5B6578")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
CATEGORY_NAMES = {"casino": "Casino Log", "hotel": "Otel Günlüğü", "player": "Oyuncu Bilgileri"}
IMPORTANCE_NAMES = {"low": "Düşük", "normal": "Normal", "high": "Yüksek", "critical": "Kritik"}


def _num(v) -> str:
    try:
        return f"{float(v or 0):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return ""


def _sum(items, key) -> float:
    total = 0.0
    for it in items or []:
        try:
            total += float((it or {}).get(key) or 0)
        except (TypeError, ValueError):
            pass
    return total


@dataclass
class Col:
    label: str
    value: Callable[[dict], str]
    weight: float = 1.0
    align: str = "LEFT"
    wrap: bool = False      # long text: wrapped over several lines; short values are drawn as plain text (fast)


def f(key):
    return lambda r: "" if r.get(key) is None else str(r.get(key))


@dataclass
class Spec:
    title: str
    collection: str
    columns: List[Col]
    module: Optional[str] = None          # module permission needed (None = see admin_only)
    admin_only: bool = False
    date_field: Optional[str] = "date"
    search: List[str] = field(default_factory=list)
    sort: list = field(default_factory=lambda: [("date", -1)])
    owner_field: Optional[str] = None     # only the requester's own records


SPECS = {
    "incidents": Spec(
        "Incident Raporları", "incidents", module="incidents",
        search=["subject", "location", "explanation", "team_member", "created_by", "correct"],
        sort=[("date", -1), ("report_no", -1)],
        columns=[Col("No", lambda r: str(r.get("report_no", "")).zfill(2), 0.5), Col("Tarih", f("date"), 0.9),
                 Col("Saat", f("time"), 0.6), Col("Konum", f("location"), 1.3), Col("Konu", f("subject"), 3.0, wrap=True),
                 Col("Tutar", lambda r: _num(r.get("value")) if r.get("value") else "", 0.9, "RIGHT"),
                 Col("Doğru", lambda r: {"Yes": "Evet", "No": "Hayır"}.get(r.get("correct"), ""), 0.6),
                 Col("Kaydeden", f("created_by"), 0.9)]),
    "cashcounts": Spec(
        "Cash Count Kayıtları", "cash_counts", module="cashcount", search=["date", "notes", "created_by"],
        columns=[Col("Tarih", f("date"), 1), Col("Masa", lambda r: str(len(r.get("tables") or [])), 0.6, "RIGHT"),
                 Col("Slot Drop", lambda r: _num(r.get("slot_drop")), 1, "RIGHT"),
                 Col("Slot Result", lambda r: _num(r.get("slot_result")), 1, "RIGHT"),
                 Col("Cash Game Result", lambda r: _num(r.get("cash_game_result")), 1.2, "RIGHT"),
                 Col("Not", f("notes"), 2.5, wrap=True), Col("Kaydeden", f("created_by"), 1)]),
    "tipcounts": Spec(
        "Tip Count Kayıtları", "tip_counts", module="tipcount", search=["date", "notes", "created_by", "items.name"],
        columns=[Col("Tarih", f("date"), 1), Col("Kişi", lambda r: str(len(r.get("items") or [])), 0.6, "RIGHT"),
                 Col("USD", lambda r: _num(_sum(r.get("items"), "usd")), 0.9, "RIGHT"),
                 Col("EUR", lambda r: _num(_sum(r.get("items"), "eur")), 0.9, "RIGHT"),
                 Col("TRY", lambda r: _num(_sum(r.get("items"), "try")), 0.9, "RIGHT"),
                 Col("GBP", lambda r: _num(_sum(r.get("items"), "gbp")), 0.9, "RIGHT"),
                 Col("Not", f("notes"), 2.2, wrap=True), Col("Kaydeden", f("created_by"), 1)]),
    "logs": Spec(
        "CCTV Log", "logs", module="cctvlog", search=["message", "location", "created_by", "date", "priority"],
        sort=[("date", -1), ("time", -1)],
        columns=[Col("Tarih", f("date"), 0.9), Col("Saat", f("time"), 0.55), Col("Vardiya", f("shift"), 0.8),
                 Col("Konum", f("location"), 1.1), Col("Öncelik", f("priority"), 0.8), Col("Mesaj", f("message"), 4.2, wrap=True),
                 Col("Yazan", f("created_by"), 0.9)]),
    "blacklist": Spec(
        "Blacklist", "blacklist", module="blacklist",
        search=["guests.name", "guests.guest_id", "subject", "location", "karar", "talep_eden", "explanation"],
        sort=[("date", -1), ("details_no", -1)],
        columns=[Col("No", lambda r: str(r.get("details_no", "")).zfill(2), 0.5), Col("Tarih", f("date"), 0.9),
                 Col("Konum", f("location"), 1), Col("Konu", f("subject"), 2.4, wrap=True), Col("Karar", f("karar"), 1.1),
                 Col("Talep Eden", f("talep_eden"), 0.9),
                 Col("Misafirler", lambda r: "; ".join(" · ".join(x for x in (g.get("name", ""), g.get("guest_id", "")) if x)
                                                       for g in (r.get("guests") or []) if g.get("name") or g.get("guest_id")), 2.2, wrap=True)]),
    "dealer-evals": Spec(
        "Dealer Değerlendirme", "dealer_evals", module="dealer", search=["dealer", "evaluator", "notes", "created_by"],
        sort=[("date", -1), ("created_at", -1)],
        columns=[Col("Tarih", f("date"), 1), Col("Dealer", f("dealer"), 1.5), Col("Değerlendiren", f("evaluator"), 1.3),
                 Col("Oyun", lambda r: ", ".join(k for k, v in (r.get("games") or {}).items() if v), 1.6),
                 Col("Not", f("notes"), 3, wrap=True), Col("Kaydeden", f("created_by"), 1)]),
    "visitors": Spec(
        "Player Visit", "visitors", module="cashcount", search=["date", "updated_by"], sort=[("date", 1)],
        columns=[Col("Tarih", f("date"), 1), Col("Ziyaretçi", lambda r: _num(r.get("count")), 1, "RIGHT"),
                 Col("Güncelleyen", f("updated_by"), 1.5)]),
    "audit": Spec(
        "Değişiklik Geçmişi", "audit_logs", admin_only=True, date_field="at",
        search=["label", "username", "entity", "action"], sort=[("at", -1)],
        columns=[Col("Zaman", lambda r: (r.get("at") or "")[:19].replace("T", " "), 1.2), Col("Kullanıcı", f("username"), 0.9),
                 Col("Modül", f("entity"), 0.8), Col("İşlem", f("action"), 0.8), Col("Kayıt", f("label"), 3.2, wrap=True),
                 Col("IP", f("ip"), 0.9)]),
    "users": Spec(
        "Kullanıcılar", "users", admin_only=True, date_field="created_at", search=["username", "name", "role"],
        sort=[("username", 1)],
        columns=[Col("Kullanıcı adı", f("username"), 1.2), Col("Ad", f("name"), 1.5), Col("Rol", f("role"), 0.8),
                 Col("Modüller", lambda r: "hepsi" if r.get("role") == "admin" or r.get("modules") is None
                     else ", ".join(r.get("modules") or []), 2.5, wrap=True),
                 Col("Oluşturulma", lambda r: (r.get("created_at") or "")[:10], 1)]),
    "notes": Spec(
        "Kendime Notlar", "personal_notes", module="cctvlog", date_field="note_date", owner_field="owner_id",
        search=["title", "body"], sort=[("pinned", -1), ("note_date", -1), ("note_time", -1)],
        columns=[Col("Tarih", f("note_date"), 0.9), Col("Saat", f("note_time"), 0.6), Col("Başlık", f("title"), 1.8, wrap=True),
                 Col("Önem", lambda r: IMPORTANCE_NAMES.get(r.get("importance"), ""), 0.7),
                 Col("Sabit", lambda r: "Evet" if r.get("pinned") else "", 0.5), Col("Açıklama", f("body"), 4, wrap=True)]),
}
USER_FIELDS = {"_id": 0, "password_hash": 0}


class Filters(BaseModel):
    q: Optional[str] = Field(None, max_length=200)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    month: Optional[str] = None
    year: Optional[str] = None
    category: Optional[str] = None


class ReportEmail(BaseModel):
    to: List[mailer.Address] = Field(..., min_length=1, max_length=20)
    cc: List[mailer.Address] = Field(default_factory=list, max_length=20)
    subject: str = Field(..., min_length=1, max_length=200)
    message: str = Field("", max_length=5000)
    filters: Filters = Field(default_factory=Filters)


def check_filters(fl: Filters):
    for v in (fl.date_from, fl.date_to):
        if v and not DATE_RE.match(v):
            raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG biçiminde olmalı")
    if fl.month and not MONTH_RE.match(fl.month):
        raise HTTPException(status_code=400, detail="Ay YYYY-AA biçiminde olmalı")
    if fl.year and not re.fullmatch(r"\d{4}", fl.year):
        raise HTTPException(status_code=400, detail="Yıl YYYY biçiminde olmalı")
    if fl.category and fl.category not in CATEGORY_NAMES:
        raise HTTPException(status_code=400, detail="Geçersiz log kategorisi")


def build_query(kind: str, spec: Spec, fl: Filters, current: dict) -> dict:
    flt: dict = {}
    if spec.date_field and (fl.date_from or fl.date_to):
        cond = {}
        if fl.date_from:
            cond["$gte"] = fl.date_from
        if fl.date_to:  # timestamps (2026-11-30T10:00…) still belong to their day
            cond["$lte"] = fl.date_to + ("T99" if spec.date_field in ("at", "created_at") else "")
        flt[spec.date_field] = cond
    elif spec.date_field and fl.month:
        flt[spec.date_field] = {"$regex": f"^{re.escape(fl.month)}"}
    if fl.q and fl.q.strip():
        rx = {"$regex": re.escape(fl.q.strip()), "$options": "i"}
        flt["$or"] = [{name: rx} for name in spec.search]
    if kind == "logs" and fl.category:
        flt["category"] = fl.category
    if spec.owner_field:
        flt[spec.owner_field] = current["id"]
    return flt


def describe(kind: str, fl: Filters) -> str:
    parts = []
    if fl.date_from or fl.date_to:
        parts.append(f"Tarih: {fl.date_from or '…'} – {fl.date_to or '…'}")
    elif fl.month:
        parts.append(f"Ay: {fl.month}")
    if kind == "logs" and fl.category:
        parts.append(f"Kategori: {CATEGORY_NAMES[fl.category]}")
    if fl.q and fl.q.strip():
        parts.append(f"Arama: “{fl.q.strip()}”")
    return " · ".join(parts) or "Filtre yok (bütün kayıtlar)"


class _NumberedCanvas(rl_canvas.Canvas):
    """Writes "Sayfa X / Y" once the number of pages is known."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self.setFont("TR", 7.5)
            self.setFillColor(MUTED)
            self.drawRightString(self._pagesize[0] - 12 * mm, 8 * mm, f"Sayfa {self._pageNumber} / {total}")
            super().showPage()
        super().save()


def table_pdf(title: str, subtitle: str, columns: List[Col], rows: List[dict], made_by: str, truncated: bool) -> bytes:
    buf = BytesIO()
    page = landscape(A4)
    made_at = datetime.now().strftime("%d.%m.%Y %H:%M")

    def decorate(c, doc):
        c.saveState()
        top = page[1] - 10 * mm
        if LOGO.is_file():
            c.drawImage(str(LOGO), 12 * mm, top - 13 * mm, width=13 * mm, height=13 * mm, mask="auto")
        c.setFillColor(GOLD)
        c.setFont("TR-Bold", 7.5)
        c.drawString(28 * mm, top - 3.5 * mm, "CCTV NEXUS · OPERATIONS SYSTEM")
        c.setFillColor(NAVY)
        c.setFont("TR-Bold", 15)
        c.drawString(28 * mm, top - 9.5 * mm, title)
        c.setFont("TR", 8)
        c.setFillColor(MUTED)
        c.drawString(28 * mm, top - 13.5 * mm, subtitle[:160])
        c.drawRightString(page[0] - 12 * mm, top - 3.5 * mm, f"Oluşturan: {made_by}")
        c.drawRightString(page[0] - 12 * mm, top - 7.5 * mm, f"Tarih: {made_at}")
        c.drawRightString(page[0] - 12 * mm, top - 11.5 * mm, f"Kayıt sayısı: {len(rows)}{' (ilk ' + str(MAX_ROWS) + ')' if truncated else ''}")
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.8)
        c.line(12 * mm, top - 16 * mm, page[0] - 12 * mm, top - 16 * mm)
        c.setFont("TR", 7.5)
        c.setFillColor(MUTED)
        c.drawString(12 * mm, 8 * mm, f"CCTV NEXUS · {title}")
        c.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=30 * mm,
                            bottomMargin=15 * mm, title=title, author="CCTV NEXUS")
    cell = ParagraphStyle("cell", fontName="TR", fontSize=7.6, leading=9.4, textColor=NAVY)
    cell_r = ParagraphStyle("cellr", parent=cell, alignment=2)
    head = ParagraphStyle("head", fontName="TR-Bold", fontSize=7.4, leading=9, textColor=colors.white)
    width = page[0] - 24 * mm
    total_w = sum(c.weight for c in columns)
    widths = [width * c.weight / total_w for c in columns]

    def esc(s):
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")

    # Plain cells are cut to what fits their column (about 3.9 points per character at 7.6 pt)
    limits = [max(4, int((w - 6) / 3.9)) for w in widths]

    def plain(text, limit):
        text = (text or "").replace("\n", " ")
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def value(c, i, r):
        text = c.value(r) or ""
        # A wrapping column needs a Paragraph only when its text does not fit on one line
        if c.wrap and (len(text) > limits[i] or "\n" in text):
            return Paragraph(esc(text), cell_r if c.align == "RIGHT" else cell)
        return plain(text, limits[i])

    data = [[Paragraph(esc(c.label), head) for c in columns]]
    for r in rows:
        data.append([value(c, i, r) for i, c in enumerate(columns)])
    if len(data) == 1:
        data.append(["Bu filtrelerle kayıt yok."] + [""] * (len(columns) - 1))
    # LongTable lays out thousands of rows in linear time; the header repeats on every page
    t = LongTable(data, colWidths=widths, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("LINEBELOW", (0, 0), (-1, 0), 1.2, GOLD),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 1), (-1, -1), 0.25, GRID),
             ("FONTNAME", (0, 1), (-1, -1), "TR"), ("FONTSIZE", (0, 1), (-1, -1), 7.6),
             ("TEXTCOLOR", (0, 1), (-1, -1), NAVY), ("LEADING", (0, 1), (-1, -1), 9.4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    style += [("ALIGN", (i, 1), (i, -1), "RIGHT") for i, c in enumerate(columns) if c.align == "RIGHT" and not c.wrap]
    style += [("BACKGROUND", (0, i), (-1, i), ZEBRA) for i in range(2, len(data), 2)]
    if len(rows) == 0:
        style.append(("SPAN", (0, 1), (-1, 1)))
    t.setStyle(TableStyle(style))
    doc.build([Spacer(1, 2 * mm), t], onFirstPage=decorate, onLaterPages=decorate, canvasmaker=_NumberedCanvas)
    return buf.getvalue()


def build_router(db, get_current_user, user_allowed, audit, manager_pdf=None, stats_pdf=None) -> APIRouter:
    router = APIRouter(prefix="/api/reports")

    def spec_for(kind: str, current: dict) -> Spec:
        spec = SPECS.get(kind)
        if not spec and kind not in ("manager-shifts", "incident-stats"):
            raise HTTPException(status_code=404, detail="Böyle bir rapor yok")
        if kind == "manager-shifts":
            if not user_allowed(current, "manager"):
                raise HTTPException(status_code=403, detail="Bu modüle erişim yetkiniz yok")
            return None
        if kind == "incident-stats":
            if current.get("role") != "admin":
                raise HTTPException(status_code=403, detail="Bu rapor yalnızca yöneticiler içindir")
            return None
        if spec.admin_only and current.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Bu rapor yalnızca yöneticiler içindir")
        if spec.module and not user_allowed(current, spec.module):
            raise HTTPException(status_code=403, detail="Bu modüle erişim yetkiniz yok")
        return spec

    async def make(kind: str, fl: Filters, current: dict) -> tuple[bytes, str, str]:
        check_filters(fl)
        spec = spec_for(kind, current)
        if kind == "incident-stats":  # the statistics report of the Statistics screen
            if not fl.year:
                raise HTTPException(status_code=400, detail="İstatistik raporu için yıl seçin")
            pdf = await stats_pdf(fl.year, fl.month, current)
            scope = fl.month or fl.year
            return pdf, f"incident_istatistik_{scope}.pdf", f"Incident İstatistikleri · {scope}"
        if spec is None:  # Manager Takip: the monthly roster
            if not fl.month:
                raise HTTPException(status_code=400, detail="Manager Takip raporu için ay seçin")
            pdf = await manager_pdf(fl.month)
            return pdf, f"manager_takip_{fl.month}.pdf", f"Manager Takip · {fl.month}"
        query = build_query(kind, spec, fl, current)
        proj = USER_FIELDS if spec.collection == "users" else {"_id": 0, "tables": 0} if spec.collection == "cash_counts" else {"_id": 0}
        rows = await db[spec.collection].find(query, proj).sort(spec.sort).to_list(MAX_ROWS + 1)
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        title = spec.title + (f" · {CATEGORY_NAMES[fl.category]}" if kind == "logs" and fl.category else "")
        pdf = await asyncio.to_thread(table_pdf, title, describe(kind, fl), spec.columns, rows,
                                      current.get("username", ""), truncated)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return pdf, f"{kind}_{stamp}.pdf", title

    @router.get("/{kind}/pdf")
    async def report_pdf(kind: str, q: Optional[str] = Query(None, max_length=200), date_from: Optional[str] = None,
                         date_to: Optional[str] = None, month: Optional[str] = None, category: Optional[str] = None,
                         year: Optional[str] = None, current=Depends(get_current_user)):
        fl = Filters(q=q, date_from=date_from, date_to=date_to, month=month, category=category, year=year)
        pdf, name, _title = await make(kind, fl, current)
        return StreamingResponse(BytesIO(pdf), media_type="application/pdf",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/{kind}/email")
    async def report_email(kind: str, body: ReportEmail, current=Depends(get_current_user)):
        cfg = mailer.config()
        if not cfg["enabled"]:
            raise HTTPException(status_code=503, detail=cfg["problem"])
        pdf, name, title = await make(kind, body.filters, current)
        try:
            msg_id = await asyncio.to_thread(mailer.send, [str(x) for x in body.to], body.subject, body.message,
                                             [(name, pdf, "application/pdf")], [str(x) for x in body.cc])
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"E-posta gönderilemedi: {str(e)[:200]}")
        await db.email_logs.insert_one({
            "id": str(uuid.uuid4()), "to": [str(x) for x in body.to], "cc": [str(x) for x in body.cc],
            "subject": body.subject, "kind": f"report:{kind}", "record_id": None, "attachment": name,
            "sent_by": current.get("username", ""), "result_id": msg_id, "transport": cfg["transport"],
            "sent_at": datetime.now(timezone.utc).isoformat()})
        await audit("email", name, "send", current, f"{title} raporu e-postayla gönderildi · {len(body.to) + len(body.cc)} alıcı")
        return {"ok": True, "attachment": name}

    return router
