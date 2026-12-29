"""Letter-sized compliance evidence tables using the PDF standard fonts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import IO, Any

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

_LEFT = 36
_BOTTOM = 55
_PADDING = 6
_LEADING = 11
_BODY_SIZE = 8
_EVIDENCE_WIDTHS = (112, 132, 86, 210)
_SUMMARY_WIDTHS = (244, 296)
_HEADERS = ("Control", "Claim type", "Result", "Evidence reference")
_FIELDS = ("control_id", "claim_type", "result", "evidence_ref")


def _font(name: str) -> DictionaryObject:
    return DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(name),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )


def _wrap(value: str, width: int) -> list[str]:
    # Courier has a fixed advance of 600/1000 em for every glyph.
    limit = (width - 2 * _PADDING) * 10 // (6 * _BODY_SIZE)
    lines = [""]
    for char in value:
        # Keep each control or unsupported Unicode character visible and intact.
        glyph = (
            char.encode("cp1252", "backslashreplace").decode("cp1252")
            if char.isprintable()
            else repr(char)[1:-1]
        )
        if len(lines[-1]) + len(glyph) > limit:
            lines.append("")
        lines[-1] += glyph
    return lines


class _Page:
    def __init__(
        self, report: dict[str, Any], number: int, *, continued: bool = False
    ) -> None:
        self.commands: list[str] = []
        self.number = number
        self.has_records = False
        self.top = 640
        self.text(36, 747, "DataLogicEngine", "Bold", 11)
        self.text(522, 747, f"Page {number}")
        self.text(
            36,
            719,
            f"{report['framework_map']} Control-Map Self-Assessment Evidence",
            "Bold",
            17,
        )
        self.text(36, 697, f"Report ID: {report['report_id']}")
        self.text(338, 697, f"Generated: {report['generated_at']}")
        self.text(
            36,
            677,
            "This application-generated report is not an independent audit, attestation, or certification.",
        )
        period = report["period"]
        self.text(_LEFT, 658, f"Period start {period['start']}", "Mono", _BODY_SIZE)
        self.text(312, 658, f"Period end {period['end']}", "Mono", _BODY_SIZE)
        if number == 1:
            self.summary(report)
            self.top -= 16
        heading = "Versioned evidence records"
        if continued:
            heading += " (record continued)"
        self.text(_LEFT, self.top - 10, heading, "Bold", 12)
        self.top -= 22
        self.row(_HEADERS, _EVIDENCE_WIDTHS, header=True)

    def text(
        self, x: int, y: int, value: str, font: str = "Regular", size: int = 9
    ) -> None:
        # Hex text operands keep all supplied data out of PDF operator syntax.
        encoded = value.encode("cp1252").hex()
        self.commands.append(f"BT /{font} {size} Tf {x} {y} Td <{encoded}> Tj ET")

    def summary(self, report: dict[str, Any]) -> None:
        summary = report["summary"]
        rate = summary["pass_rate"]
        self.row(("Evidence metric", "Value"), _SUMMARY_WIDTHS, header=True)
        for name, value in (
            ("Framework map", report["framework_map"]),
            ("Overall check result", summary["overall_result"]),
            ("Evidence records", summary["record_count"]),
            ("Measured checks", summary["measured_check_count"]),
            ("Passed checks", summary["passed_check_count"]),
            ("Pass rate", "Not measured" if rate is None else f"{rate:.1%}"),
        ):
            self.row((name, str(value)), _SUMMARY_WIDTHS)

    @property
    def available_record_lines(self) -> int:
        # Reserve a full-width execution row with each record, including continuations.
        execution_height = _LEADING + 2 * _PADDING
        return (self.top - _BOTTOM - execution_height - 2 * _PADDING) // _LEADING

    def row(
        self,
        cells: Sequence[str | list[str]],
        widths: Sequence[int],
        *,
        header: bool = False,
    ) -> None:
        lines = [[cell] if isinstance(cell, str) else cell for cell in cells]
        height = max(map(len, lines)) * _LEADING + 2 * _PADDING
        bottom = self.top - height
        x = _LEFT
        if header:
            self.commands.append(
                f"0.87 0.93 0.96 rg {x} {bottom} {sum(widths)} {height} re f"
            )
        self.commands.append("0.07 0.15 0.24 rg 0.72 0.79 0.83 RG 0.5 w")
        for column, width in zip(lines, widths, strict=True):
            self.commands.append(f"{x} {bottom} {width} {height} re S")
            y = self.top - _PADDING - _BODY_SIZE
            for line in column:
                self.text(
                    x + _PADDING, y, line, "Bold" if header else "Mono", _BODY_SIZE
                )
                y -= _LEADING
            x += width
        self.top = bottom

    def append_to(self, writer: PdfWriter) -> None:
        page = writer.add_blank_page(width=612, height=792)
        fonts = DictionaryObject(
            {
                NameObject("/Regular"): _font("/Helvetica"),
                NameObject("/Bold"): _font("/Helvetica-Bold"),
                NameObject("/Mono"): _font("/Courier"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        stream.set_data("\n".join(self.commands).encode("ascii"))
        page.replace_contents(stream.flate_encode())


def write_evidence_pdf(report: dict[str, Any], stream: IO[bytes]) -> None:
    """Render normalized evidence, repeating column labels on each page."""
    writer = PdfWriter()
    page = _Page(report, 1)
    records = report["evidence_records"]
    if not records:
        page.row(("No evidence supplied", "-", "not_measured", "-"), _EVIDENCE_WIDTHS)
    for record in records:
        columns = [
            _wrap(record[field], width)
            for field, width in zip(_FIELDS, _EVIDENCE_WIDTHS, strict=True)
        ]
        length = max(map(len, columns))
        if page.has_records and length > page.available_record_lines:
            page.append_to(writer)
            page = _Page(report, page.number + 1)
        offset = 0
        while offset < length:
            end = min(length, offset + page.available_record_lines)
            page.row(
                (f"Executed {record['executed_at']}",),
                (sum(_EVIDENCE_WIDTHS),),
            )
            page.row([c[offset:end] for c in columns], _EVIDENCE_WIDTHS)
            page.has_records = True
            offset = end
            if offset < length:
                page.append_to(writer)
                page = _Page(report, page.number + 1, continued=True)
    page.append_to(writer)
    writer.write(stream)
