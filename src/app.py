"""One-page local UI for the fake internship and job detector.

Standard library only. Run it, and it opens in your browser:

    python src/app.py

No installs, no server to configure, no internet needed.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import threading
import webbrowser
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List, Tuple
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import score as scorer  # noqa: E402

PORT = int(os.environ.get("PORT", "8000"))
DB_PATH = "/tmp/history.db" if os.environ.get("VERCEL") else os.path.join(ROOT, "data", "history.db")
_DB_LOCK = threading.Lock()


def _init_db(db_path: str = DB_PATH) -> None:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    text_hash TEXT NOT NULL,
                    characters INTEGER NOT NULL,
                    score INTEGER NOT NULL,
                    rules_score INTEGER NOT NULL,
                    model_prob REAL,
                    band TEXT NOT NULL,
                    flag_ids TEXT NOT NULL
                )"""
            )


def log_check(text: str, result: dict, db_path: str = DB_PATH) -> None:
    if not (text or "").strip():
        return
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    flag_ids = ",".join(f["id"] for f in result.get("flags", []))
    with _DB_LOCK:
        _init_db(db_path)
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            with conn:
                conn.execute(
                    """INSERT INTO checks (text_hash, characters, score, rules_score, model_prob, band, flag_ids)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        text_hash,
                        int(result.get("characters", len(text))),
                        int(result.get("score", 0)),
                        int(result.get("rules_score", result.get("score", 0))),
                        result.get("model_prob"),
                        str(result.get("band", "Low")),
                        flag_ids,
                    ),
                )


def recent_checks(limit: int = 20, db_path: str = DB_PATH) -> List[dict]:
    if not os.path.exists(db_path):
        return []
    with _DB_LOCK:
        _init_db(db_path)
        with contextlib.closing(sqlite3.connect(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT id, created_at, text_hash, characters, score, rules_score, model_prob, band, flag_ids
                   FROM checks ORDER BY id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


MAX_UPLOAD_BYTES = 15 * 1024 * 1024


def _decode_pdf_literal(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == 92 and i + 1 < n:  # backslash escape
            nxt = raw[i + 1]
            escapes = {110: 10, 114: 13, 116: 9, 98: 8, 102: 12, 40: 40, 41: 41, 92: 92}
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if nxt in (10, 13):  # line continuation
                i += 2
                if nxt == 13 and i < n and raw[i] == 10:
                    i += 1
                continue
            if 48 <= nxt <= 55:  # octal \ddd
                oct_digits = bytes([nxt])
                j = i + 2
                while j < min(n, i + 4) and 48 <= raw[j] <= 55:
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="ignore")
    return out.decode("latin-1", errors="ignore")


def _decode_pdf_hex(raw: bytes) -> str:
    cleaned = re.sub(rb"\s+", b"", raw)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    try:
        data = bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return ""
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", errors="ignore")
    return data.decode("latin-1", errors="ignore")


def _extract_pdf_ops(stream: bytes) -> List[str]:
    chunks: List[str] = []
    # Match TJ arrays ([...]TJ) or single string operators ((...)Tj, <...>Tj, ', ")
    token_re = re.compile(
        rb"\[((?:[^\[\]]|\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)*)\]\s*TJ"
        rb"|\(((?:\\.|[^\\()])*)\)\s*(?:Tj|'|\"|\s)"
        rb"|<([0-9A-Fa-f\s]+)>\s*(?:Tj|'|\"|\s)",
        re.DOTALL,
    )
    for m in token_re.finditer(stream):
        if m.group(1) is not None:
            parts: List[str] = []
            for sub in re.finditer(rb"\(((?:\\.|[^\\()])*)\)|<([0-9A-Fa-f\s]+)>", m.group(1), re.DOTALL):
                if sub.group(1) is not None:
                    parts.append(_decode_pdf_literal(sub.group(1)))
                elif sub.group(2) is not None:
                    parts.append(_decode_pdf_hex(sub.group(2)))
            joined = "".join(parts)
            if joined.strip():
                chunks.append(joined)
        elif m.group(2) is not None:
            s = _decode_pdf_literal(m.group(2))
            if s.strip():
                chunks.append(s)
        elif m.group(3) is not None:
            s = _decode_pdf_hex(m.group(3))
            if s.strip():
                chunks.append(s)
    return chunks


def extract_pdf_text(data: bytes) -> str:
    """Extract selectable text from a PDF using only the Python standard library."""
    if not data.lstrip().startswith(b"%PDF"):
        return ""
    lines: List[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.DOTALL):
        raw_stream = m.group(1)
        decoded = None
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decoded = zlib.decompress(raw_stream, wbits)
                break
            except zlib.error:
                continue
        if decoded is None:
            decoded = raw_stream
        if b"BT" in decoded or b"Tj" in decoded or b"TJ" in decoded:
            lines.extend(_extract_pdf_ops(decoded))
    text = "\n".join(line.strip() for line in lines if line.strip())
    # Collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def extract_image_text(data: bytes, filename: str = "upload.png") -> tuple[str, str]:
    """Run local OCR if Tesseract or Windows OCR is available; otherwise guide manual entry."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"):
        ext = ".png"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name
    try:
        tess = shutil.which("tesseract")
        if tess:
            proc = subprocess.run(
                [tess, tmp_path, "stdout"],
                capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace",
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), "Extracted using local Tesseract OCR. Review the text before checking."

        if sys.platform == "win32":
            ps_script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
                "$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
                "$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime];"
                "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
                "$asTaskGeneric=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
                "function Await($op,$resType){$m=$asTaskGeneric.MakeGenericMethod($resType);$t=$m.Invoke($null,@($op));$t.Wait();$t.Result};"
                "$file=Await([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:OG_IMG)) ([Windows.Storage.StorageFile]);"
                "$stream=Await($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
                "$decoder=Await([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
                "$bitmap=Await($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
                "$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
                "if($null -eq $engine){exit 2};"
                "$ocr=Await($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]);"
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
                "Write-Output $ocr.Text"
            )
            env = os.environ.copy()
            env["OG_IMG"] = tmp_path
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True, text=True, timeout=20, env=env, encoding="utf-8", errors="replace",
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), "Extracted using Windows offline OCR. Review the text before checking."
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    return "", "Offline OCR is not available for this image. Read the preview above and type or paste the text into the box below."


def _pdf_safe(text: str) -> str:
    s = (text or "").replace("₹", "Rs ").replace("—", "-").replace("–", "-").replace("·", "|")
    s = s.encode("latin-1", errors="replace").decode("latin-1")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_report_pdf(result: dict, document_name: str = "Pasted Text") -> bytes:
    """Build a multi-page PDF analysis report using only Python standard library."""
    ent = result.get("entities", {})
    chk = result.get("checklists", {})
    recs = result.get("recommendations", [])
    params = result.get("parameters", [])

    raw_lines: List[Tuple[str, bool]] = [
        ("OfferGuard - Fake Job and Internship Detection Report", True),
        (f"Uploaded Document: {document_name or 'Pasted Text'}", False),
        (f"Detected Document Type: {result.get('document_type_label', 'Unknown')}", False),
        (f"Genuineness Score: {result.get('genuineness_score', 100 - result.get('score', 0))} / 100 "
         f"({result.get('genuineness_band', '')})", True),
        (f"Fraud-Risk Score: {result.get('score', 0)} / 100 ({result.get('band', 'Low')})", False),
        ("", False),
        ("Extracted Company & Offer Details", True),
        (f"Company: {ent.get('company') or 'Not provided'}  |  Domain: {ent.get('domain') or 'Not provided'}", False),
        (f"Recruiter: {', '.join(ent.get('recruiter_names') or []) or 'Not provided'}", False),
        (f"Job Title: {', '.join(ent.get('job_titles') or []) or 'Not provided'}", False),
        (f"Email(s): {', '.join(ent.get('emails') or []) or 'Not provided'}", False),
        (f"Phone(s): {', '.join(ent.get('phones') or []) or 'Not provided'}", False),
        (f"Salary/Stipend: {', '.join(ent.get('money') or []) or 'Not provided'}", False),
        (f"Location: {', '.join(ent.get('locations') or []) or 'Not provided'}  |  "
         f"GSTIN: {ent.get('gstin') or 'Not provided'}", False),
        ("", False),
        (f"Correct Details ({len(chk.get('correct', []))})", True),
    ]
    for item in chk.get("correct", []):
        raw_lines.append((f"[OK] {item['name']}: {item['value']} - {item['reason']}", False))
    if not chk.get("correct"):
        raw_lines.append(("None identified.", False))

    raw_lines.append(("", False))
    raw_lines.append((f"Incorrect or Suspicious Details ({len(chk.get('suspicious', []))})", True))
    for item in chk.get("suspicious", []):
        raw_lines.append((f"[RISK] {item['name']}: {item['value']} - {item['reason']}", False))
    if not chk.get("suspicious"):
        raw_lines.append(("None detected.", False))

    raw_lines.append(("", False))
    raw_lines.append((f"Missing / Unverified Details ({len(chk.get('missing', []))})", True))
    for item in chk.get("missing", []):
        raw_lines.append((f"[MISSING] {item['name']}: {item['reason']}", False))
    if not chk.get("missing"):
        raw_lines.append(("None missing.", False))

    raw_lines.append(("", False))
    raw_lines.append(("Recommended Actions & Corrections", True))
    for r in recs[:12]:
        raw_lines.append((f"- {r['parameter']}: {r['recommendation']}", False))

    raw_lines.append(("", False))
    raw_lines.append(("Parameter-Wise Verification Sources", True))
    for p in params:
        if p.get("relevant"):
            raw_lines.append((f"- {p['name']} [{p['status'].upper()}]: {p['source']}", False))

    raw_lines.append(("", False))
    raw_lines.append(("Disclaimer & Assessment", True))
    raw_lines.append((
        "OfferGuard reports risk indicators and verification checklists, not legal proof. "
        "Missing details alone do not mean an offer is fake. If money has moved, call 1930, "
        "file at cybercrime.gov.in, or report on sancharsaathi.gov.in.",
        False,
    ))

    wrapped: List[Tuple[str, bool]] = []
    for text, bold in raw_lines:
        if not text:
            wrapped.append(("", False))
            continue
        for sub in textwrap.wrap(text, width=88, break_long_words=True):
            wrapped.append((sub, bold))

    lines_per_page = 48
    pages = [wrapped[i:i + lines_per_page] for i in range(0, len(wrapped), lines_per_page)] or [[("", False)]]

    # Build PDF objects: 1=Catalog, 2=Pages, 3=Font Regular, 4=Font Bold, then pairs of (Page, Content)
    objects: List[bytes] = []
    page_obj_ids: List[int] = []
    next_id = 5
    page_entries: List[Tuple[int, int, bytes]] = []
    for page_lines in pages:
        stream_cmds = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
        for line, bold in page_lines:
            font = "/F2 11 Tf" if bold else "/F1 10 Tf"
            stream_cmds.append(f"{font} ({_pdf_safe(line)}) Tj T*")
        stream_cmds.append("ET")
        stream_data = "\n".join(stream_cmds).encode("latin-1")
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)
        page_entries.append((page_id, content_id, stream_data))

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")
    for page_id, content_id, stream_data in page_entries:
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def load_samples():
    out = []
    d = os.path.join(ROOT, "samples")
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d)):
        if not name.endswith(".txt"):
            continue
        with open(os.path.join(d, name), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        body = "\n".join(l for l in lines if not l.startswith("#")).strip()
        label = name[:-4].split("-", 1)[-1].replace("-", " ")
        out.append({"name": label[:1].upper() + label[1:], "text": body})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "FakeJobDetector/1.0"

    def log_message(self, fmt, *args):  # keep the console quiet
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body, ctype):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "ui.html"), encoding="utf-8") as fh:
                self._send(200, fh.read(), "text/html; charset=utf-8")
            return
        if path == "/api/samples":
            self._send(200, json.dumps(load_samples()), "application/json")
            return
        if path == "/api/health":
            self._send(200, json.dumps({"ok": True}), "application/json")
            return
        if path == "/api/history":
            self._send(200, json.dumps(recent_checks()), "application/json")
            return
        self._send(404, json.dumps({"error": "not found"}), "application/json")

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/score", "/api/extract", "/api/report-pdf"):
            self._send(404, json.dumps({"error": "not found"}), "application/json")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > MAX_UPLOAD_BYTES * 2:
                self._send(413, json.dumps({"error": "Request too large (limit 15 MB)."}), "application/json")
                return
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:  # noqa: BLE001
            self._send(400, json.dumps({"error": str(exc)}), "application/json")
            return

        if path == "/api/extract":
            kind = (payload.get("kind") or "").lower()
            filename = payload.get("filename") or ""
            b64 = payload.get("data_base64") or ""
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            try:
                raw = base64.b64decode(b64, validate=True)
            except Exception:  # noqa: BLE001
                self._send(400, json.dumps({"ok": False, "text": "", "note": "Invalid file payload."}), "application/json")
                return
            if len(raw) > MAX_UPLOAD_BYTES:
                self._send(413, json.dumps({"ok": False, "text": "", "note": "File exceeds 15 MB limit."}), "application/json")
                return
            if kind == "pdf":
                text = extract_pdf_text(raw)
                if text:
                    self._send(200, json.dumps({"ok": True, "text": text, "note": "Extracted selectable text from the PDF. Review it before checking."}), "application/json")
                else:
                    self._send(200, json.dumps({"ok": False, "text": "", "note": "No selectable text found in this PDF (it may be scanned or use custom font encoding). Paste the text into the box below."}), "application/json")
                return
            if kind == "image":
                text, note = extract_image_text(raw, filename)
                self._send(200, json.dumps({"ok": bool(text), "text": text, "note": note}), "application/json")
                return
            self._send(400, json.dumps({"ok": False, "text": "", "note": "Unsupported file kind."}), "application/json")
            return

        if path == "/api/report-pdf":
            text = payload.get("text", "")
            checks = payload.get("checks", {}) or {}
            company = payload.get("company", "") or ""
            gstin = payload.get("gstin", "") or ""
            doc_name = payload.get("document_name") or "Pasted Text"
            result = scorer.score_text(text, checks, company=company, gstin=gstin)
            pdf_bytes = build_report_pdf(result, document_name=doc_name)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", 'attachment; filename="OfferGuard-Report.pdf"')
            self.send_header("Content-Length", str(len(pdf_bytes)))
            self.end_headers()
            self.wfile.write(pdf_bytes)
            return

        text = payload.get("text", "")
        checks = payload.get("checks", {}) or {}
        company = payload.get("company", "") or ""
        gstin = payload.get("gstin", "") or ""
        result = scorer.score_text(text, checks, company=company, gstin=gstin)
        try:
            log_check(text, result)
        except Exception:  # noqa: BLE001
            pass
        self._send(200, json.dumps(result), "application/json")


def main():
    os.chdir(ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Fake internship and job detector running at {url}")
    print("Press Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
