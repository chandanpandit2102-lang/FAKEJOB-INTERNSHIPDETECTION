"""One-page local UI for the fake internship and job detector.

Standard library only. Run it, and it opens in your browser:

    python src/app.py

No installs, no server to configure, no internet needed.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
        self._send(404, json.dumps({"error": "not found"}), "application/json")

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/score", "/api/extract"):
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

        text = payload.get("text", "")
        checks = payload.get("checks", {}) or {}
        company = payload.get("company", "") or ""
        gstin = payload.get("gstin", "") or ""
        result = scorer.score_text(text, checks, company=company, gstin=gstin)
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
