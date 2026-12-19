"""Minimal pure-Python PDF generator (no external dependencies required).

Generates valid PDF 1.4 documents with Helvetica/Helvetica-Bold fonts,
structured headers, key-value metadata, ruled tables, and automatic pagination.
"""

from __future__ import annotations

from typing import Sequence


def _pdf_escape(text: str) -> str:
    """Escape text for PDF literal strings using safe WinAnsi/ASCII characters."""
    cleaned = (
        str(text if text is not None else "")
        .replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2022", "*")
    )
    cleaned = cleaned.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class SimplePDF:
    """A4 portrait PDF builder with crisp table and section helpers."""

    PAGE_W = 595.28
    PAGE_H = 841.89
    MARGIN_L = 42.0
    MARGIN_R = 42.0
    TOP_Y = 795.0
    BOTTOM_Y = 52.0

    def __init__(self, title: str, subtitle: str = "", footer_note: str = "Donation Inventory Tracker") -> None:
        self.title = title
        self.subtitle = subtitle
        self.footer_note = footer_note
        self.pages: list[list[str]] = []
        self.y = self.TOP_Y
        self._new_page(first=True)

    @property
    def content_w(self) -> float:
        return self.PAGE_W - self.MARGIN_L - self.MARGIN_R

    def _ops(self) -> list[str]:
        return self.pages[-1]

    def _new_page(self, first: bool = False) -> None:
        self.pages.append([])
        self.y = self.TOP_Y
        # Subtle top brand bar
        self._rect(0, self.PAGE_H - 12, self.PAGE_W, 12, fill_rgb=(0.075, 0.306, 0.290))
        if first:
            self._text(self.MARGIN_L, self.y, self.title, size=18, bold=True, rgb=(0.06, 0.14, 0.16))
            self.y -= 18
            if self.subtitle:
                self._text(self.MARGIN_L, self.y, self.subtitle, size=10, rgb=(0.35, 0.42, 0.45))
                self.y -= 14
            self._line(self.MARGIN_L, self.y, self.PAGE_W - self.MARGIN_R, self.y, rgb=(0.82, 0.86, 0.88))
            self.y -= 18
        else:
            self._text(self.MARGIN_L, self.y, f"{self.title} (continued)", size=11, bold=True, rgb=(0.25, 0.33, 0.36))
            self.y -= 14
            self._line(self.MARGIN_L, self.y, self.PAGE_W - self.MARGIN_R, self.y, rgb=(0.82, 0.86, 0.88))
            self.y -= 16

    def _ensure_space(self, needed: float) -> None:
        if self.y - needed < self.BOTTOM_Y:
            self._new_page(first=False)

    def _rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill_rgb: tuple[float, float, float] | None = None,
        stroke_rgb: tuple[float, float, float] | None = None,
    ) -> None:
        parts = ["q"]
        if fill_rgb:
            parts.append(f"{fill_rgb[0]:.3f} {fill_rgb[1]:.3f} {fill_rgb[2]:.3f} rg")
        if stroke_rgb:
            parts.append(f"{stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG 0.6 w")
        op = "B" if (fill_rgb and stroke_rgb) else ("f" if fill_rgb else "S")
        parts.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op}")
        parts.append("Q")
        self._ops().append(" ".join(parts))

    def _line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        rgb: tuple[float, float, float] = (0.8, 0.84, 0.86),
        width: float = 0.6,
    ) -> None:
        self._ops().append(
            f"q {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q"
        )

    def _text(
        self,
        x: float,
        y: float,
        text: str,
        size: float = 9.5,
        bold: bool = False,
        rgb: tuple[float, float, float] = (0.12, 0.16, 0.20),
    ) -> None:
        font = "/F2" if bold else "/F1"
        self._ops().append(
            f"BT {font} {size:.1f} Tf {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"1 0 0 1 {x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET"
        )

    def add_section_title(self, text: str) -> None:
        self._ensure_space(28)
        self.y -= 6
        self._text(self.MARGIN_L, self.y, text, size=11.5, bold=True, rgb=(0.075, 0.306, 0.290))
        self.y -= 14

    def add_paragraph(self, text: str, max_chars: int = 98, size: float = 9.2) -> None:
        words = str(text or "").split()
        if not words:
            self.y -= 8
            return
        line = ""
        lines: list[str] = []
        for word in words:
            candidate = f"{line} {word}".strip()
            if len(candidate) > max_chars and line:
                lines.append(line)
                line = word
            else:
                line = candidate
        if line:
            lines.append(line)
        for ln in lines:
            self._ensure_space(14)
            self._text(self.MARGIN_L, self.y, ln, size=size, rgb=(0.2, 0.26, 0.3))
            self.y -= 13
        self.y -= 4

    def add_kv_grid(self, pairs: Sequence[tuple[str, str]], cols: int = 2) -> None:
        col_w = self.content_w / cols
        row_h = 28.0
        for i in range(0, len(pairs), cols):
            self._ensure_space(row_h + 6)
            chunk = pairs[i : i + cols]
            for j, (label, val) in enumerate(chunk):
                x = self.MARGIN_L + j * col_w
                self._text(x, self.y, str(label).upper(), size=7.2, bold=True, rgb=(0.45, 0.50, 0.55))
                self._text(x, self.y - 12, str(val or "-")[:48], size=9.5, rgb=(0.10, 0.14, 0.18))
            self.y -= row_h
        self.y -= 4

    def add_table(self, headers: Sequence[str], rows: Sequence[Sequence[str]], col_ratios: Sequence[float]) -> None:
        total_ratio = sum(col_ratios)
        widths = [self.content_w * (r / total_ratio) for r in col_ratios]
        header_h = 20.0
        row_h = 18.0

        def draw_header() -> None:
            self._ensure_space(header_h + row_h)
            self._rect(self.MARGIN_L, self.y - header_h + 4, self.content_w, header_h, fill_rgb=(0.93, 0.96, 0.96))
            x = self.MARGIN_L
            for h_text, w in zip(headers, widths):
                self._text(x + 5, self.y - 9, str(h_text), size=8.0, bold=True, rgb=(0.075, 0.306, 0.290))
                x += w
            self.y -= header_h

        draw_header()
        if not rows:
            self._ensure_space(row_h)
            self._text(self.MARGIN_L + 5, self.y - 8, "No records found.", size=8.5, rgb=(0.45, 0.5, 0.55))
            self.y -= row_h + 6
            return

        for idx, row in enumerate(rows):
            if self.y - row_h < self.BOTTOM_Y:
                self._new_page(first=False)
                draw_header()
            if idx % 2 == 1:
                self._rect(self.MARGIN_L, self.y - row_h + 4, self.content_w, row_h, fill_rgb=(0.98, 0.99, 0.99))
            x = self.MARGIN_L
            for cell, w in zip(row, widths):
                max_chars = max(6, int((w - 8) / 4.6))
                val = str(cell if cell is not None else "-")
                if len(val) > max_chars:
                    val = val[: max_chars - 2] + ".."
                self._text(x + 5, self.y - 8, val, size=8.2, rgb=(0.14, 0.19, 0.22))
                x += w
            self._line(
                self.MARGIN_L,
                self.y - row_h + 4,
                self.PAGE_W - self.MARGIN_R,
                self.y - row_h + 4,
                rgb=(0.90, 0.92, 0.94),
                width=0.4,
            )
            self.y -= row_h
        self.y -= 10

    def add_signature_block(self, labels: Sequence[str]) -> None:
        self._ensure_space(54)
        self.y -= 14
        col_w = (self.content_w - 20 * (len(labels) - 1)) / len(labels)
        for i, lbl in enumerate(labels):
            x = self.MARGIN_L + i * (col_w + 20)
            self._line(x, self.y - 22, x + col_w, self.y - 22, rgb=(0.45, 0.50, 0.55), width=0.7)
            self._text(x, self.y - 34, lbl, size=8.2, rgb=(0.35, 0.42, 0.46))
        self.y -= 48

    def render(self) -> bytes:
        """Assemble the complete PDF bytes."""
        total_pages = len(self.pages)
        for idx, ops in enumerate(self.pages, start=1):
            # Footer on each page
            self._ops_footer(ops, idx, total_pages)

        objects: list[bytes] = []

        def add_obj(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog_id = add_obj(b"")  # placeholder
        pages_id = add_obj(b"")  # placeholder
        f1_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

        page_ids: list[int] = []
        for ops in self.pages:
            stream = "\n".join(ops).encode("latin-1", errors="replace")
            content_id = add_obj(
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
            )
            page_id = add_obj(
                (
                    f"<< /Type /Page /Parent {pages_id} 0 R "
                    f"/MediaBox [0 0 {self.PAGE_W:.2f} {self.PAGE_H:.2f}] "
                    f"/Resources << /Font << /F1 {f1_id} 0 R /F2 {f2_id} 0 R >> >> "
                    f"/Contents {content_id} 0 R >>"
                ).encode("ascii")
            )
            page_ids.append(page_id)

        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
        objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

        buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for idx, obj in enumerate(objects, start=1):
            offsets.append(len(buf))
            buf.extend(f"{idx} 0 obj\n".encode("ascii"))
            buf.extend(obj)
            buf.extend(b"\nendobj\n")

        xref_pos = len(buf)
        buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        buf.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        buf.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
                "ascii"
            )
        )
        return bytes(buf)

    def _ops_footer(self, ops: list[str], page_no: int, total_pages: int) -> None:
        y_line = 38.0
        ops.append(
            f"q 0.850 0.880 0.900 RG 0.50 w {self.MARGIN_L:.2f} {y_line:.2f} m {self.PAGE_W - self.MARGIN_R:.2f} {y_line:.2f} l S Q"
        )
        ops.append(
            f"BT /F1 8.0 Tf 0.450 0.500 0.550 rg 1 0 0 1 {self.MARGIN_L:.2f} 25.00 Tm ({_pdf_escape(self.footer_note)}) Tj ET"
        )
        page_label = f"Page {page_no} of {total_pages}"
        ops.append(
            f"BT /F1 8.0 Tf 0.450 0.500 0.550 rg 1 0 0 1 {self.PAGE_W - self.MARGIN_R - 55:.2f} 25.00 Tm ({_pdf_escape(page_label)}) Tj ET"
        )
