# scripts/make_samples.py — sozdajom testovye fajly dlya demo i ruchnoj proverki
"""Zapusk: python scripts/make_samples.py  (iz kornya backend-a)"""
from pathlib import Path

import docx

OUT = Path(__file__).resolve().parent.parent / "sample_data"
OUT.mkdir(parents=True, exist_ok=True)


def _text_pdf(text: str) -> bytes:
    """Minimalnyj validnyj PDF s tekstom (Helvetica), bez vneshnih bibliotek."""
    stream = f"BT /F1 20 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


# DOCX s tekstom
d = docx.Document()
d.add_heading("Reglament vnutrennego kontrolya", level=1)
d.add_paragraph("Banka dolzhen hranit dokumenty ne menee 5 let.")
d.add_paragraph("Sotrudniki obyazany prohodit obuchenie kazhdyj god.")
d.save(str(OUT / "reglament.docx"))

# PDF s tekstom
(OUT / "reglament.pdf").write_bytes(_text_pdf("Regulyatornoe trebovanie: hranenie dokumentov"))

print("Gotovo. Fajly lezhat v:", OUT)
for f in sorted(OUT.iterdir()):
    print(" -", f.name)
