#!/usr/bin/env python3
"""Render Research/project-1-milestone-report.pdf with canvas-like layout."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

OUT = Path(__file__).resolve().parent / "project-1-milestone-report.pdf"

# Neutral palette close to a clean product report (readable in print + screen)
INK = colors.HexColor("#1a1a1a")
MUTED = colors.HexColor("#5c5c5c")
RULE = colors.HexColor("#e5e5e5")
SURFACE = colors.HexColor("#f6f6f6")
ACCENT = colors.HexColor("#2563eb")
SUCCESS = colors.HexColor("#166534")
SUCCESS_BG = colors.HexColor("#ecfdf3")
INFO_BG = colors.HexColor("#eff6ff")
WARN_BG = colors.HexColor("#fff7ed")
CARD_BORDER = colors.HexColor("#e2e8f0")


class HRule(Flowable):
    def __init__(self, width: float, stroke=RULE, thickness: float = 0.8):
        super().__init__()
        self.width = width
        self.stroke = stroke
        self.thickness = thickness
        self.height = 8

    def draw(self) -> None:
        self.canv.setStrokeColor(self.stroke)
        self.canv.setLineWidth(self.thickness)
        self.canv.line(0, 4, self.width, 4)


class StatCard(Flowable):
    def __init__(self, value: str, label: str, width: float, height: float = 52):
        super().__init__()
        self.value = value
        self.label = label
        self.width = width
        self.height = height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(SURFACE)
        c.setStrokeColor(CARD_BORDER)
        c.setLineWidth(0.8)
        c.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=1)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 16)
        c.drawCentredString(self.width / 2, 28, self.value)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 8)
        c.drawCentredString(self.width / 2, 12, self.label)


class Pill(Flowable):
    def __init__(self, text: str, active: bool = False):
        super().__init__()
        self.text = text
        self.active = active
        self.height = 18
        self.width = max(72, len(text) * 6.2 + 18)

    def draw(self) -> None:
        c = self.canv
        if self.active:
            c.setFillColor(INK)
            c.setStrokeColor(INK)
            text_color = colors.white
        else:
            c.setFillColor(SURFACE)
            c.setStrokeColor(CARD_BORDER)
            text_color = INK
        c.setLineWidth(0.8)
        c.roundRect(0, 0, self.width, self.height, 9, fill=1, stroke=1)
        c.setFillColor(text_color)
        c.setFont("Helvetica", 8)
        c.drawCentredString(self.width / 2, 5.5, self.text)


def _wrap_words(text: str, max_chars: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        trial = f"{line} {word}".strip()
        if len(trial) > max_chars and line:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


class Callout(Flowable):
    def __init__(self, title: str, body: str, width: float, tone: str = "info"):
        super().__init__()
        self.title = title
        self.body = body
        self.width = width
        self.bg = {"info": INFO_BG, "success": SUCCESS_BG, "warn": WARN_BG}.get(
            tone, SURFACE
        )
        self._lines = _wrap_words(body, max(40, int(width / 5.6)))
        self.height = 34 + 11 * len(self._lines)

    def wrap(self, availWidth, availHeight):
        self.width = min(self.width, availWidth)
        self._lines = _wrap_words(self.body, max(40, int(self.width / 5.6)))
        self.height = 34 + 11 * len(self._lines)
        return self.width, self.height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(self.bg)
        c.setStrokeColor(CARD_BORDER)
        c.setLineWidth(0.8)
        c.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=1)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(12, self.height - 14, self.title)
        text_obj = c.beginText(12, self.height - 28)
        text_obj.setFont("Helvetica", 8)
        text_obj.setFillColor(MUTED)
        text_obj.setLeading(11)
        for line in self._lines:
            text_obj.textLine(line)
        c.drawText(text_obj)


def styles():
    base = getSampleStyleSheet()
    return {
        "h1": ParagraphStyle(
            "H1",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=20,
            textColor=INK,
            spaceAfter=6,
            leading=24,
        ),
        "h2": ParagraphStyle(
            "H2",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=13,
            textColor=INK,
            spaceBefore=4,
            spaceAfter=8,
            leading=16,
        ),
        "h3": ParagraphStyle(
            "H3",
            parent=base["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            textColor=INK,
            spaceBefore=2,
            spaceAfter=4,
            leading=13,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9.5,
            textColor=INK,
            leading=13,
            spaceAfter=6,
        ),
        "muted": ParagraphStyle(
            "Muted",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            textColor=MUTED,
            leading=12,
            spaceAfter=6,
        ),
        "caption": ParagraphStyle(
            "Caption",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=8,
            textColor=MUTED,
            leading=10,
            spaceBefore=2,
            spaceAfter=8,
        ),
        "cell": ParagraphStyle(
            "Cell",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=8,
            textColor=INK,
            leading=10,
        ),
        "cell_muted": ParagraphStyle(
            "CellMuted",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=8,
            textColor=MUTED,
            leading=10,
        ),
        "th": ParagraphStyle(
            "TH",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=8,
            textColor=MUTED,
            leading=10,
        ),
        "card_title": ParagraphStyle(
            "CardTitle",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            textColor=INK,
            leading=12,
            spaceAfter=4,
        ),
        "footer": ParagraphStyle(
            "Footer",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            textColor=MUTED,
            alignment=TA_CENTER,
        ),
    }


def styled_table(headers, rows, col_widths, emphasize_last_ok=False):
    s = styles()
    data = [[Paragraph(h, s["th"]) for h in headers]]
    for row in rows:
        data.append([Paragraph(str(cell), s["cell"]) for cell in row])

    table = Table(data, colWidths=col_widths, repeatRows=1)
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), SURFACE),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, 0), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, CARD_BORDER),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, RULE),
        ("BOX", (0, 0), (-1, -1), 0.8, CARD_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE]),
    ]
    if emphasize_last_ok:
        for i, row in enumerate(rows, start=1):
            if str(row[-1]).lower() == "yes":
                style_cmds.append(("TEXTCOLOR", (-1, i), (-1, i), SUCCESS))
                style_cmds.append(("FONTNAME", (-1, i), (-1, i), "Helvetica-Bold"))
    table.setStyle(TableStyle(style_cmds))
    return table


def card_block(title: str, body_paras: list[str], width: float):
    s = styles()
    inner = [Paragraph(title, s["card_title"])]
    for p in body_paras:
        inner.append(Paragraph(p, s["muted"]))
    inner_table = Table([[inner]], colWidths=[width - 16])
    inner_table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    wrapper = Table([[inner_table]], colWidths=[width])
    wrapper.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.8, CARD_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return wrapper


def build() -> None:
    s = styles()
    page_w, page_h = letter
    margin = 0.7 * inch
    content_w = page_w - 2 * margin

    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=letter,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title="Project 1 — Local exchange report",
        author="Quantitative Trading Ecosystem",
    )

    story: list = []

    # Header
    story.append(Paragraph("Project 1 — Local exchange report", s["h1"]))
    story.append(
        Paragraph(
            "Simulated JPM continuous book through milestones 1–8. "
            "Scripted participants stress the path; same seed replays the same history.",
            s["muted"],
        )
    )

    # Pills row
    pills = [
        Pill("8 / 8 milestones done", active=True),
        Pill("Instrument: JPM"),
        Pill("Benchmark session: 3000 ms"),
        Pill("All runs reconciled"),
    ]
    gap = 6
    pill_row = Table(
        [pills],
        colWidths=[p.width + gap for p in pills],
    )
    pill_row.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), gap),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(Spacer(1, 8))
    story.append(pill_row)
    story.append(Spacer(1, 12))

    # Stat cards
    stat_w = (content_w - 18) / 4
    stats = Table(
        [[
            StatCard("0", "Rejected orders (all runs)", stat_w),
            StatCard("5/5", "Scenarios reconciled", stat_w),
            StatCard("1,200", "Peak accepts (heavy)", stat_w),
            StatCard("11,231", "Peak volume (heavy)", stat_w),
        ]],
        colWidths=[stat_w + 6] * 4,
    )
    stats.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(stats)
    story.append(Spacer(1, 10))
    story.append(HRule(content_w))

    # What was built
    story.append(Paragraph("What was built", s["h2"]))
    story.append(
        Paragraph(
            "A local discrete-event exchange: <b>validate → match (price-time) → "
            "update cash/positions → publish events</b>. The controller owns simulated "
            "time; participants only act on wake. Market data publishes full-book "
            "snapshots (on demand and every 10 clock cycles) plus required increments "
            "for rebuild. Diagnostics write mid/spread, depth, and volume plots via "
            "<font face='Courier' size='8'>experiments/run_scenario.py</font>.",
            s["body"],
        )
    )

    milestones = [
        ["M1", "Exchange rulebook"],
        ["M2", "Order book"],
        ["M3", "Matching engine"],
        ["M4", "Gateway + accounts"],
        ["M5", "Simulation controller"],
        ["M6", "Market data + replay"],
        ["M7", "Scripted participants"],
        ["M8", "Diagnostics + stress"],
    ]
    left = milestones[:4]
    right = milestones[4:]
    ms_rows = []
    for i in range(4):
        ms_rows.append(
            [
                Paragraph(f"<b>{left[i][0]}</b>  {left[i][1]}", s["cell"]),
                Paragraph(f"<b>{right[i][0]}</b>  {right[i][1]}", s["cell"]),
            ]
        )
    ms_table = Table(ms_rows, colWidths=[content_w / 2 - 4, content_w / 2 - 4])
    ms_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.8, CARD_BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(ms_table)
    story.append(Spacer(1, 8))
    story.append(HRule(content_w))

    # How a run works
    story.append(Paragraph("How a run works", s["h2"]))
    card_w = (content_w - 16) / 3
    run_cards = Table(
        [[
            card_block(
                "1. Configure",
                [
                    "Load scenario YAML (seed, session length, snapshot cadence, "
                    "buyer/seller/noise knobs) plus project Config/ for cash, tick, symbol."
                ],
                card_w,
            ),
            card_block(
                "2. Simulate",
                [
                    "Register scripted agents, wake them on the seeded clock, apply "
                    "submits/cancels through the gateway before the next same-t wake."
                ],
                card_w,
            ),
            card_block(
                "3. Inspect",
                [
                    "Event history, market-data feed, account reconcile, summary "
                    "metrics, and three diagnostic plots. Same seed → identical replay."
                ],
                card_w,
            ),
        ]],
        colWidths=[card_w + 8] * 3,
    )
    run_cards.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(run_cards)
    story.append(Spacer(1, 8))
    story.append(
        Callout(
            "Participants are infrastructure tools",
            "Buyer, seller, and one noise trader exist to exercise matching, cancels, "
            "and partial fills—not to demonstrate trading alpha. Agentic agents and "
            "feed-only observation are deferred to a later project.",
            content_w,
            tone="info",
        )
    )
    story.append(Spacer(1, 8))
    story.append(HRule(content_w))

    # Trading snippet
    story.append(Paragraph("Trading activity snippet", s["h2"]))
    story.append(
        Paragraph(
            "Real event log from <b>baseline (seed 123)</b>, first ~60 ms of simulated "
            "time. Wake order at t=0 was the seeded permute: <b>Seller1 → Noise1 → Buyer1</b>. "
            "Each wake’s submits are applied before the next agent wakes.",
            s["muted"],
        )
    )

    snippet_headers = ["Seq", "t (ms)", "Event", "Detail"]
    snippet_rows = [
        ["1", "0", "Wake", "Seller1"],
        ["2", "0", "SubmitOrder", "Seller1 sell 8 @ 100"],
        ["3", "0", "OrderAccepted", "Seller1|JPM|0|1 rests (rem=8)"],
        ["4", "0", "Wake", "Noise1"],
        ["5", "0", "SubmitOrder", "Noise1 sell 4 @ 101"],
        ["6", "0", "OrderAccepted", "Noise1|JPM|0|2 rests (rem=4)"],
        ["7", "0", "Wake", "Buyer1"],
        ["8", "0", "SubmitOrder", "Buyer1 buy 8 @ 100"],
        ["9", "0", "OrderAccepted", "Buyer1|JPM|0|3 filled (rem=0, exe=8)"],
        ["10", "0", "TradeExecuted", "8 @ 100 · resting Seller1 · incoming Buyer1"],
        ["11", "20", "Wake", "Seller1"],
        ["12–13", "20", "Submit → Accept", "Seller1 sell 8 @ 100 rests"],
        ["14", "20", "Wake", "Buyer1"],
        ["15–17", "20", "Buy + Trade", "Buyer1 lifts 8 @ 100 vs new Seller ask"],
        ["18–20", "25", "Noise bid", "Noise1 buy 6 @ 101 rests"],
        ["21–23", "40", "Buyer bid", "Buyer1 buy 8 @ 101 rests"],
        ["24", "40", "Wake", "Seller1"],
        ["25", "40", "SubmitOrder", "Seller1 sell 8 @ 101"],
        ["26", "40", "OrderAccepted", "Seller1|JPM|40|8 filled (walked two bids)"],
        ["27", "40", "TradeExecuted", "6 @ 101 vs Noise1 bid (exhausts level)"],
        ["28", "40", "TradeExecuted", "2 @ 101 vs Buyer1 bid (partial remaining)"],
    ]
    story.append(
        styled_table(
            snippet_headers,
            snippet_rows,
            [0.55 * inch, 0.55 * inch, 1.15 * inch, content_w - 2.25 * inch],
        )
    )
    story.append(
        Paragraph(
            "Source: baseline event history · seed 123 · wakes tightened to 20–25 ms "
            "for a readable early window",
            s["caption"],
        )
    )

    story.append(Paragraph("Walkthrough", s["h3"]))
    half = (content_w - 12) / 2
    walk = Table(
        [[
            card_block(
                "t = 0 — liquidity then a lift",
                [
                    "Seller1 posts an ask of 8 @ 100; Noise1 posts a worse ask 4 @ 101. "
                    "Both rest because nothing is on the bid yet.",
                    "Buyer1 then submits buy 8 @ 100. Publish order is fixed: "
                    "<b>OrderAccepted</b> (incoming fully filled) then "
                    "<b>TradeExecuted</b> for 8 @ 100 — the resting order’s price.",
                    "After this print, best ask is Noise1 @ 101; Seller1’s level is gone.",
                ],
                half,
            ),
            card_block(
                "t = 40 — one sell, two prints",
                [
                    "By t=40 the book has resting bids: Noise1 6 @ 101 and Buyer1 8 @ 101 "
                    "(price-time: Noise arrived earlier at t=25).",
                    "Seller1 sells 8 @ 101. Matching walks the bid book: first 6 vs Noise1 "
                    "(level cleared), then 2 vs Buyer1 (bid left with rem=6).",
                    "One incoming order → two TradeExecuted events — the same walk rule "
                    "used when aggressive orders cross multiple resting levels.",
                ],
                half,
            ),
        ]],
        colWidths=[half + 12, half],
    )
    walk.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (0, 0), 12),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(walk)
    story.append(Spacer(1, 8))
    story.append(
        Callout(
            "What this snippet proves",
            "Same-timestamp wakes are ordered by the seeded permute; each agent’s orders "
            "hit the live book before the next wake; accepts publish before trades; "
            "execution price is the resting price; multi-level walks emit one trade per fill.",
            content_w,
            tone="info",
        )
    )
    story.append(Spacer(1, 8))
    story.append(HRule(content_w))

    # Scenarios
    story.append(Paragraph("Scenarios", s["h2"]))
    story.append(
        styled_table(
            ["Scenario", "Intent", "Seed", "What you should see"],
            [
                ["baseline", "Balanced flow", "123", "Steady wakes, trades, tight spread, no cancels"],
                ["low_liquidity", "Sparse book", "456", "Fewer wakes/orders; still reconciles"],
                ["heavy_submission", "Submit stress", "501", "Much higher accepts, trades, volume"],
                ["occasional_cancels", "Cancel path", "502", "Non-zero cancel events among resting orders"],
                ["partial_fill_bursts", "Size mismatch", "503", "Many partial fills; large traded volume"],
            ],
            [1.35 * inch, 1.05 * inch, 0.55 * inch, content_w - 2.95 * inch],
        )
    )
    story.append(Spacer(1, 6))
    story.append(HRule(content_w))

    # Benchmark
    story.append(Paragraph("Benchmark results", s["h2"]))
    story.append(
        Paragraph(
            "Fresh runs with <font face='Courier' size='8'>session_length_ms</font> "
            "overridden to <b>3,000</b> for comparable wall time. Default YAML sessions "
            "are 600,000 ms (10 minutes).",
            s["muted"],
        )
    )
    story.append(
        styled_table(
            ["Scenario", "Accepts", "Trades", "Volume", "Partials", "Cancels", "Final BBO", "OK"],
            [
                ["baseline", "120", "79", "434", "41", "0", "97/98", "yes"],
                ["low_liquidity", "24", "16", "42", "0", "0", "99/100", "yes"],
                ["heavy_submission", "1,200", "896", "11,231", "551", "0", "102/103", "yes"],
                ["occasional_cancels", "114", "48", "368", "12", "37", "100/102", "yes"],
                ["partial_fill_bursts", "300", "178", "2,808", "77", "0", "102/—", "yes"],
            ],
            [
                1.3 * inch,
                0.65 * inch,
                0.55 * inch,
                0.65 * inch,
                0.6 * inch,
                0.6 * inch,
                0.7 * inch,
                0.4 * inch,
            ],
            emphasize_last_ok=True,
        )
    )
    story.append(Spacer(1, 8))

    story.append(Paragraph("How to read the results", s["h3"]))
    story.append(
        Paragraph(
            "<b>baseline vs low_liquidity:</b> Wider wake intervals cut activity ~5× "
            "(120 → 24 accepts) while the book still clears with spread 1 and full reconcile.",
            s["body"],
        )
    )
    story.append(
        Paragraph(
            "<b>heavy_submission:</b> 10× wake rate vs baseline → 1,200 accepts and 11k+ "
            "share volume. Stresses gateway, matcher, and market-data cadence "
            "(61 snapshots / 600 increments in 3s of sim time).",
            s["body"],
        )
    )
    story.append(
        Paragraph(
            "<b>occasional_cancels:</b> Only scenario with cancel events (37). Confirms "
            "cancel path updates book, reserves, and the incremental feed.",
            s["body"],
        )
    )
    story.append(
        Paragraph(
            "<b>partial_fill_bursts:</b> Large aggressive sizes vs smaller resting "
            "liquidity → 77 partial fills and high volume. Final ask empty (one-sided book) "
            "is an expected end state after the burst, not an error.",
            s["body"],
        )
    )
    story.append(
        Paragraph(
            "<b>Zero rejects across all five runs:</b> Scripted agents stay inside tick, "
            "quantity, and buying-power rules for this harness.",
            s["body"],
        )
    )

    story.append(Spacer(1, 10))
    story.append(HRule(content_w))
    story.append(
        Paragraph(
            "Deferred (not in Project 1 completion): fees, position limits, LULD open "
            "questions, auctions, latency model, agentic participants, feed-only observation. "
            "Re-run: <font face='Courier' size='7.5'>cd Market &amp;&amp; "
            ".venv/bin/python experiments/run_scenario.py baseline --session-ms 3000</font>",
            s["caption"],
        )
    )

    def _footer(canvas, _doc):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.6)
        canvas.line(margin, 0.45 * inch, page_w - margin, 0.45 * inch)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, 0.28 * inch, "Project 1 — Local exchange report")
        canvas.drawRightString(
            page_w - margin, 0.28 * inch, f"Page {_doc.page}"
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    build()
