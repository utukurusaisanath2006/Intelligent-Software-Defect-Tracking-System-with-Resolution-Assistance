"""PDF report generation service using fpdf2 (pure Python, lightweight)."""

from datetime import datetime, timezone
from fpdf import FPDF


def _safe_text(value, max_len=None):
    """Sanitize text to Latin-1 for standard Helvetica PDF core fonts."""
    if value is None:
        return ''
    text = str(value)
    replacements = {
        '\u2014': '-', '\u2013': '-', '\u2018': "'", '\u2019': "'",
        '\u201c': '"', '\u201d': '"', '\u2026': '...', '\u2022': '*',
        '\u00a0': ' ',
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = text.encode('latin-1', errors='replace').decode('latin-1')
    if max_len and len(text) > max_len:
        return text[:max_len - 3] + '...'
    return text


class _IntelliTrackPDF(FPDF):
    def __init__(self, report_title, subtitle=''):
        super().__init__(orientation='P', unit='mm', format='A4')
        self.report_title = _safe_text(report_title)
        self.subtitle = _safe_text(subtitle)
        self.set_auto_page_break(auto=True, margin=15)

    def header(self):
        self.set_fill_color(15, 106, 74)  # Pine Green
        self.rect(0, 0, 210, 20, style='F')
        self.set_text_color(255, 255, 255)
        self.set_font('Helvetica', 'B', 13)
        self.set_xy(12, 5)
        self.cell(0, 6, f'IntelliTrack  |  {self.report_title}', new_x='LMARGIN', new_y='NEXT')
        self.set_font('Helvetica', '', 8)
        self.set_x(12)
        gen = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        sub = f'{self.subtitle}   |   Generated {gen}' if self.subtitle else f'Generated {gen}'
        self.cell(0, 5, sub, new_x='LMARGIN', new_y='NEXT')
        self.ln(10)
        self.set_text_color(16, 32, 26)

    def footer(self):
        self.set_y(-12)
        self.set_font('Helvetica', '', 8)
        self.set_text_color(108, 125, 117)
        self.cell(0, 8, f'IntelliTrack Report  -  Page {self.page_no()}/{{nb}}', align='C')

    def section_title(self, title):
        self.ln(3)
        self.set_font('Helvetica', 'B', 11)
        self.set_text_color(15, 106, 74)
        self.cell(0, 7, _safe_text(title), new_x='LMARGIN', new_y='NEXT')
        self.set_draw_color(215, 225, 220)
        self.line(12, self.get_y(), 198, self.get_y())
        self.ln(2)
        self.set_text_color(16, 32, 26)

    def kpi_strip(self, items):
        """Render a clean single row of KPI boxes: list of (label, value)."""
        if not items:
            return
        usable_w = 186
        gap = 3
        box_w = (usable_w - gap * (len(items) - 1)) / len(items)
        y = self.get_y()
        x = 12
        for label, value in items:
            self.set_fill_color(237, 242, 239)
            self.set_draw_color(215, 225, 220)
            self.rect(x, y, box_w, 16, style='DF')
            self.set_xy(x + 2, y + 2)
            self.set_font('Helvetica', 'B', 12)
            self.set_text_color(16, 32, 26)
            self.cell(box_w - 4, 7, _safe_text(value), align='C')
            self.set_xy(x + 2, y + 9)
            self.set_font('Helvetica', '', 7.5)
            self.set_text_color(72, 90, 82)
            self.cell(box_w - 4, 5, _safe_text(label), align='C')
            x += box_w + gap
        self.set_y(y + 20)

    def simple_table(self, headers, rows, col_widths):
        self.set_font('Helvetica', 'B', 8)
        self.set_fill_color(227, 243, 236)
        self.set_draw_color(215, 225, 220)
        for h, w in zip(headers, col_widths):
            self.cell(w, 7, _safe_text(h), border=1, fill=True)
        self.ln()
        self.set_font('Helvetica', '', 8)
        if not rows:
            self.cell(sum(col_widths), 7, 'No records available.', border=1, align='C')
            self.ln()
            return
        for row in rows:
            for val, w in zip(row, col_widths):
                self.cell(w, 6.5, _safe_text(val, max_len=max(8, int(w * 0.6))), border=1)
            self.ln()


def build_analytics_pdf(stats, resolution_times, workload, project_comparison, ttfr, density, scope_label='All Projects'):
    pdf = _IntelliTrackPDF('Analytics & Quality Report', scope_label)
    pdf.alias_nb_pages()
    pdf.set_margins(12, 24, 12)
    pdf.add_page()

    pdf.section_title('Executive KPIs')
    pdf.kpi_strip([
        ('Total Issues', stats.get('total_issues', 0)),
        ('Open', stats.get('open_issues', 0)),
        ('Resolved', stats.get('resolved_issues', 0)),
        ('Critical Open', stats.get('critical_open', 0)),
        ('Avg Res (h)', resolution_times.get('avg_hours', 0)),
    ])
    pdf.kpi_strip([
        ('Avg First Resp (h)', ttfr.get('avg_hours', 0) if ttfr else 0),
        ('Median Resp (h)', ttfr.get('median_hours', 0) if ttfr else 0),
        ('Bugs / Project', density.get('avg_bugs_per_project', 0) if density else 0),
        ('Critical Ratio', f"{density.get('critical_ratio', 0)}%" if density else '0%'),
    ])

    pdf.section_title('Project Comparison')
    pdf.simple_table(
        ['Project', 'Key', 'Total', 'Open', 'Critical', 'Resolved', 'Rate %'],
        [[p['name'], p['key'], p['total'], p['open'], p['critical'], p['resolved'], f"{p['resolution_rate']}%"]
         for p in (project_comparison or [])],
        [54, 22, 20, 20, 22, 24, 24],
    )

    pdf.section_title('Developer Workload & Performance')
    pdf.simple_table(
        ['Developer', 'Assigned', 'In Progress', 'Active Total', 'Resolved'],
        [[w['name'], w['assigned'], w['in_progress'], w['total_active'], w['resolved']]
         for w in (workload or [])],
        [74, 26, 28, 30, 28],
    )

    if density and density.get('by_component'):
        pdf.section_title('Defect Density by Component (Top 10)')
        pdf.simple_table(
            ['Component', 'Total Bugs', 'Open', 'Critical'],
            [[c['component'], c['total'], c['open'], c['critical']] for c in density['by_component'][:10]],
            [90, 32, 32, 32],
        )

    return bytes(pdf.output())


def build_sprint_pdf(sprint, metrics, issues):
    dates = f"{sprint.start_date or 'TBD'} to {sprint.end_date or 'TBD'}"
    pdf = _IntelliTrackPDF(f'Sprint Report: {sprint.name}', f'{sprint.project.name}  |  {dates}')
    pdf.alias_nb_pages()
    pdf.set_margins(12, 24, 12)
    pdf.add_page()

    pdf.section_title('Sprint Summary')
    pdf.kpi_strip([
        ('Total', metrics.get('total_issues', 0)),
        ('Completed', metrics.get('completed', 0)),
        ('In Progress', metrics.get('in_progress', 0)),
        ('To Do', metrics.get('todo', 0)),
        ('Completion', f"{metrics.get('completion_rate', 0)}%"),
    ])

    if sprint.goal:
        pdf.section_title('Sprint Goal')
        pdf.set_font('Helvetica', '', 9.5)
        pdf.multi_cell(0, 5.5, _safe_text(sprint.goal))

    pdf.section_title('Sprint Issues')
    pdf.simple_table(
        ['Key', 'Title', 'Severity', 'Priority', 'Status', 'Assignee'],
        [[i.issue_key, i.title, i.severity.title(), i.priority.title(), i.status_display,
          i.assignee.full_name if i.assignee else 'Unassigned'] for i in issues],
        [22, 68, 20, 18, 28, 30],
    )
    return bytes(pdf.output())


def build_release_pdf(release, readiness, issues):
    target = str(release.release_date) if release.release_date else 'Unscheduled'
    pdf = _IntelliTrackPDF(
        f'Release Report: {release.name}',
        f'{release.project.name}  |  v{release.version or "0.0"}  |  Target: {target}',
    )
    pdf.alias_nb_pages()
    pdf.set_margins(12, 24, 12)
    pdf.add_page()

    pdf.section_title('Release Readiness')
    pdf.kpi_strip([
        ('Status', readiness.get('label', 'Unknown')),
        ('Total Issues', readiness.get('total', 0)),
        ('Resolved', readiness.get('resolved', 0)),
        ('Blockers', len(readiness.get('blockers', []))),
        ('Progress', f"{readiness.get('progress_pct', 0)}%"),
    ])

    if readiness.get('blockers'):
        pdf.section_title('Unresolved Critical / Major Blockers')
        pdf.simple_table(
            ['Key', 'Title', 'Severity', 'Status', 'Assignee'],
            [[b.issue_key, b.title, b.severity.title(), b.status_display,
              b.assignee.full_name if b.assignee else 'Unassigned'] for b in readiness['blockers']],
            [22, 78, 22, 30, 34],
        )

    pdf.section_title('All Release Issues')
    pdf.simple_table(
        ['Key', 'Title', 'Severity', 'Priority', 'Status', 'Assignee'],
        [[i.issue_key, i.title, i.severity.title(), i.priority.title(), i.status_display,
          i.assignee.full_name if i.assignee else 'Unassigned'] for i in issues],
        [22, 68, 20, 18, 28, 30],
    )
    return bytes(pdf.output())
