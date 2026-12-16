"""Document exports for transcript segments: Markdown and minimal DOCX.

The DOCX writer builds a small OOXML package with :mod:`zipfile` (no extra
dependency) and marks paragraphs/run as right-to-left so Persian transcripts
open cleanly in Word or LibreOffice.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _clock(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0.0))))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%02d:%02d" % (minutes, secs)


def _rows(segments: list[dict], field_name: str) -> list[dict]:
    rows = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        text = str(segment.get(field_name) or "").strip()
        if not text:
            continue
        rows.append(
            {
                "start": float(segment.get("start") or 0.0),
                "end": float(segment.get("end") or 0.0),
                "speaker": str(segment.get("speaker") or "").strip(),
                "text": text,
            }
        )
    return rows


def build_markdown(
    name: str,
    segments: list[dict],
    field_name: str = "text",
    duration: float = 0.0,
) -> str:
    """Readable Markdown transcript with timestamps and speakers."""
    title = str(name or "transcript").strip() or "transcript"
    label = "ترجمه" if field_name == "translation" else "متن اصلی"
    lines = ["# " + title, ""]
    meta = ["نوع: %s" % label]
    if duration:
        meta.append("مدت: %s" % _clock(duration))
    lines.append("_%s_" % " · ".join(meta))
    lines.append("")
    rows = _rows(segments, field_name)
    if not rows:
        lines.append("_(خالی)_")
    for row in rows:
        stamp = _clock(row["start"])
        speaker = (
            " **گوینده %s:**" % row["speaker"] if row["speaker"] else ""
        )
        text = row["text"].replace("\n", "  \n")
        lines.append("- `[%s]`%s %s" % (stamp, speaker, text))
    return "\n".join(lines).strip() + "\n"


def _run(text: str, *, bold: bool = False, ltr: bool = False) -> str:
    props = "<w:rPr>%s<w:rtl w:val=\"%d\"/></w:rPr>" % (
        "<w:b/>" if bold else "",
        0 if ltr else 1,
    )
    return (
        '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>'
        % (props, escape(text))
    )


def _paragraph(runs: str, *, bidirectional: bool = True) -> str:
    props = "<w:pPr><w:bidi/></w:pPr>" if bidirectional else ""
    return "<w:p>%s%s</w:p>" % (props, runs)


def _document_xml(
    name: str, segments: list[dict], field_name: str, duration: float
) -> str:
    label = "ترجمه" if field_name == "translation" else "متن اصلی"
    paragraphs = [
        _paragraph(_run(str(name or "transcript"), bold=True)),
        _paragraph(
            _run("%s%s" % (label, (" — مدت %s" % _clock(duration)) if duration else ""))
        ),
    ]
    for row in _rows(segments, field_name):
        runs = [_run("[%s] " % _clock(row["start"]), ltr=True)]
        if row["speaker"]:
            runs.append(_run("گوینده %s: " % row["speaker"], bold=True))
        runs.append(_run(row["text"]))
        paragraphs.append(_paragraph("".join(runs)))
    if not _rows(segments, field_name):
        paragraphs.append(_paragraph(_run("(خالی)")))
    body = "".join(paragraphs)
    section = (
        "<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
        "<w:pgMar w:top=\"1134\" w:right=\"1134\" w:bottom=\"1134\" "
        "w:left=\"1134\" w:header=\"708\" w:footer=\"708\" w:gutter=\"0\"/>"
        "<w:bidi/></w:sectPr>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s"><w:body>%s%s</w:body></w:document>'
        % (W_NS, body, section)
    )


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)

_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)


def build_docx(
    name: str,
    segments: list[dict],
    field_name: str = "text",
    duration: float = 0.0,
) -> bytes:
    """Return a minimal RTL-friendly .docx package as bytes."""
    xml = _document_xml(name, segments, field_name, duration)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()
