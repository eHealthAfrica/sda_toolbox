import io
import math
import os
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from reportlab.lib.colors import Color, HexColor, white
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdf_canvas

from toolbox.job_tracker.classify import is_counted

# What this is: the downloadable PDF behind the Reliability page's "Download
# report" button (GET /jobs/report). It is a pure function of the numbers the
# page already shows: build_report_pdf() takes the dicts that stats.py,
# incidents.py, store.get_recent() and health.readiness() return and gives back
# PDF bytes. It touches no database and no network, so it can be tested on its
# own (tests/test_reliability.py, class ReportEndpoint).
#
# Shape: written to be read in layers. Four slides tell the story in words with
# one idea each (the short version, what happened, where to focus, what we did
# and what is next), each ending on a one-line takeaway. Two appendix slides
# carry the technical detail (crash causes, backend readiness and the full tool
# table) for the people who need it. The narrative helpers (story_lines,
# trend_takeaway, cause_takeaway, attention_tools) are plain functions so the
# wording can be tested without rendering a PDF.
#
# Look: the eHealth Africa slide decks, 16:9 landscape pages. A blue cover; light
# content pages with a small "01 / SECTION" tag, a large title, white cards,
# blue table headers and the eHA logo bottom-left with "Report title | page"
# bottom-right. The decks use Open Sans. If OpenSans-Regular.ttf and
# OpenSans-Bold.ttf are dropped into job_tracker/assets/fonts/ the report uses
# them; otherwise it uses Helvetica, which is built into every PDF reader, so
# nothing has to be installed for the report to work.

PAGE_W, PAGE_H = 720.0, 405.0
MARGIN = 36.0
TITLE = 'SDA Toolbox Reliability Report'

BLUE = HexColor('#0090FC')
INK = HexColor('#111418')
MUTED = HexColor('#4A5560')
BORDER = HexColor('#D5DCE3')
PAGE_BG = HexColor('#FAFCFF')
BLUE_SOFT = HexColor('#CCE9FE')
BLUE_MID = HexColor('#99D3FE')
LIME = HexColor('#EEF5A2')
LIME_EDGE = HexColor('#A9B32E')
RED_SOFT = HexColor('#FBDADB')
RED_EDGE = HexColor('#F4B4B6')
GOOD = HexColor('#38761D')
WARN = HexColor('#B87A00')
CRITICAL = HexColor('#B3261E')
ROW_ALT = HexColor('#F3F8FD')

_ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')
_LOGO_COVER = os.path.join(_ASSETS, 'eha_logo_white.png')
_LOGO_FOOTER = os.path.join(_ASSETS, 'eha_logo.png')
_FONT_DIR = os.path.join(_ASSETS, 'fonts')

CATEGORY_LABELS = {
    'code_error': 'Code error',
    'resource': 'Resource limit',
    'dependency': 'Dependency down',
    'interrupted': 'Interrupted',
    'data_contract': 'Data check failed',
    'user_input': 'Bad input',
}
# Plain-language names for the failure categories. PLAIN_LABELS name a bar in a
# chart; PLAIN_PHRASES finish the sentence "most failures were caused by ...".
PLAIN_LABELS = {
    'code_error': 'Bug in the toolbox',
    'resource': 'Ran out of time or memory',
    'dependency': 'A service was unavailable',
    'interrupted': 'Server restart',
    'data_contract': 'Data check refused the file',
    'user_input': 'Bad input file',
}
PLAIN_PHRASES = {
    'code_error': 'a bug in the toolbox',
    'resource': 'a job running out of time or memory',
    'dependency': 'a service the toolbox relies on (such as the database) being unavailable',
    'interrupted': 'a server restart',
    'data_contract': 'a data check refusing the file',
    'user_input': 'a bad input file',
}
SEVERITY_LABELS = {'sev1': 'High', 'sev2': 'Medium', 'sev3': 'Low'}
WINDOW_LABELS = {7: 'Last 7 days', 30: 'Last 30 days', 90: 'Last 90 days'}

_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


# --- fonts -------------------------------------------------------------------

def _register_fonts() -> tuple[str, str]:
    """(regular, bold) font names. Open Sans when its files are bundled, else Helvetica."""
    regular = os.path.join(_FONT_DIR, 'OpenSans-Regular.ttf')
    bold = os.path.join(_FONT_DIR, 'OpenSans-Bold.ttf')
    if os.path.isfile(regular) and os.path.isfile(bold):
        try:
            if 'OpenSans' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('OpenSans', regular))
                pdfmetrics.registerFont(TTFont('OpenSans-Bold', bold))
            return 'OpenSans', 'OpenSans-Bold'
        except Exception:
            pass  # a damaged font file must not stop the report; fall through
    return 'Helvetica', 'Helvetica-Bold'


# --- formatting (mirrors src/frontend/src/utils/reliability.ts) ---------------

def format_pct(rate: Optional[float], digits: int = 1) -> str:
    return '-' if rate is None else f'{rate * 100:.{digits}f}%'


def format_seconds(seconds: Optional[float]) -> str:
    if seconds is None:
        return '-'
    s = max(0, int(round(seconds)))
    if s < 60:
        return f'{s}s'
    minutes = s // 60
    if minutes < 60:
        return f'{minutes}m'
    hours = minutes // 60
    if hours < 24:
        m = minutes % 60
        return f'{hours}h' if m == 0 else f'{hours}h {m}m'
    days, h = divmod(hours, 24)
    return f'{days}d' if h == 0 else f'{days}d {h}h'


def format_ms(ms: Optional[float]) -> str:
    if ms is None:
        return '-'
    if ms < 1000:
        return f'{round(ms)}ms'
    if ms < 60000:
        return f'{ms / 1000:.{1 if ms < 10000 else 0}f}s'
    if ms < 3600000:
        total = round(ms / 1000)
        m, s = divmod(total, 60)
        return f'{m}m' if s == 0 else f'{m}m {s}s'
    return format_seconds(ms / 1000)


def parse_iso(iso: Optional[str]) -> Optional[datetime]:
    if not iso:
        return None
    try:
        value = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def format_day(iso: Optional[str]) -> str:
    """'2026-10-14T09:30:00+00:00' or '2026-10-14' -> '14 Oct 2026' (UTC)."""
    value = parse_iso(iso)
    if value is None:
        return '-'
    value = value.astimezone(timezone.utc)
    return f'{value.day} {_MONTHS[value.month - 1]} {value.year}'


def format_stamp(iso: Optional[str]) -> str:
    value = parse_iso(iso)
    if value is None:
        return '-'
    value = value.astimezone(timezone.utc)
    return f'{value.day} {_MONTHS[value.month - 1]} {value.year}, {value:%H:%M} UTC'


def rate_tone(rate: Optional[float], target: float) -> Color:
    """Same thresholds as the page: at/above target good, within 3 points warning, else critical."""
    if rate is None:
        return MUTED
    if rate >= target:
        return GOOD
    if rate >= target - 0.03:
        return WARN
    return CRITICAL


def category_label(category: Optional[str]) -> str:
    if not category:
        return 'Uncategorised'
    return CATEGORY_LABELS.get(category, category.replace('_', ' '))


def verdict(overall: dict, target: float, days: int) -> str:
    rate = overall.get('success_rate')
    if rate is None:
        return f'No counted jobs ran in the last {days} days, so there is no success rate to report.'
    gap = (rate - target) * 100
    if rate >= target:
        return (f'The toolbox met its {format_pct(target, 0)} target: {format_pct(rate)} of counted jobs '
                f'succeeded in the last {days} days.')
    return (f'The toolbox missed its {format_pct(target, 0)} target by {abs(gap):.1f} points: '
            f'{format_pct(rate)} of counted jobs succeeded in the last {days} days.')


# --- drawing helpers ----------------------------------------------------------

class _Pen:
    """Wraps the canvas with the font choice and small text helpers."""

    def __init__(self, canv: pdf_canvas.Canvas, regular: str, bold: str):
        self.c = canv
        self.regular = regular
        self.bold = bold
        self.latin_only = regular == 'Helvetica'  # built-in fonts cannot draw every Unicode character

    def clean(self, text: Any) -> str:
        s = '' if text is None else str(text)
        s = ' '.join(s.split())
        if self.latin_only:
            s = s.encode('cp1252', 'replace').decode('cp1252')
        return s

    def width(self, text: str, size: float, bold: bool = False) -> float:
        return stringWidth(text, self.bold if bold else self.regular, size)

    def fit(self, text: Any, size: float, max_w: float, bold: bool = False) -> str:
        s = self.clean(text)
        if self.width(s, size, bold) <= max_w:
            return s
        ellipsis = '...'
        while s and self.width(s + ellipsis, size, bold) > max_w:
            s = s[:-1]
        return (s.rstrip() + ellipsis) if s else ellipsis

    def wrap(self, text: Any, size: float, max_w: float, max_lines: int, bold: bool = False) -> list[str]:
        words = self.clean(text).split(' ')
        lines: list[str] = []
        current = ''
        for word in words:
            trial = f'{current} {word}'.strip()
            if self.width(trial, size, bold) <= max_w:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = self.fit(lines[-1] + ' ...', size, max_w, bold)
        return lines

    def text(self, x: float, y: float, text: Any, size: float = 10, color: Color = INK,
             bold: bool = False, align: str = 'l') -> None:
        c = self.c
        c.setFont(self.bold if bold else self.regular, size)
        c.setFillColor(color)
        s = self.clean(text)
        if align == 'r':
            c.drawRightString(x, y, s)
        elif align == 'c':
            c.drawCentredString(x, y, s)
        else:
            c.drawString(x, y, s)

    def card(self, x: float, y: float, w: float, h: float, fill: Color = white, edge: Color = BORDER,
             radius: float = 6) -> None:
        c = self.c
        c.setFillColor(fill)
        c.setStrokeColor(edge)
        c.setLineWidth(0.75)
        c.roundRect(x, y, w, h, radius, stroke=1, fill=1)


class _Report:
    def __init__(self, buffer: io.BytesIO):
        regular, bold = _register_fonts()
        self.c = pdf_canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H), pageCompression=1)
        self.c.setTitle(TITLE)
        self.c.setAuthor('eHealth Africa')
        self.c.setSubject('SDA Toolbox reliability over the chosen window')
        self.pen = _Pen(self.c, regular, bold)
        self.page = 0
        self.section = 0

    # -- page frames --
    def cover(self, window_label: str, span: str, generated: str) -> None:
        c, pen = self.c, self.pen
        self.page += 1
        c.setFillColor(BLUE)
        c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
        if os.path.isfile(_LOGO_COVER):
            c.drawImage(_LOGO_COVER, MARGIN + 6, PAGE_H - 36 - 52, width=180, height=180 * 267 / 927,
                        mask='auto', preserveAspectRatio=True)
        else:
            pen.text(MARGIN + 6, PAGE_H - 70, 'eHealth Africa', 18, white, bold=True)
        pen.text(MARGIN + 6, 235, 'RELIABILITY REPORT', 10, BLUE_SOFT, bold=True)
        pen.text(MARGIN + 6, 196, 'SDA Toolbox', 40, white, bold=True)
        pen.text(MARGIN + 6, 156, 'Reliability Report', 40, white, bold=True)
        pen.text(MARGIN + 6, 112, f'{window_label}  |  {span}', 14, white)
        pen.text(MARGIN + 6, 44, f'Generated {generated}', 10, BLUE_SOFT)
        c.showPage()

    def content_page(self, title: str, sub: Optional[str] = None, continued: bool = False) -> None:
        """Start a light content page: background, section tag, title, footer."""
        c, pen = self.c, self.pen
        if not continued:
            self.section += 1
        self.page += 1
        c.setFillColor(PAGE_BG)
        c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
        tag = f'{self.section:02d} / {title.upper()}'
        pen.text(MARGIN, PAGE_H - 40, tag + ('  (CONTINUED)' if continued else ''), 8.5, BLUE, bold=True)
        pen.text(MARGIN, PAGE_H - 68, sub or title, 20, INK, bold=True)
        # footer
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.5)
        c.line(MARGIN, 40, PAGE_W - MARGIN, 40)
        if os.path.isfile(_LOGO_FOOTER):
            c.drawImage(_LOGO_FOOTER, MARGIN, 14, width=70, height=70 * 267 / 927, mask='auto',
                        preserveAspectRatio=True)
        else:
            pen.text(MARGIN, 20, 'eHealth Africa', 8, MUTED, bold=True)
        pen.text(PAGE_W - MARGIN, 20, f'{TITLE}  |  {self.page}', 8, MUTED, align='r')

    def end_page(self) -> None:
        self.c.showPage()

    def note(self, text: str, y: float = 280) -> None:
        self.pen.card(MARGIN, y - 18, PAGE_W - 2 * MARGIN, 40, fill=white)
        self.pen.text(MARGIN + 14, y - 2, text, 10, MUTED)

    # -- table with header, zebra rows, pagination by the caller --
    def table(self, top: float, cols: list[tuple[str, float, str]], rows: list[list[Any]],
              row_h: float = 20, size: float = 8.5, tones: Optional[list[list[Optional[Color]]]] = None) -> None:
        """cols = [(heading, width, align)], widths in points summing to the table width."""
        c, pen = self.c, self.pen
        total_w = sum(w for _, w, _ in cols)
        head_h = 22
        c.setFillColor(BLUE)
        c.roundRect(MARGIN, top - head_h, total_w, head_h, 4, stroke=0, fill=1)
        x = MARGIN
        for heading, width, align in cols:
            tx = x + (width - 8 if align == 'r' else 8)
            pen.text(tx, top - 14.5, heading, 8, white, bold=True, align='r' if align == 'r' else 'l')
            x += width
        y = top - head_h
        for index, row in enumerate(rows):
            if index % 2 == 0:
                c.setFillColor(white)
            else:
                c.setFillColor(ROW_ALT)
            c.rect(MARGIN, y - row_h, total_w, row_h, stroke=0, fill=1)
            c.setStrokeColor(BORDER)
            c.setLineWidth(0.4)
            c.line(MARGIN, y - row_h, MARGIN + total_w, y - row_h)
            x = MARGIN
            for col_index, (value, (_, width, align)) in enumerate(zip(row, cols)):
                tone = tones[index][col_index] if tones and tones[index] and col_index < len(tones[index]) else None
                bold = tone is not None
                text = pen.fit(value, size, width - 16, bold)
                tx = x + (width - 8 if align == 'r' else 8)
                pen.text(tx, y - row_h + (row_h - size) / 2 + 1.5, text, size, tone or INK, bold=bold,
                         align='r' if align == 'r' else 'l')
                x += width
            y -= row_h


def _chunks(items: list, size: int) -> Iterable[list]:
    for start in range(0, max(len(items), 1), size):
        yield items[start:start + size]


# --- the words ------------------------------------------------------------------
# These build the sentences the slides show. They only read the dicts, so they
# are tested directly (tests/test_reliability.py).

def plain_label(category: Optional[str]) -> str:
    if not category:
        return 'Uncategorised'
    return PLAIN_LABELS.get(category, category.replace('_', ' '))


def plain_phrase(category: Optional[str]) -> str:
    if not category:
        return 'an unknown cause'
    return PLAIN_PHRASES.get(category, category.replace('_', ' '))


def _count(n: int, noun: str) -> str:
    return f'{n:,} {noun}' if n == 1 else f'{n:,} {noun}s'


def _short_day(iso: Optional[str]) -> str:
    return format_day(iso)[:-5] if iso else '-'


def counted_causes(stats: dict) -> list[dict]:
    """Failure categories that count against the target, biggest first."""
    return sorted((c for c in stats['by_category'] if c['counted']), key=lambda c: -c['count'])


def _days_with_rate(stats: dict) -> list[dict]:
    return [d for d in stats['daily'] if d['success_rate'] is not None]


def attention_tools(stats: dict) -> list[dict]:
    """Tools below the target, or with an open incident, worst first. A tool
    with no counted job (no rate) only appears when it has an open incident."""
    target = stats['target']['success_rate']
    picked = [t for t in stats['by_tool']
              if (t['success_rate'] is not None and t['success_rate'] < target) or t.get('open_incident_id')]
    picked.sort(key=lambda t: (t['success_rate'] if t['success_rate'] is not None else 1.0, -t['failed_counted']))
    return picked


def story_lines(stats: dict) -> list[str]:
    """Up to five sentences that say what the window looked like."""
    overall, target = stats['overall'], stats['target']['success_rate']
    if overall['total'] == 0:
        return ['No jobs ran in this window.']
    lines = [f"{overall['total']:,} jobs ran and {overall['completed']:,} finished successfully."]
    counted = overall['failed_counted']
    causes = counted_causes(stats)
    if counted == 0:
        lines.append('Nothing failed in a way that counts against the target.')
    else:
        top = causes[0] if causes else None
        line = f'{_count(counted, "job")} failed because of the toolbox or the services it relies on.'
        if top and counted:
            line += f" Most ({round(100 * top['count'] / counted)}%) were caused by {plain_phrase(top['category'])}."
        lines.append(line)
    days = _days_with_rate(stats)
    if days:
        below = [d for d in days if d['success_rate'] < target]
        if below:
            worst = min(below, key=lambda d: d['success_rate'])
            lines.append(f"{len(below)} of {len(days)} days fell below the target. The lowest was "
                         f"{_short_day(worst['date'])} ({format_pct(worst['success_rate'], 0)}).")
        else:
            lines.append('Every day met the target.')
    tools = [t for t in stats['by_tool'] if t['success_rate'] is not None]
    if tools:
        below_tools = [t for t in tools if t['success_rate'] < target]
        if below_tools:
            worst_tool = min(below_tools, key=lambda t: t['success_rate'])
            lines.append(f"{len(below_tools)} of {len(tools)} tools were under the target, led by "
                         f"{worst_tool['label'] or worst_tool['tool']}.")
        else:
            lines.append('Every tool met the target.')
    resolved, still_open = overall['resolved_incidents'], overall['open_incidents']
    if resolved or still_open:
        lines.append(f'{_count(resolved, "incident")} fixed and {still_open:,} still open.')
    else:
        lines.append('No incidents were opened or resolved.')
    return lines


def trend_takeaway(stats: dict) -> str:
    target = stats['target']['success_rate']
    days = _days_with_rate(stats)
    if not days:
        return 'No counted jobs ran in this window, so there is no trend to show.'
    below = [d for d in days if d['success_rate'] < target]
    if not below:
        return f'Every day met the {format_pct(target, 0)} target.'
    worst = min(below, key=lambda d: d['success_rate'])
    return (f"{len(below)} of {len(days)} days fell below the target. The lowest was "
            f"{_short_day(worst['date'])} at {format_pct(worst['success_rate'], 0)}.")


def cause_takeaway(stats: dict) -> str:
    causes = counted_causes(stats)
    counted = stats['overall']['failed_counted']
    if not causes or not counted:
        return 'Nothing failed in a way that counts against the target.'
    top = causes[0]
    return f"Most failures ({round(100 * top['count'] / counted)}%) were caused by {plain_phrase(top['category'])}."


def _tool_cause(stats: dict, tool: str) -> Optional[str]:
    """The category of the most frequent crash cause for a tool, if any."""
    mine = [c for c in stats['top_causes'] if c['tool'] == tool]
    return max(mine, key=lambda c: c['count'])['category'] if mine else None


def attention_takeaway(stats: dict, picked: list[dict]) -> str:
    if not picked:
        return 'Every tool met the target.'
    total = len([t for t in stats['by_tool'] if t['success_rate'] is not None])
    worst = picked[0]['label'] or picked[0]['tool']
    ok = max(total - len(picked), 0)
    return (f"{worst} needs the most attention. The other {ok} of {total} tools met the target."
            if len(picked) == 1 else
            f"{_count(len(picked), 'tool')} need attention, starting with {worst}.")


def actions_takeaway(incidents: list[dict]) -> str:
    fixed = [i for i in incidents if i['status'] == 'resolved']
    still_open = [i for i in incidents if i['status'] != 'resolved']
    if not incidents:
        return 'No incidents were opened or resolved in this window.'
    line = f'{_count(len(fixed), "incident")} fixed and {len(still_open)} still open.'
    ages = [i['age_seconds'] for i in still_open if i.get('age_seconds') is not None]
    if ages:
        line += f' The oldest open one has been open for {format_seconds(max(ages))}.'
    return line


# --- the slides -----------------------------------------------------------------

def _band(rep: _Report, x: float, y: float, w: float, text: str, h: float = 30, size: float = 9) -> None:
    """The lime strip the decks use for the one sentence to remember."""
    pen = rep.pen
    pen.card(x, y, w, h, fill=LIME, edge=LIME_EDGE, radius=5)
    lines = pen.wrap(text, size, w - 24, 2, bold=True)
    start = y + h / 2 + (len(lines) - 1) * size * 0.6 - size * 0.35
    for i, line in enumerate(lines):
        pen.text(x + 12, start - i * (size + 2), line, size, INK, bold=True)


def _chip(rep: _Report, x: float, y: float, text: str, fill: Color, ink: Color, align: str = 'l') -> None:
    pen, c = rep.pen, rep.c
    w = pen.width(text, 7, True) + 14
    left = x - w if align == 'r' else x
    c.setFillColor(fill)
    c.roundRect(left, y - 4, w, 14, 7, stroke=0, fill=1)
    pen.text(left + 7, y, text, 7, ink, bold=True)


def _rate_bar(rep: _Report, x: float, y: float, w: float, rate: Optional[float], target: float, tone: Color) -> None:
    """A thin bar for the success rate with a tick at the target."""
    c = rep.c
    c.setFillColor(BORDER)
    c.roundRect(x, y, w, 7, 3.5, stroke=0, fill=1)
    if rate is not None and rate > 0:
        c.setFillColor(tone)
        c.roundRect(x, y, max(7.0, w * min(rate, 1.0)), 7, 3.5, stroke=0, fill=1)
    c.setStrokeColor(INK)
    c.setLineWidth(1.4)
    c.line(x + w * target, y - 3, x + w * target, y + 10)


def _page_summary(rep: _Report, stats: dict) -> None:
    pen = rep.pen
    overall, target = stats['overall'], stats['target']['success_rate']
    days = stats['window']['days']
    rep.content_page('Summary', 'The short version')

    top = PAGE_H - 84
    band_h = 34
    pen.card(MARGIN, top - band_h, PAGE_W - 2 * MARGIN, band_h, fill=LIME, edge=LIME_EDGE, radius=5)
    for i, line in enumerate(pen.wrap(verdict(overall, target, days), 10.5, PAGE_W - 2 * MARGIN - 24, 2, bold=True)):
        pen.text(MARGIN + 12, top - 14 - i * 13, line, 10.5, INK, bold=True)

    area_top = top - band_h - 14
    left_w = 250
    rate = overall['success_rate']
    tone = rate_tone(rate, target)
    big_h = 124
    pen.card(MARGIN, area_top - big_h, left_w, big_h, fill=white)
    pen.text(MARGIN + 16, area_top - 22, 'SUCCESS RATE', 7.5, MUTED, bold=True)
    pen.text(MARGIN + 16, area_top - 64, format_pct(rate), 36, tone, bold=True)
    _rate_bar(rep, MARGIN + 16, area_top - 92, left_w - 32, rate, target, tone)
    pen.text(MARGIN + 16, area_top - 110, f'The tick marks the {format_pct(target, 0)} target', 8, MUTED)

    small_top = area_top - big_h - 12
    small_h = small_top - 52
    small_w = (left_w - 10) / 2
    still_open = overall['open_incidents']
    tiles = [
        ('OPEN INCIDENTS', f'{still_open:,}', 'unresolved right now' if still_open else 'nothing unresolved',
         CRITICAL if still_open else GOOD),
        ('TIME TO FIX', format_seconds(overall['mttr_seconds']),
         'typical, per incident' if overall['resolved_incidents'] else 'no incident fixed yet', INK),
    ]
    for i, (label, value, sub, color) in enumerate(tiles):
        x = MARGIN + i * (small_w + 10)
        pen.card(x, 52, small_w, small_h, fill=white)
        pen.text(x + 12, 52 + small_h - 18, label, 7, MUTED, bold=True)
        pen.text(x + 12, 52 + small_h - 46, value, 20, color, bold=True)
        pen.text(x + 12, 52 + 12, pen.fit(sub, 7.5, small_w - 24), 7.5, MUTED)

    rx = MARGIN + left_w + 12
    rw = PAGE_W - MARGIN - rx
    card_bottom = 52
    pen.card(rx, card_bottom, rw, area_top - card_bottom, fill=white)
    pen.text(rx + 16, area_top - 22, 'IN PLAIN WORDS', 7.5, MUTED, bold=True)
    y = area_top - 44
    c = rep.c
    for line in story_lines(stats):
        wrapped = pen.wrap(line, 9.5, rw - 52, 3)
        c.setFillColor(BLUE)
        c.circle(rx + 20, y + 3, 2.4, stroke=0, fill=1)
        for j, text in enumerate(wrapped):
            pen.text(rx + 32, y - j * 12.5, text, 9.5, INK)
        y -= len(wrapped) * 12.5 + 11
    rep.end_page()


def _page_what_happened(rep: _Report, stats: dict) -> None:
    pen, c = rep.pen, rep.c
    target = stats['target']['success_rate']
    daily = stats['daily']
    rep.content_page('What happened', 'What happened, and why')

    top = PAGE_H - 84
    card_h = top - 52
    left_w = 388
    band_h = 34
    band_y = 52 + 10

    # left: success rate by day
    pen.card(MARGIN, 52, left_w, card_h, fill=white)
    pen.text(MARGIN + 14, top - 18, 'How reliable was it, day by day?', 10, INK, bold=True)
    pen.text(MARGIN + 14, top - 31, f'Dashed line is the {format_pct(target, 0)} target. Red dots are days below it.', 7.5, MUTED)
    _band(rep, MARGIN + 10, band_y, left_w - 20, trend_takeaway(stats), h=band_h)

    plot_l, plot_r = MARGIN + 40, MARGIN + left_w - 16
    plot_t, plot_b = top - 50, band_y + band_h + 26
    rates = [d['success_rate'] for d in daily if d['success_rate'] is not None]
    if not rates:
        pen.text((plot_l + plot_r) / 2, (plot_t + plot_b) / 2, 'No counted jobs in this window', 10, MUTED, align='c')
    else:
        floor_to = min(min(rates), target) - 0.02
        step = 0.05 if 1.0 - floor_to <= 0.25 else 0.1
        lo = max(0.0, math.floor(floor_to / step) * step)
        span = 1.0 - lo

        def ypos(value: float) -> float:
            return plot_b + (value - lo) / span * (plot_t - plot_b)

        for i in range(round(span / step) + 1):
            value = lo + step * i
            y = ypos(value)
            c.setStrokeColor(BORDER)
            c.setLineWidth(0.4)
            c.line(plot_l, y, plot_r, y)
            pen.text(plot_l - 6, y - 3, f'{value * 100:.0f}%', 7.5, MUTED, align='r')
        c.setStrokeColor(MUTED)
        c.setLineWidth(0.9)
        c.setDash(4, 3)
        c.line(plot_l, ypos(target), plot_r, ypos(target))
        c.setDash()
        n = len(daily)
        step = (plot_r - plot_l) / max(n - 1, 1)

        def xpos(i: int) -> float:
            return plot_l + i * step

        c.setStrokeColor(BLUE)
        c.setLineWidth(1.6)
        path = None
        for i, day in enumerate(daily):
            r = day['success_rate']
            if r is None:
                if path is not None:
                    c.drawPath(path, stroke=1, fill=0)
                    path = None
                continue
            if path is None:
                path = c.beginPath()
                path.moveTo(xpos(i), ypos(r))
            else:
                path.lineTo(xpos(i), ypos(r))
        if path is not None:
            c.drawPath(path, stroke=1, fill=0)
        for i, day in enumerate(daily):
            r = day['success_rate']
            if r is None:
                continue
            c.setFillColor(CRITICAL if r < target else BLUE)
            c.setStrokeColor(white)
            c.setLineWidth(0.8)
            c.circle(xpos(i), ypos(r), 2.6 if n <= 31 else 1.9, stroke=1, fill=1)
        # name the lowest day, so the eye goes there first
        low_i = min((i for i, d in enumerate(daily) if d['success_rate'] is not None),
                    key=lambda i: daily[i]['success_rate'])
        if daily[low_i]['success_rate'] < target:
            label = f"{_short_day(daily[low_i]['date'])}  {format_pct(daily[low_i]['success_rate'], 0)}"
            lx = min(max(xpos(low_i), plot_l + 30), plot_r - 30)
            pen.text(lx, ypos(daily[low_i]['success_rate']) - 13, label, 7.5, CRITICAL, bold=True, align='c')
        marks = sorted({0, n - 1, *(round(k * (n - 1) / 3) for k in range(1, 3))})
        for i in marks:
            pen.text(xpos(i), plot_b - 14, _short_day(daily[i]['date']), 7.5, MUTED, align='c')

    # right: counted failure causes in plain words
    rx = MARGIN + left_w + 12
    rw = PAGE_W - MARGIN - rx
    pen.card(rx, 52, rw, card_h, fill=white)
    pen.text(rx + 14, top - 18, 'What caused the failures?', 10, INK, bold=True)
    pen.text(rx + 14, top - 31, 'Failures that count against the target', 7.5, MUTED)
    _band(rep, rx + 10, band_y, rw - 20, cause_takeaway(stats), h=band_h)
    causes = counted_causes(stats)
    if not causes:
        pen.text(rx + rw / 2, (top - 50 + band_y + band_h) / 2, 'No failures counted', 9, MUTED, align='c')
    else:
        biggest = causes[0]['count'] or 1
        y = top - 58
        bar_l = rx + 14
        bar_max = rw - 28 - 34
        for item in causes[:4]:
            pen.text(bar_l, y, pen.fit(plain_label(item['category']), 8.5, rw - 28), 8.5, INK)
            length = max(3.0, bar_max * item['count'] / biggest)
            c.setFillColor(CRITICAL)
            c.roundRect(bar_l, y - 16, length, 9, 2.5, stroke=0, fill=1)
            pen.text(bar_l + length + 5, y - 15, f"{item['count']:,}", 8.5, INK, bold=True)
            y -= 36
    excluded = stats['overall']['failed_excluded']
    if excluded:
        pen.text(rx + 14, band_y + band_h + 10,
                 pen.fit(f'{_count(excluded, "other failure")} (bad input or restarts) not counted', 7.5, rw - 28),
                 7.5, MUTED)
    rep.end_page()


def _page_attention(rep: _Report, stats: dict) -> None:
    pen, c = rep.pen, rep.c
    target = stats['target']['success_rate']
    tools = stats['by_tool']
    rep.content_page('Tools needing attention', 'Where to focus')
    top = PAGE_H - 84
    if not tools:
        rep.note('No tool runs were recorded in this window.')
        rep.end_page()
        return
    picked = attention_tools(stats)
    if not picked:
        pen.card(MARGIN, 52, PAGE_W - 2 * MARGIN, top - 52, fill=white)
        pen.text(MARGIN + 24, top - 52, f'Every tool met the {format_pct(target, 0)} target.', 18, GOOD, bold=True)
        busiest = sorted(tools, key=lambda t: -t['total'])[:3]
        pen.text(MARGIN + 24, top - 78, 'Busiest tools: ' + ', '.join(t['label'] or t['tool'] for t in busiest) + '.', 10, MUTED)
        rep.end_page()
        return

    shown = picked[:4]
    gap = 12
    band_h, band_y = 30, 56
    _band(rep, MARGIN, band_y, PAGE_W - 2 * MARGIN, attention_takeaway(stats, picked), h=band_h, size=9.5)
    cols = 1 if len(shown) == 1 else 2
    card_w = (PAGE_W - 2 * MARGIN - gap * (cols - 1)) / cols
    card_h = 98
    for index, t in enumerate(shown):
        col, row = index % cols, index // cols
        x = MARGIN + col * (card_w + gap)
        y = top - card_h - row * (card_h + 8)
        pen.card(x, y, card_w, card_h, fill=white)
        rate = t['success_rate']
        tone = rate_tone(rate, target)
        pen.text(x + 14, y + card_h - 16, pen.fit(t['label'] or t['tool'], 10.5, card_w - 130, True), 10.5, INK, bold=True)
        if t.get('open_incident_id'):
            _chip(rep, x + card_w - 14, y + card_h - 20, 'OPEN INCIDENT', RED_SOFT, CRITICAL, align='r')
        pen.text(x + 14, y + card_h - 45, format_pct(rate) if rate is not None else 'no rate', 24, tone, bold=True)
        _rate_bar(rep, x + 14, y + 36, card_w - 28, rate, target, tone)
        cause = _tool_cause(stats, t['tool'])
        detail = f"{t['failed_counted']:,} of {t['total']:,} runs failed"
        if cause:
            detail += f', mostly from {plain_phrase(cause)}'
        for j, line in enumerate(pen.wrap(detail, 8.5, card_w - 28, 2)):
            pen.text(x + 14, y + 20 - j * 10, line, 8.5, MUTED)
    extra = len(picked) - len(shown)
    note = (f"{_count(extra, 'more tool')} also needs attention; the full list is in the appendix."
            if extra else f'The tick on each bar is the {format_pct(target, 0)} target.')
    pen.text(MARGIN, band_y + band_h + 8, note, 8, MUTED)
    rep.end_page()


def _incident_entry(rep: _Report, x: float, y: float, w: float, incident: dict, labels: dict[str, str]) -> None:
    pen = rep.pen
    resolved = incident['status'] == 'resolved'
    pen.text(x, y, pen.fit(incident['title'], 9, w, True), 9, INK, bold=True)
    tool = labels.get(incident['tool'], incident['tool'])
    if resolved:
        sub = f"{tool}  |  fixed in {format_seconds(incident.get('duration_seconds'))}"
    else:
        state = 'being looked at' if incident['status'] == 'acknowledged' else 'not yet picked up'
        sub = f"{tool}  |  open for {format_seconds(incident.get('age_seconds'))}, {state}"
        sub += f"  |  {SEVERITY_LABELS.get(incident.get('severity'), '')} priority".rstrip(' |')
    pen.text(x, y - 12, pen.fit(sub, 7.5, w), 7.5, MUTED)
    note = incident.get('resolution') if resolved else None
    if note:
        for j, line in enumerate(pen.wrap(note, 8, w, 2)):
            pen.text(x, y - 25 - j * 10, line, 8, INK)


def _page_actions(rep: _Report, incidents: list[dict], labels: dict[str, str]) -> None:
    pen, c = rep.pen, rep.c
    rep.content_page('Actions', 'What we did, and what is next')
    top = PAGE_H - 84
    band_h = 30
    band_y = 56
    _band(rep, MARGIN, band_y, PAGE_W - 2 * MARGIN, actions_takeaway(incidents), h=band_h, size=9.5)

    fixed = sorted((i for i in incidents if i['status'] == 'resolved'),
                   key=lambda i: i.get('resolved_at') or '', reverse=True)
    pending = sorted((i for i in incidents if i['status'] != 'resolved'),
                     key=lambda i: (i.get('severity') or 'sev3', -(i.get('age_seconds') or 0)))
    gap = 12
    card_w = (PAGE_W - 2 * MARGIN - gap) / 2
    card_y = band_y + band_h + 10
    card_h = top - card_y
    if not incidents:
        pen.card(MARGIN, card_y, PAGE_W - 2 * MARGIN, card_h, fill=white)
        pen.text(PAGE_W / 2, card_y + card_h / 2 + 4, 'All clear', 20, GOOD, bold=True, align='c')
        pen.text(PAGE_W / 2, card_y + card_h / 2 - 16, 'Nothing needed fixing and nothing is waiting for action.', 9.5, MUTED, align='c')
        rep.end_page()
        return
    for col, (heading, accent, items, empty) in enumerate([
        ('Fixed', GOOD, fixed, 'Nothing was fixed in this window.'),
        ('Still open', CRITICAL, pending, 'Nothing is open. All clear.'),
    ]):
        x = MARGIN + col * (card_w + gap)
        pen.card(x, card_y, card_w, card_h, fill=white)
        c.setFillColor(accent)
        c.roundRect(x, card_y + card_h - 4, card_w, 4, 2, stroke=0, fill=1)
        pen.text(x + 14, card_y + card_h - 24, heading.upper(), 8, accent, bold=True)
        if not items:
            pen.text(x + 14, card_y + card_h - 52, empty, 9, MUTED)
            continue
        y = card_y + card_h - 46
        for incident in items[:3]:
            _incident_entry(rep, x + 14, y, card_w - 28, incident, labels)
            y -= 52
        if len(items) > 3:
            pen.text(x + 14, card_y + 10, f'and {len(items) - 3} more, listed on the Reliability page', 7.5, MUTED)
    rep.end_page()


def _page_technical(rep: _Report, stats: dict, labels: dict[str, str], ready: Optional[dict]) -> None:
    pen = rep.pen
    rep.content_page('Appendix', 'Technical detail')
    causes = stats['top_causes'][:5]
    pen.text(MARGIN, PAGE_H - 92, 'Most common crash causes', 10, INK, bold=True)
    if not causes:
        rep.note('No counted failures in this window, so there are no crash causes to list.', y=PAGE_H - 126)
        table_bottom = PAGE_H - 150
    else:
        cols = [('Count', 40, 'r'), ('Tool', 108, 'l'), ('Error', 100, 'l'), ('Last message', 318, 'l'), ('Last seen', 82, 'r')]
        rows = [[f"{c['count']:,}", labels.get(c['tool'], c['tool']), c['error_type'] or 'Unknown',
                 c['sample'] or '-', format_day(c['last_seen'])] for c in causes]
        rep.table(PAGE_H - 102, cols, rows, row_h=20)
        table_bottom = PAGE_H - 102 - 22 - 20 * len(rows)

    y = table_bottom - 28
    pen.text(MARGIN, y, 'Backend readiness when this report was made', 10, INK, bold=True)
    if not ready:
        pen.text(MARGIN, y - 20, 'The readiness checks could not be run when this report was made.', 9, MUTED)
    else:
        status = ready.get('status', 'unknown')
        tone = {'ready': GOOD, 'degraded': WARN}.get(status, CRITICAL)
        checks = ready.get('checks', [])
        failing = [ch for ch in checks if not ch['ok']]
        pen.text(MARGIN, y - 22, status.replace('_', ' ').upper(), 11, tone, bold=True)
        pen.text(MARGIN + 92, y - 21, f"up for {format_seconds(ready.get('uptime_seconds'))}", 9, MUTED)
        if failing:
            line = '; '.join(f"{ch['name'].replace('_', ' ')}: {ch.get('detail') or 'failing'}" for ch in failing)
            for j, text in enumerate(pen.wrap(f"{len(failing)} of {len(checks)} checks failing. {line}", 9, PAGE_W - 2 * MARGIN, 2)):
                pen.text(MARGIN, y - 40 - j * 12, text, 9, INK)
        else:
            pen.text(MARGIN, y - 40, f'All {len(checks)} checks passed.', 9, INK)
    rep.end_page()


def _page_tools_table(rep: _Report, stats: dict) -> None:
    target = stats['target']['success_rate']
    tools = stats['by_tool']
    cols = [('Tool', 190, 'l'), ('Jobs', 70, 'r'), ('Counted failures', 100, 'r'), ('Success rate', 100, 'r'),
            ('p95 run time', 90, 'r'), ('Last failure', 98, 'r')]
    ordered = sorted(tools, key=lambda t: (t['success_rate'] if t['success_rate'] is not None else 2.0, -t['total']))
    for index, chunk in enumerate(_chunks(ordered, 11)):
        rep.content_page('Appendix', 'Reliability by tool, worst first', continued=index > 0)
        if not tools:
            rep.note('No tool runs were recorded in this window.')
            rep.end_page()
            continue
        rows, tones = [], []
        for t in chunk:
            rows.append([t['label'] or t['tool'], f"{t['total']:,}", f"{t['failed_counted']:,}",
                         format_pct(t['success_rate']), format_ms(t['p95_ms']),
                         format_day(t['last_failure_at']) if t['last_failure_at'] else '-'])
            tones.append([None, None, CRITICAL if t['failed_counted'] else None,
                          rate_tone(t['success_rate'], target) if t['success_rate'] is not None else None])
        rep.table(PAGE_H - 84, cols, rows, row_h=21, tones=tones)
        rep.end_page()


# --- entry point --------------------------------------------------------------------

def build_report_pdf(
    stats: dict[str, Any],
    incidents: list[dict[str, Any]],
    failed_jobs: list[dict[str, Any]],
    ready: Optional[dict[str, Any]] = None,
    generated_at: Optional[datetime] = None,
) -> bytes:
    """Render the reliability report and return the PDF bytes.

    `stats` is stats.compute_stats()'s result for the chosen window; `incidents`
    and `failed_jobs` are the lists the Reliability page loads next to it. The
    caller decides what is "in the window" (see jobs_report in router.py).
    `failed_jobs` only supplies tool names now: the report no longer lists
    individual failed jobs, because that detail lives on the Reliability page."""
    generated_at = generated_at or datetime.now(timezone.utc)
    days = stats['window']['days']
    labels = {t['tool']: t['label'] for t in stats['by_tool']}
    for job in failed_jobs:
        labels.setdefault(job['tool'], job.get('label') or job['tool'])

    buffer = io.BytesIO()
    rep = _Report(buffer)
    span = f"{format_day(stats['window']['from'])} to {format_day(stats['window']['to'])}"
    rep.cover(WINDOW_LABELS.get(days, f'Last {days} days'), span, format_stamp(generated_at.isoformat()))
    _page_summary(rep, stats)
    _page_what_happened(rep, stats)
    _page_attention(rep, stats)
    _page_actions(rep, incidents, labels)
    _page_technical(rep, stats, labels, ready)
    _page_tools_table(rep, stats)
    rep.c.save()
    return buffer.getvalue()
