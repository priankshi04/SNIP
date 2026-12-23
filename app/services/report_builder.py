"""
Builds the content of a report (FR-RP2, FR-RP5, FR-RP7). Pure functions of (database session, report row): the
caller decides WHO the session belongs to.

The worker runs these queries with a session that carries the REQUESTER's identity, so row-level security answers
"what may this person see" exactly as it does for the screens (FR-RP5): a Viewer's report covers their workspaces
and unexpired shares only, and the data of another company or another workspace is simply not there to be read.

Two kinds:
    analytics     clicks in a date range for the links the requester can see (PDF with charts + tables, or CSV)
    links_export  the links list itself with total clicks (CSV); the Links and Shared-with-me screens use it (FR-RP7)
"""
import csv
import io
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.models.link import Link
from app.models.click import Click
from app.models.report import Report
from app.models.workspace import Workspace

MAX_LINK_ROWS = 100_000          # a report is a summary, not a database dump
TOP_LINKS = 15
TOP_ITEMS = 8


def _safe(value) -> str:
    """Spreadsheet formula-injection guard for text we did not write."""
    value = "" if value is None else str(value)
    return ("'" + value) if value and value[0] in "=+-@\t\r" else value


def _bounds(report: Report) -> tuple[datetime, datetime]:
    start = datetime.combine(report.range_start, time.min, tzinfo=timezone.utc)
    end = datetime.combine(report.range_end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return start, end


def _visible_links(db: Session, report: Report):
    query = db.query(Link).filter(Link.tenant_id == report.tenant_id, Link.deleted_at.is_(None))
    if report.workspace_id:
        query = query.filter(Link.workspace_id == report.workspace_id)
    return query


def scope_label(db: Session, report: Report) -> str:
    if report.workspace_id:
        name = db.query(Workspace.name).filter(Workspace.id == report.workspace_id).scalar()
        return f"Workspace: {name or 'a workspace you can see'}"
    return "Everything you can see"


def collect(db: Session, report: Report, progress=lambda pct: None) -> dict:
    """Numbers for an analytics report. ``progress`` is called with a percentage as the work moves on."""
    start, end = _bounds(report)
    links = _visible_links(db, report).all()
    ids = [l.id for l in links]
    progress(20)

    by_link: dict = {}
    series: dict[str, int] = {}
    referrers: list = []
    devices: list = []
    total = unique = 0
    if ids:
        base = [Click.link_id.in_(ids), Click.is_bot.is_(False), Click.clicked_at >= start, Click.clicked_at < end]
        for link_id, n, u, first, last in db.query(
            Click.link_id, func.count(), func.count(func.distinct(Click.ip_hash)),
            func.min(Click.clicked_at), func.max(Click.clicked_at),
        ).filter(*base).group_by(Click.link_id).all():
            by_link[link_id] = {"clicks": n, "unique": u, "first": first, "last": last}
        progress(40)
        total = sum(v["clicks"] for v in by_link.values())
        unique = db.query(func.count(func.distinct(Click.ip_hash))).filter(*base).scalar() or 0
        day = func.date_trunc("day", Click.clicked_at)
        series = {d.date().isoformat(): n for d, n in db.query(day, func.count()).filter(*base).group_by(day).all()}
        progress(55)

        def top(column):
            rows = (db.query(column, func.count().label("n")).filter(*base).group_by(column)
                    .order_by(text("n DESC")).limit(TOP_ITEMS).all())
            return [(name or "Direct / unknown", n) for name, n in rows]

        referrers, devices = top(Click.referrer), top(Click.device)
    progress(65)

    days = []
    d = report.range_start
    while d <= report.range_end:
        days.append((d.isoformat(), series.get(d.isoformat(), 0)))
        d += timedelta(days=1)

    ws_names = {w.id: w.name for w in db.query(Workspace).filter(Workspace.tenant_id == report.tenant_id).all()}
    rows = []
    for link in links:
        s = by_link.get(link.id, {"clicks": 0, "unique": 0, "first": None, "last": None})
        rows.append({
            "short_code": link.short_code, "title": link.title or "", "destination": link.destination_url,
            "workspace": ws_names.get(link.workspace_id, ""), **s,
        })
    rows.sort(key=lambda r: (-r["clicks"], r["short_code"]))
    return {
        "scope": scope_label(db, report), "start": report.range_start, "end": report.range_end,
        "links_count": len(links), "total_clicks": total, "unique_visitors": unique,
        "days": days, "links": rows[:MAX_LINK_ROWS], "top_links": rows[:TOP_LINKS],
        "referrers": referrers, "devices": devices,
    }


def collect_links_export(db: Session, report: Report) -> dict:
    """The links the requester can see, with total clicks to date (FR-RP7)."""
    links = _visible_links(db, report).order_by(Link.created_at.desc()).limit(MAX_LINK_ROWS).all()
    ids = [l.id for l in links]
    counts = {}
    if ids:
        counts = dict(db.query(Click.link_id, func.count()).filter(
            Click.link_id.in_(ids), Click.is_bot.is_(False)).group_by(Click.link_id).all())
    ws_names = {w.id: w.name for w in db.query(Workspace).filter(Workspace.tenant_id == report.tenant_id).all()}
    owners = dict(db.execute(text("SELECT id, full_name FROM public.users WHERE tenant_id = :t"),
                             {"t": report.tenant_id}).all()) if ids else {}
    return {"scope": scope_label(db, report), "rows": [{
        "short_code": l.short_code, "title": l.title or "", "destination": l.destination_url,
        "workspace": ws_names.get(l.workspace_id, ""), "owner": owners.get(l.created_by, ""),
        "tags": ", ".join(l.tags or []), "created_at": l.created_at, "clicks": int(counts.get(l.id, 0)),
    } for l in links]}


# ------------------------------------------------------------------ CSV
def render_csv(data: dict) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    if "rows" in data:                                           # links_export
        w.writerow(["short_code", "title", "destination", "workspace", "owner", "tags", "created_at_utc", "total_clicks"])
        for r in data["rows"]:
            w.writerow([r["short_code"], _safe(r["title"]), _safe(r["destination"]), _safe(r["workspace"]),
                        _safe(r["owner"]), _safe(r["tags"]), r["created_at"].isoformat(), r["clicks"]])
    else:                                                        # analytics
        w.writerow(["short_code", "title", "destination", "workspace", "clicks", "unique_visitors",
                    "first_click_utc", "last_click_utc"])
        for r in data["links"]:
            w.writerow([r["short_code"], _safe(r["title"]), _safe(r["destination"]), _safe(r["workspace"]),
                        r["clicks"], r["unique"], r["first"].isoformat() if r["first"] else "",
                        r["last"].isoformat() if r["last"] else ""])
    return out.getvalue().encode("utf-8-sig")                    # BOM so Excel opens it as UTF-8


# ------------------------------------------------------------------ PDF (reportlab)
def render_pdf(data: dict, requester_name: str, generated_at: datetime) -> bytes:
    from reportlab.graphics.charts.barcharts import HorizontalBarChart
    from reportlab.graphics.charts.lineplots import LinePlot
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    indigo = colors.HexColor("#4f46e5")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title="Snip click report", author="Snip")
    esc = lambda v: (str(v) or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    story = [
        Paragraph("Snip - click report", styles["Title"]),
        Paragraph(f"{esc(data['scope'])}<br/>{data['start']:%d %b %Y} to {data['end']:%d %b %Y} (UTC)<br/>"
                  f"Requested by {esc(requester_name)} on {generated_at:%d %b %Y %H:%M} UTC", styles["Normal"]),
        Spacer(1, 6 * mm),
    ]

    kpi = Table([["Clicks", "Unique visitors", "Links in scope"],
                 [f"{data['total_clicks']:,}", f"{data['unique_visitors']:,}", f"{data['links_count']:,}"]],
                colWidths=[55 * mm] * 3)
    kpi.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, 0), 9), ("TEXTCOLOR", (0, 0), (-1, 0), colors.grey),
                             ("FONTSIZE", (0, 1), (-1, 1), 20), ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                             ("BOX", (0, 0), (-1, -1), 0.5, colors.lightgrey),
                             ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                             ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 1), (-1, 1), 8),
                             ("BOTTOMPADDING", (0, 1), (-1, 1), 8)]))
    story += [kpi, Spacer(1, 6 * mm), Paragraph("Clicks per day", styles["Heading2"])]

    days = data["days"]
    line = Drawing(170 * mm, 60 * mm)
    if days and any(n for _, n in days):
        lp = LinePlot()
        lp.x, lp.y, lp.width, lp.height = 12 * mm, 8 * mm, 150 * mm, 48 * mm
        lp.data = [[(i, n) for i, (_, n) in enumerate(days)]]
        lp.lines[0].strokeColor = indigo
        lp.lines[0].strokeWidth = 1.6
        lp.xValueAxis.valueMin, lp.xValueAxis.valueMax = 0, max(len(days) - 1, 1)
        step = max(1, len(days) // 6)
        lp.xValueAxis.valueSteps = list(range(0, len(days), step))
        lp.xValueAxis.labelTextFormat = lambda i: days[int(i)][0][5:] if 0 <= int(i) < len(days) else ""
        lp.yValueAxis.valueMin = 0
        lp.yValueAxis.valueMax = max(n for _, n in days) + 1
        lp.xValueAxis.labels.fontSize = lp.yValueAxis.labels.fontSize = 7
        line.add(lp)
    else:
        line.add(String(10, 28 * mm, "No clicks in this period.", fontSize=10, fillColor=colors.grey))
    story += [line, Spacer(1, 4 * mm), Paragraph("Top links", styles["Heading2"])]

    top = [r for r in data["top_links"] if r["clicks"]][:10]
    if top:
        bars = Drawing(170 * mm, max(30, 9 * len(top)) * mm / 1.6)
        bc = HorizontalBarChart()
        bc.x, bc.y, bc.width, bc.height = 36 * mm, 4 * mm, 120 * mm, bars.height - 8 * mm
        bc.data = [[r["clicks"] for r in reversed(top)]]
        bc.categoryAxis.categoryNames = [("snip.to/" + r["short_code"]) for r in reversed(top)]
        bc.categoryAxis.labels.fontSize = 7
        bc.valueAxis.valueMin = 0
        bc.valueAxis.labels.fontSize = 7
        bc.bars[0].fillColor = indigo
        bars.add(bc)
        story.append(bars)
    story.append(Spacer(1, 3 * mm))

    def table(headers, rows, widths):
        t = Table([headers] + rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                               ("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey), ("ALIGN", (-1, 1), (-1, -1), "RIGHT"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        return t

    p = lambda v, n=46: Paragraph(esc(str(v)[:n]), styles["BodyText"])
    if data["top_links"]:
        story += [Paragraph("Links table", styles["Heading2"]),
                  table(["Link", "Title", "Workspace", "Clicks", "Unique"],
                        [[f"snip.to/{r['short_code']}", p(r["title"] or r["destination"], 34), p(r["workspace"], 18),
                          r["clicks"], r["unique"]] for r in data["top_links"]],
                        [32 * mm, 70 * mm, 36 * mm, 17 * mm, 17 * mm]), Spacer(1, 4 * mm)]
    for heading, rows in (("Top referrers", data["referrers"]), ("Devices", data["devices"])):
        if rows:
            story += [Paragraph(heading, styles["Heading2"]),
                      table([heading.split()[-1].capitalize(), "Clicks"], [[p(n, 60), c] for n, c in rows],
                            [140 * mm, 28 * mm]), Spacer(1, 3 * mm)]
    story.append(Paragraph("Visitors are counted from a one-way hash of the IP address. Bots are excluded.",
                           styles["Italic"]))
    doc.build(story)
    return buf.getvalue()
