"""Export OpenAPI JSON snapshot and compile the Day 10 Handover Docs Pack PDF."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import WrapMode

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
    ("14. Release & PDF §16.1 Go-Live Checklist", "docs/release-checklist.md"),
    ("15. Architecture Decisions Log", "docs/decisions.md"),
    ("16. Day 9 Verification & Test Report", "docs/test-report.md"),
)

_FONT_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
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


class HandoverPDF(FPDF):
    def __init__(self, body_font: str, mono_font: str, unicode_ready: bool) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.body_font = body_font
        self.mono_font = mono_font
        self.unicode_ready = unicode_ready
        self.set_auto_page_break(auto=True, margin=16)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font(self.body_font, size=8)
        self.set_text_color(110, 118, 129)
        self.cell(0, 6, "HisabPilot AI v0.1.0 - Production Deployment & Handover Pack", align="L")
        self.ln(7)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.body_font, size=8)
        self.set_text_color(110, 118, 129)
        self.cell(0, 6, f"Page {self.page_no()}", align="R")


def export_openapi_snapshot(out_path: Path) -> int:
    from apps.api.main import app

    schema = app.openapi()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    return len(schema.get("paths") or {})


def _mc(pdf: HandoverPDF, h: float, text: str, *, align: str = "L", fill: bool = False) -> None:
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(
        pdf.epw,
        h,
        text,
        align=align,
        fill=fill,
        wrapmode=WrapMode.CHAR if len(text) > 85 and " " not in text else WrapMode.WORD,
    )


def _render_markdown_section(pdf: HandoverPDF, title: str, md_text: str) -> None:
    pdf.add_page()
    pdf.set_font(pdf.body_font, size=15)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 8, _sanitize_text(title, pdf.unicode_ready))
    pdf.set_draw_color(18, 128, 120)
    pdf.line(10, pdf.get_y() + 1, 200, pdf.get_y() + 1)
    pdf.ln(4)

    in_code = False
    for raw_line in md_text.splitlines():
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            in_code = not in_code
            pdf.ln(1.5)
            continue

        safe = _sanitize_text(line, pdf.unicode_ready)
        if in_code:
            pdf.set_font(pdf.mono_font, size=8)
            pdf.set_fill_color(244, 246, 248)
            pdf.set_text_color(30, 41, 59)
            _mc(pdf, 4.3, safe or " ", fill=True)
            continue

        stripped = safe.strip()
        if not stripped:
            pdf.ln(2.2)
            continue
        if stripped == "---":
            pdf.set_draw_color(210, 215, 220)
            y = pdf.get_y() + 1
            pdf.line(10, y, 200, y)
            pdf.ln(3)
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            text_part = heading_match.group(2)
            size = {1: 13, 2: 11.5, 3: 10.5, 4: 9.8}.get(level, 9.8)
            pdf.ln(2)
            pdf.set_font(pdf.body_font, size=size)
            pdf.set_text_color(18, 52, 86)
            _mc(pdf, 6, text_part)
            continue

        pdf.set_font(pdf.body_font, size=9.2)
        pdf.set_text_color(33, 37, 41)
        clean_md = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
        clean_md = clean_md.replace("**", "")
        _mc(pdf, 4.8, clean_md)


def build_docs_pdf_pack(
    *,
    repo_root: Path,
    pdf_out: Path,
    openapi_out: Path,
) -> tuple[Path, Path, int]:
    path_count = export_openapi_snapshot(openapi_out)

    body_ttf = _pick_font(_FONT_CANDIDATES)
    mono_ttf = _pick_font(_MONO_CANDIDATES)
    unicode_ready = body_ttf is not None

    pdf = HandoverPDF(
        body_font="HandoverBody" if body_ttf else "Helvetica",
        mono_font="HandoverMono" if mono_ttf else "Courier",
        unicode_ready=unicode_ready,
    )
    if body_ttf:
        pdf.add_font("HandoverBody", fname=body_ttf)
    if mono_ttf:
        pdf.add_font("HandoverMono", fname=mono_ttf)

    # Cover Page
    pdf.add_page()
    pdf.ln(35)
    pdf.set_font(pdf.body_font, size=24)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 12, "HISAB PILOT AI", align="C")
    pdf.ln(2)
    pdf.set_font(pdf.body_font, size=13)
    pdf.set_text_color(18, 128, 120)
    _mc(
        pdf,
        8,
        "Production Deployment, Operations & Handover Documentation Pack (v0.1.0)",
        align="C",
    )
    pdf.ln(8)
    pdf.set_font(pdf.body_font, size=10)
    pdf.set_text_color(70, 78, 86)
    _mc(
        pdf,
        6,
        (
            "Local-first accounts receivable follow-up & notification platform for BUSY Desktop.\n"
            f"Compiled pack: {len(DOC_ORDER)} operational guides & {path_count} OpenAPI endpoints."
        ),
        align="C",
    )
    pdf.ln(14)
    pdf.set_font(pdf.body_font, size=12)
    pdf.set_text_color(18, 52, 86)
    _mc(pdf, 7, "Table of Contents")
    pdf.ln(2)
    pdf.set_font(pdf.body_font, size=9.5)
    pdf.set_text_color(40, 44, 52)
    for idx_title, rel in DOC_ORDER:
        _mc(pdf, 5.2, f"  {idx_title}  ({rel})")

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
