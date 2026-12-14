"""Export OpenAPI JSON snapshot and compile a cleanly formatted Handover Docs Pack PDF."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import Align, TableBordersLayout, WrapMode
from fpdf.fonts import FontFace

DOC_ORDER: tuple[tuple[str, str], ...] = (
    ("1. Overview & Quick Start", "README.md"),
    ("2. System Architecture & Diagrams", "docs/architecture/overview.md"),
    ("3. Production Server Deployment (<60 min)", "docs/deployment/production-deployment.md"),
    ("4. Local Docker Development", "docs/deployment/local-docker.md"),
    ("5. BUSY Sync Agent One-Page Guide", "docs/deployment/sync-agent-one-pager.md"),
    ("6. Getting Started & Demo Credentials", "docs/user-guides/getting-started.md"),
    ("7. Operator Guide (Accounts Staff & Manager)", "docs/user-guides/operator-guide.md"),
    ("8. Owner & Supervisor Approver Guide", "docs/user-guides/owner-guide.md"),
    ("9. BUSY Exports & Column Mapping", "docs/user-guides/busy-imports-and-sync-agent.md"),
    ("10. Security Architecture & Firewall Policy", "docs/security.md"),
    ("11. Operations Runbook (Incident/Restore/Rollback)", "docs/operations/runbook.md"),
    ("12. Troubleshooting Guide", "docs/operations/troubleshooting.md"),
    ("13. API & OpenAPI Guide", "docs/api/openapi-guide.md"),
    ("14. Release & PDF 16.1 Go-Live Checklist", "docs/release-checklist.md"),
    ("15. Architecture Decisions Log", "docs/decisions.md"),
    ("16. Day 9 Verification & Test Report", "docs/test-report.md"),
)

_FONT_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_BOLD_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)

_MONO_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/cour.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
)


def _pick_font(candidates: tuple[str, ...]) -> str | None:
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def _sanitize_text(line: str, unicode_ready: bool) -> str:
    cleaned = line.replace("\t", "    ")
    if unicode_ready:
        return cleaned
    return cleaned.encode("latin-1", "replace").decode("latin-1")


def _clean_inline_markdown(text: str) -> str:
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    cleaned = cleaned.replace("`", "").replace("**", "")
    cleaned = re.sub(r"\*(?!\s)([^*]+?)(?<!\s)\*", r"\1", cleaned)
    cleaned = cleaned.replace("\\|", "|")
    cleaned = re.sub(r"^- \[x\]\s+", "[DONE] ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^- \[ \]\s+", "[PENDING] ", cleaned)
    return cleaned


class HandoverPDF(FPDF):
    def __init__(
        self,
        body_font: str,
        bold_font: str,
        mono_font: str,
        unicode_ready: bool,
    ) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.body_font = body_font
        self.bold_font = bold_font
        self.mono_font = mono_font
        self.unicode_ready = unicode_ready
        self.set_margins(14, 16, 14)
        self.set_auto_page_break(auto=True, margin=16)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font(self.body_font, size=8)
        self.set_text_color(100, 116, 139)
        self.set_x(self.l_margin)
        self.cell(
            self.epw,
            5,
            "HISAB PILOT AI v0.1.0 | PRODUCTION HANDOVER DOCUMENTATION",
            align="L",
        )
        self.set_draw_color(226, 232, 240)
        self.line(self.l_margin, 14.5, self.w - self.r_margin, 14.5)
        self.ln(6)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.body_font, size=8)
        self.set_text_color(100, 116, 139)
        self.set_x(self.l_margin)
        self.cell(self.epw, 5, f"Page {self.page_no()} of {{nb}}", align="R")


def export_openapi_snapshot(out_path: Path) -> int:
    from apps.api.main import app

    schema = app.openapi()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    return len(schema.get("paths") or {})


def _mc(
    pdf: HandoverPDF,
    h: float,
    text: str,
    *,
    align: str = "L",
    fill: bool = False,
) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(
        pdf.epw,
        h,
        text,
        align=align,
        fill=fill,
        wrapmode=WrapMode.CHAR if len(text) > 85 and " " not in text else WrapMode.WORD,
    )


def _draw_architecture_diagram(pdf: HandoverPDF) -> None:
    """Draw a vector layered system architecture box diagram in PDF."""
    if pdf.get_y() > 175:
        pdf.add_page()
    pdf.ln(2)
    left = pdf.l_margin
    width = pdf.epw
    cx = left + width / 2.0
    box_w = 132.0
    box_x = cx - box_w / 2.0

    def draw_node(
        x: float, y: float, w: float, h: float, title: str, subtitle: str, bg: tuple[int, int, int]
    ) -> None:
        pdf.set_fill_color(*bg)
        pdf.set_draw_color(148, 163, 184)
        pdf.rect(x, y, w, h, style="DF")
        pdf.set_font(pdf.bold_font, size=8.8)
        pdf.set_text_color(18, 52, 86)
        pdf.set_xy(x + 2, y + 1.5)
        pdf.cell(w - 4, 4.5, title, align="C")
        pdf.set_font(pdf.body_font, size=7.6)
        pdf.set_text_color(71, 85, 105)
        pdf.set_xy(x + 2, y + 6.0)
        pdf.cell(w - 4, 4.0, subtitle, align="C")

    def arrow_down(x: float, y1: float, y2: float) -> None:
        pdf.set_draw_color(18, 128, 120)
        pdf.line(x, y1, x, y2)
        pdf.line(x, y2, x - 1.5, y2 - 2.0)
        pdf.line(x, y2, x + 1.5, y2 - 2.0)

    y = pdf.get_y()
    draw_node(
        box_x,
        y,
        box_w,
        11.5,
        "BUSY Desktop (Authoritative Ledger)",
        "Read-only CSV / XLSX export -> Local Export Folder",
        (241, 245, 249),
    )
    arrow_down(cx, y + 11.5, y + 16.0)
    y += 16.0

    draw_node(
        box_x,
        y,
        box_w,
        11.5,
        "Local Sync Agent (Windows Service / Linux systemd)",
        "watchdog + 02:00 Asia/Kathmandu schedule | SHA-256 + HMAC-SHA256",
        (240, 253, 250),
    )
    arrow_down(cx, y + 11.5, y + 16.0)
    y += 16.0

    draw_node(
        box_x,
        y,
        box_w,
        11.5,
        "Caddy TLS Reverse Proxy (:80 / :443)",
        "Internal LAN CA or Let's Encrypt | HSTS, CSP, SameSite=Strict Origin",
        (239, 246, 255),
    )
    arrow_down(cx - 35, y + 11.5, y + 16.5)
    arrow_down(cx + 35, y + 11.5, y + 16.5)
    y += 16.5

    half_w = (width - 6) / 2.0
    draw_node(
        left,
        y,
        half_w,
        12.0,
        "Next.js 14 Dashboard (:3000)",
        "EN/NE UI + AI Copilot + Approvals (non-root nextjs)",
        (255, 255, 255),
    )
    draw_node(
        left + half_w + 6,
        y,
        half_w,
        12.0,
        "FastAPI Backend (:8000)",
        "RBAC, Audit Chain, Policy & Reports (non-root appuser)",
        (255, 255, 255),
    )
    y += 16.0

    third_w = (width - 8) / 3.0
    draw_node(
        left,
        y,
        third_w,
        11.5,
        "MySQL 8.0 InnoDB",
        "Decimal(18,2) + SKIP LOCKED",
        (248, 250, 252),
    )
    draw_node(
        left + third_w + 4,
        y,
        third_w,
        11.5,
        "Redis 7 + Celery Beat/Worker",
        "11-stage daily pipeline & 15m alerts",
        (248, 250, 252),
    )
    draw_node(
        left + 2 * (third_w + 4),
        y,
        third_w,
        11.5,
        "Encrypted Backups",
        "Daily AES-256-CBC + SHA-256",
        (248, 250, 252),
    )
    arrow_down(cx, y + 11.5, y + 16.0)
    y += 16.0

    draw_node(
        box_x,
        y,
        box_w,
        11.5,
        "Policy-Gated Channel Adapters",
        "Dry-Run / Sandbox Inbox / SMTP Email / WhatsApp Cloud / Nepal SMS",
        (240, 253, 250),
    )
    pdf.set_y(y + 15.0)


def _render_table(pdf: HandoverPDF, rows: list[list[str]]) -> None:
    if not rows:
        return
    clean_rows: list[list[str]] = []
    for r in rows:
        # Skip separator row like |---|---|
        if all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in r if c.strip()):
            continue
        clean_rows.append(
            [_sanitize_text(_clean_inline_markdown(c.strip()), pdf.unicode_ready) for c in r]
        )
    if not clean_rows:
        return

    col_count = max(len(r) for r in clean_rows)
    if col_count == 0:
        return
    norm_rows = [r + [""] * (col_count - len(r)) for r in clean_rows]

    # Avoid tiny bottom overflow starting a table on bottom 25mm
    if pdf.get_y() > 248:
        pdf.add_page()

    headings_style = FontFace(
        family=pdf.bold_font,
        color=(255, 255, 255),
        fill_color=(18, 52, 86),
        size_pt=8.3,
    )
    body_style = FontFace(
        family=pdf.body_font,
        color=(30, 41, 59),
        size_pt=8.0,
    )
    zebra_fill = (248, 250, 252)

    col_widths: tuple[float, ...] | None = None
    if col_count == 2:
        col_widths = (52.0, pdf.epw - 52.0)
    elif col_count == 3:
        col_widths = (42.0, 66.0, pdf.epw - 108.0)
    elif col_count == 4:
        col_widths = (16.0, 48.0, 58.0, pdf.epw - 122.0)

    pdf.ln(1.5)
    pdf.set_font(pdf.body_font, size=8.0)
    with pdf.table(
        width=pdf.epw,
        col_widths=col_widths,
        text_align=Align.L,
        borders_layout=TableBordersLayout.ALL,
        cell_fill_color=zebra_fill,
        cell_fill_mode="ROWS",
        line_height=4.4,
        padding=1.8,
        headings_style=headings_style,
        first_row_as_headings=True,
    ) as table:
        for row_idx, r in enumerate(norm_rows):
            row = table.row()
            for cell_txt in r:
                row.cell(cell_txt, style=None if row_idx == 0 else body_style)
    pdf.ln(2.5)


def _split_md_table_row(line: str) -> list[str]:
    trimmed = line.strip()
    if trimmed.startswith("|"):
        trimmed = trimmed[1:]
    if trimmed.endswith("|"):
        trimmed = trimmed[:-1]
    trimmed = trimmed.replace("\\|", "\x00")
    return [c.strip().replace("\x00", " / ") for c in trimmed.split("|")]


def _render_markdown_section(pdf: HandoverPDF, title: str, md_text: str) -> None:
    pdf.add_page()
    pdf.set_font(pdf.bold_font, size=14)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 7.5, _sanitize_text(title, pdf.unicode_ready))
    pdf.set_draw_color(18, 128, 120)
    pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.w - pdf.r_margin, pdf.get_y() + 1)
    pdf.ln(4)

    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        raw_line = lines[i].rstrip()
        stripped = raw_line.strip()

        # Code block handling (special visual replacement for mermaid diagram & plain ASCII diagram)
        if stripped.startswith("```"):
            lang = stripped[3:].strip().lower()
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip())
                i += 1
            i += 1
            if lang == "mermaid" or (
                lang == "text" and any("BUSY Desktop" in c for c in code_lines)
            ):
                _draw_architecture_diagram(pdf)
            elif code_lines:
                if pdf.get_y() > 255:
                    pdf.add_page()
                pdf.ln(1)
                pdf.set_font(pdf.mono_font, size=7.8)
                pdf.set_fill_color(241, 245, 249)
                pdf.set_text_color(30, 41, 59)
                for cl in code_lines:
                    _mc(pdf, 4.1, "  " + _sanitize_text(cl, pdf.unicode_ready), fill=True)
                pdf.ln(2)
            continue

        # Markdown Table parsing
        if stripped.startswith("|") and stripped.endswith("|") and "|" in stripped[1:-1]:
            table_rows: list[list[str]] = []
            while (
                i < len(lines)
                and lines[i].strip().startswith("|")
                and lines[i].strip().endswith("|")
            ):
                table_rows.append(_split_md_table_row(lines[i]))
                i += 1
            _render_table(pdf, table_rows)
            continue

        # Blockquote callout box
        if stripped.startswith(">"):
            quote_parts: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_parts.append(lines[i].strip().lstrip(">").strip())
                i += 1
            quote_text = _clean_inline_markdown(" ".join(quote_parts))
            if pdf.get_y() > 255:
                pdf.add_page()
            pdf.ln(1.5)
            pdf.set_fill_color(240, 253, 250)
            pdf.set_text_color(15, 61, 62)
            pdf.set_font(pdf.body_font, size=8.8)
            y0 = pdf.get_y()
            _mc(pdf, 4.8, "  " + _sanitize_text(quote_text, pdf.unicode_ready), fill=True)
            y1 = pdf.get_y()
            pdf.set_draw_color(18, 128, 120)
            pdf.set_line_width(0.8)
            pdf.line(pdf.l_margin, y0, pdf.l_margin, y1)
            pdf.set_line_width(0.2)
            pdf.ln(2.5)
            continue

        i += 1
        if not stripped:
            pdf.ln(1.8)
            continue
        if stripped == "---":
            pdf.set_draw_color(226, 232, 240)
            y = pdf.get_y() + 1
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(2.5)
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            text_part = _clean_inline_markdown(heading_match.group(2))
            if level == 1 and _clean_inline_markdown(title).endswith(text_part[:20]):
                continue
            if pdf.get_y() > 252:
                pdf.add_page()
            size = {1: 12.2, 2: 11.0, 3: 10.0, 4: 9.4}.get(level, 9.4)
            pdf.ln(2)
            pdf.set_font(pdf.bold_font, size=size)
            pdf.set_text_color(18, 52, 86)
            _mc(pdf, 5.6, _sanitize_text(text_part, pdf.unicode_ready))
            pdf.ln(0.6)
            continue

        clean_line = _clean_inline_markdown(stripped)
        if clean_line.startswith("- "):
            clean_line = "  • " + clean_line[2:]
        pdf.set_font(pdf.body_font, size=9.0)
        pdf.set_text_color(33, 37, 41)
        _mc(pdf, 4.7, _sanitize_text(clean_line, pdf.unicode_ready))


def build_docs_pdf_pack(
    *,
    repo_root: Path,
    pdf_out: Path,
    openapi_out: Path,
) -> tuple[Path, Path, int]:
    path_count = export_openapi_snapshot(openapi_out)

    body_ttf = _pick_font(_FONT_CANDIDATES)
    bold_ttf = _pick_font(_BOLD_CANDIDATES)
    mono_ttf = _pick_font(_MONO_CANDIDATES)
    unicode_ready = body_ttf is not None

    body_name = "HandoverBody" if body_ttf else "Helvetica"
    bold_name = "HandoverBold" if bold_ttf else body_name
    mono_name = "HandoverMono" if mono_ttf else "Courier"

    pdf = HandoverPDF(
        body_font=body_name,
        bold_font=bold_name,
        mono_font=mono_name,
        unicode_ready=unicode_ready,
    )
    pdf.alias_nb_pages()
    if body_ttf:
        pdf.add_font(body_name, fname=body_ttf)
    if bold_ttf:
        pdf.add_font(bold_name, fname=bold_ttf)
    if mono_ttf:
        pdf.add_font(mono_name, fname=mono_ttf)

    # Executive Cover Page
    pdf.add_page()
    pdf.ln(22)
    pdf.set_font(bold_name, size=24)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 11, "HISAB PILOT AI", align="C")
    pdf.ln(1)
    pdf.set_font(body_name, size=11.5)
    pdf.set_text_color(71, 85, 105)
    _mc(
        pdf,
        6,
        "Automated Receivables, Due-Date & Customer Reminder Management",
        align="C",
    )
    pdf.ln(3)
    pdf.set_draw_color(18, 128, 120)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin + 35, pdf.get_y(), pdf.w - pdf.r_margin - 35, pdf.get_y())
    pdf.set_line_width(0.2)
    pdf.ln(6)

    pdf.set_font(bold_name, size=12)
    pdf.set_text_color(18, 128, 120)
    _mc(pdf, 6.5, "PRODUCTION DEPLOYMENT & HANDOVER PACK (v0.1.0)", align="C")
    pdf.ln(8)

    meta_rows = [
        ["Document Item", "Specification"],
        ["Release Version", "v0.1.0 (Production Handover Baseline)"],
        ["Accounting Boundary", "BUSY Desktop read-only Excel/CSV integration (no write-back)"],
        ["Default Safety Mode", "DATA_MODE=demo | SEND_MODE=dry_run | AI_ENABLED=false"],
        ["Deployment Targets", "Windows Office Server / Linux Server (Docker Compose + TLS)"],
        ["OpenAPI Snapshot", f"{path_count} documented REST endpoints (docs/api/openapi.json)"],
    ]
    _render_table(pdf, meta_rows)

    pdf.ln(4)
    pdf.set_font(bold_name, size=11.5)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 6.5, "Table of Contents")
    toc_rows = [["Section", "Source Document"]] + [[t, r] for t, r in DOC_ORDER]
    _render_table(pdf, toc_rows)

    for idx_title, rel in DOC_ORDER:
        src = repo_root / rel
        if src.exists():
            _render_markdown_section(pdf, idx_title, src.read_text(encoding="utf-8"))

    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(pdf_out))
    return pdf_out, openapi_out, path_count


def main() -> None:
    parser = argparse.ArgumentParser(description="Export OpenAPI JSON & Day 10 Handover PDF Pack.")
    parser.add_argument("--pdf-out", default="docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf")
    parser.add_argument("--openapi-out", default="docs/api/openapi.json")
    args = parser.parse_args()

    repo_root = Path(".").resolve()
    pdf_path, api_path, route_count = build_docs_pdf_pack(
        repo_root=repo_root,
        pdf_out=repo_root / args.pdf_out,
        openapi_out=repo_root / args.openapi_out,
    )
    print(f"OpenAPI snapshot exported ({route_count} paths): {api_path}")
    print(f"Handover Docs Pack PDF written: {pdf_path} ({pdf_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
