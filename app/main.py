from __future__ import annotations

import base64
import csv
import difflib
import datetime as dt
import html
import io
import json
import math
import os
import re
import shutil
import subprocess
import secrets
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

import fitz
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
_legacy_data_dir = Path.home() / "PDFProEditorData"
_default_data_dir = Path.home() / "NusantaraProEditorData"
if os.environ.get("PDFPRO_DATA_DIR"):
    DATA_DIR = Path(os.environ["PDFPRO_DATA_DIR"])
else:
    # Keep using an existing v1.0–v1.2 data folder so users do not lose access
    # to their previously uploaded PDFs after the application rename.
    DATA_DIR = _legacy_data_dir if _legacy_data_dir.exists() else _default_data_dir
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Optional shared-password protection for internet deployment. Local use remains
# unchanged unless PDFPRO_REQUIRE_AUTH=1 is explicitly enabled.
_basic_auth = HTTPBasic(auto_error=False)


def require_access(request: Request, credentials: HTTPBasicCredentials | None = Depends(_basic_auth)) -> None:
    # Render health checks must remain reachable without interactive Basic Auth.
    if request.url.path == "/api/health":
        return

    enabled = os.environ.get("PDFPRO_REQUIRE_AUTH", "0").strip().lower() in {"1", "true", "yes"}
    if not enabled:
        return

    expected_user = os.environ.get("PDFPRO_AUTH_USER", "")
    expected_password = os.environ.get("PDFPRO_AUTH_PASSWORD", "")
    if not expected_user or not expected_password:
        raise HTTPException(status_code=503, detail="Akses aplikasi belum dikonfigurasi oleh administrator.")

    valid = (
        credentials is not None
        and secrets.compare_digest(credentials.username, expected_user)
        and secrets.compare_digest(credentials.password, expected_password)
    )
    if not valid:
        raise HTTPException(
            status_code=401,
            detail="Autentikasi diperlukan untuk mengakses NUSANTARA PDF PRO EDITOR.",
            headers={"WWW-Authenticate": 'Basic realm="NUSANTARA PDF PRO EDITOR", charset="UTF-8"'},
        )


app = FastAPI(
    title="NUSANTARA PDF PRO EDITOR",
    version="2.0.2",
    description="NUSANTARA PDF PRO EDITOR — PDF Reader & Editor",
    dependencies=[Depends(require_access)],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path == "/" or request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Vary"] = "Authorization"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def pdf_path(file_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", file_id or ""):
        raise HTTPException(status_code=400, detail="ID dokumen tidak valid.")
    path = DATA_DIR / f"{file_id}.pdf"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")
    return path


def meta_path(file_id: str) -> Path:
    return DATA_DIR / f"{file_id}.json"


def read_meta(file_id: str) -> dict[str, Any]:
    path = meta_path(file_id)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"filename": "document.pdf"}


def write_meta(file_id: str, data: dict[str, Any]) -> None:
    meta_path(file_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def open_document(file_id: str) -> fitz.Document:
    path = pdf_path(file_id)
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"PDF tidak dapat dibuka: {exc}")
    if doc.is_encrypted:
        doc.close()
        raise HTTPException(status_code=400, detail="PDF dilindungi kata sandi. Buka proteksi PDF terlebih dahulu.")
    return doc


HISTORY_LIMIT = 25


def history_dirs(file_id: str) -> tuple[Path, Path]:
    root = DATA_DIR / ".history" / file_id
    undo_dir = root / "undo"
    redo_dir = root / "redo"
    undo_dir.mkdir(parents=True, exist_ok=True)
    redo_dir.mkdir(parents=True, exist_ok=True)
    return undo_dir, redo_dir


def trim_history(folder: Path) -> None:
    snapshots = sorted(folder.glob("*.pdf"))
    for old in snapshots[:-HISTORY_LIMIT]:
        old.unlink(missing_ok=True)


def history_state(file_id: str) -> dict[str, bool]:
    undo_dir, redo_dir = history_dirs(file_id)
    return {
        "can_undo": any(undo_dir.glob("*.pdf")),
        "can_redo": any(redo_dir.glob("*.pdf")),
        "limit": HISTORY_LIMIT,
    }


def save_document(doc: fitz.Document, file_id: str) -> None:
    path = pdf_path(file_id)
    temp_path = path.with_name(path.stem + ".saving.pdf")
    try:
        doc.save(str(temp_path), garbage=4, deflate=True, clean=True)
        doc.close()

        # Store the current document before replacing it. All editing routes use
        # this function, so text edits, annotations, OCR, and page operations
        # automatically enter the same undo/redo history.
        undo_dir, redo_dir = history_dirs(file_id)
        if path.exists():
            snapshot_name = f"{time.time_ns()}_{uuid.uuid4().hex}.pdf"
            shutil.copy2(path, undo_dir / snapshot_name)
            for redo_snapshot in redo_dir.glob("*.pdf"):
                redo_snapshot.unlink(missing_ok=True)
            trim_history(undo_dir)

        os.replace(temp_path, path)
    except Exception:
        try:
            doc.close()
        except Exception:
            pass
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise


def page_or_404(doc: fitz.Document, page_index: int) -> fitz.Page:
    if page_index < 0 or page_index >= doc.page_count:
        raise HTTPException(status_code=404, detail="Nomor halaman di luar dokumen.")
    return doc[page_index]


def span_has_underline(page: fitz.Page, span_rect: fitz.Rect) -> bool:
    """Detect a thin horizontal vector line immediately below a text span."""
    x0, x1 = span_rect.x0, span_rect.x1
    if x1 <= x0:
        return False
    for drawing in page.get_drawings():
        for item in drawing.get("items", []):
            try:
                if item[0] == "l":
                    p1, p2 = item[1], item[2]
                    if abs(p1.y - p2.y) > 1.25:
                        continue
                    line_y = (p1.y + p2.y) / 2
                    line_x0, line_x1 = sorted((p1.x, p2.x))
                elif item[0] == "re":
                    rect = fitz.Rect(item[1])
                    if rect.height > 1.5:
                        continue
                    line_y = (rect.y0 + rect.y1) / 2
                    line_x0, line_x1 = rect.x0, rect.x1
                else:
                    continue
                overlap = max(0.0, min(x1, line_x1) - max(x0, line_x0))
                near_baseline = span_rect.y1 - 6.5 <= line_y <= span_rect.y1 + 3.5
                if near_baseline and overlap >= min(span_rect.width * 0.55, 4.0):
                    return True
            except Exception:
                continue
    return False


def collect_text_spans(page: fitz.Page) -> list[dict[str, Any]]:
    """Return selectable text spans in a stable reading-order index."""
    result: list[dict[str, Any]] = []
    page_dict = page.get_text("dict")
    for block_index, block in enumerate(page_dict.get("blocks", [])):
        block_bbox = tuple(float(v) for v in block.get("bbox", (0, 0, 0, 0)))
        for line_index, line in enumerate(block.get("lines", [])):
            for span in line.get("spans", []):
                text_value = str(span.get("text", ""))
                bbox = span.get("bbox")
                if not text_value.strip() or not bbox:
                    continue
                font_name = str(span.get("font", "Helvetica"))
                font_flags = int(span.get("flags", 0))
                bold, italic = detect_original_style(font_name, font_flags)
                span_rect = fitz.Rect(bbox)
                result.append({
                    "text": text_value,
                    "bbox": tuple(float(v) for v in bbox),
                    "origin": tuple(float(v) for v in span.get("origin", (bbox[0], bbox[3]))),
                    "font": font_name,
                    "size": float(span.get("size", 10)),
                    "color": int(span.get("color", 0)),
                    "alpha": int(span.get("alpha", 255)),
                    "flags": font_flags,
                    "bold": bold,
                    "italic": italic,
                    "underline": span_has_underline(page, span_rect),
                    "block_index": block_index,
                    "line_index": line_index,
                    "block_bbox": block_bbox,
                })
    return result


def normalize_font_name(name: str) -> str:
    value = re.sub(r"^[A-Z]{6}\+", "", str(name or ""))
    return re.sub(r"[^a-z0-9]", "", value.lower())


def fallback_pdf_font(name: str, flags: int) -> str:
    lowered = str(name or "").lower()
    bold, italic = detect_original_style(name, flags)
    if any(token in lowered for token in ("times", "serif", "cambria", "georgia")):
        family = "ti"
    elif any(token in lowered for token in ("courier", "mono", "consol")):
        family = "co"
    else:
        family = "he"
    if family == "ti":
        return "tibi" if bold and italic else "tibo" if bold else "tiit" if italic else "tiro"
    if family == "co":
        return "cobi" if bold and italic else "cobo" if bold else "coit" if italic else "cour"
    return "hebi" if bold and italic else "hebo" if bold else "heit" if italic else "helv"


def extract_matching_font(doc: fitz.Document, page: fitz.Page, span_font: str):
    """Return extracted font bytes when the PDF embeds a matching usable font."""
    wanted = normalize_font_name(span_font)
    for item in page.get_fonts(full=True):
        try:
            xref, ext, _kind, basefont = item[0], item[1], item[2], item[3]
            candidate = normalize_font_name(basefont)
            if not candidate or not wanted:
                continue
            if candidate != wanted:
                continue
            extracted_name, extracted_ext, _font_type, content = doc.extract_font(xref)
            if content and extracted_ext.lower() in {"ttf", "otf", "pfa", "pfb"}:
                return extracted_name, extracted_ext.lower(), content
        except Exception:
            continue
    return None


def detect_original_style(font_name: str, flags: int) -> tuple[bool, bool]:
    """Prefer the actual font face name over possibly misleading PDF flags."""
    name = normalize_font_name(font_name)
    bold_markers = ("bold", "black", "heavy", "demi", "semibold", "extrabold", "ultrabold")
    italic_markers = ("italic", "oblique", "slanted")
    regular_markers = ("regular", "normal", "roman", "book", "medium", "light")

    explicit_bold = any(marker in name for marker in bold_markers)
    explicit_italic = any(marker in name for marker in italic_markers)
    # PostScript faces such as ArialMT and TimesNewRomanPSMT are regular faces.
    regular_suffix = name.endswith(("mt", "psmt")) and not explicit_bold and not explicit_italic
    explicit_regular = regular_suffix or any(marker in name for marker in regular_markers)

    bold = explicit_bold if (explicit_bold or explicit_regular) else bool(flags & 16)
    italic = explicit_italic if (explicit_italic or explicit_regular) else bool(flags & 2)
    return bold, italic


def font_style_flags(style: str, original_flags: int, original_font: str = "") -> tuple[bool, bool]:
    style = (style or "original").lower()
    if style == "original":
        return detect_original_style(original_font, original_flags)
    return style in ("bold", "bold_italic"), style in ("italic", "bold_italic")


def builtin_font_name(family: str, bold: bool, italic: bool, original_name: str = "") -> str:
    family = (family or "original").lower()
    if family == "original":
        lowered = (original_name or "").lower()
        if any(token in lowered for token in ("times", "serif", "cambria", "georgia")):
            family = "times"
        elif any(token in lowered for token in ("courier", "mono", "consol")):
            family = "courier"
        else:
            family = "helvetica"

    suffix = ("bi" if bold and italic else "bo" if bold else "it" if italic else "")
    if family in ("times", "times new roman"):
        return {"": "tiro", "bo": "tibo", "it": "tiit", "bi": "tibi"}[suffix]
    if family in ("courier", "courier new"):
        return {"": "cour", "bo": "cobo", "it": "coit", "bi": "cobi"}[suffix]
    return {"": "helv", "bo": "hebo", "it": "heit", "bi": "hebi"}[suffix]


def find_system_font(family: str, bold: bool, italic: bool, original_name: str = "") -> str | None:
    """Find a common Windows font file; return None to use PDF base-14 fonts."""
    windows_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    family = (family or "").lower()
    if family == "original":
        original = (original_name or "").lower()
        if "calibri" in original:
            family = "calibri"
        elif "verdana" in original:
            family = "verdana"
        elif "times" in original or "serif" in original or "cambria" in original or "georgia" in original:
            family = "times"
        elif "courier" in original or "mono" in original:
            family = "courier"
        else:
            family = "arial"
    if family in ("helvetica", "arial"):
        stem = "arial"
    elif family in ("times", "times new roman"):
        stem = "times"
    elif family in ("courier", "courier new"):
        stem = "cour"
    elif family == "calibri":
        stem = "calibri"
    elif family == "verdana":
        stem = "verdana"
    else:
        return None

    suffix = ("z" if bold and italic else "bd" if bold else "i" if italic else "")
    candidates = []
    if stem == "times":
        candidates = [f"times{suffix}.ttf", "times.ttf"]
    elif stem == "cour":
        candidates = [f"cour{suffix}.ttf", "cour.ttf"]
    else:
        candidates = [f"{stem}{suffix}.ttf", f"{stem}.ttf"]
    for candidate in candidates:
        path = windows_fonts / candidate
        if path.exists():
            return str(path)
    return None


def parse_hex_color(value: str, original_color: int, is_ocr_layer: bool = False) -> tuple[float, float, float]:
    if not value or value.lower() == "original":
        if is_ocr_layer:
            return (0, 0, 0)
        color_int = original_color
        return (((color_int >> 16) & 255) / 255,
                ((color_int >> 8) & 255) / 255,
                (color_int & 255) / 255)
    value = value.strip().lstrip("#")
    if len(value) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", value):
        raise HTTPException(status_code=400, detail="Warna teks harus berupa kode HEX enam digit.")
    return tuple(int(value[i:i+2], 16) / 255 for i in (0, 2, 4))


def rect_from_ratios(page: fitz.Page, x: float, y: float, w: float, h: float) -> fitz.Rect:
    bounds = page.rect
    x0 = max(0.0, min(float(x), 1.0)) * bounds.width
    y0 = max(0.0, min(float(y), 1.0)) * bounds.height
    x1 = max(0.0, min(float(x + w), 1.0)) * bounds.width
    y1 = max(0.0, min(float(y + h), 1.0)) * bounds.height
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise HTTPException(status_code=400, detail="Area pilihan terlalu kecil.")
    return fitz.Rect(x0, y0, x1, y1)


def new_record(doc_bytes: bytes, filename: str) -> dict[str, Any]:
    file_id = uuid.uuid4().hex
    path = DATA_DIR / f"{file_id}.pdf"
    path.write_bytes(doc_bytes)
    try:
        doc = fitz.open(stream=doc_bytes, filetype="pdf")
        page_count = doc.page_count
        is_encrypted = doc.is_encrypted
        doc.close()
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"File bukan PDF yang valid: {exc}")
    if is_encrypted:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="PDF terenkripsi belum didukung.")
    write_meta(file_id, {"filename": filename or "document.pdf"})
    return {"file_id": file_id, "filename": filename or "document.pdf", "page_count": page_count}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon")


@app.get("/", response_class=HTMLResponse)
def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "NUSANTARA PDF PRO EDITOR", "version": "2.0.2"}


@app.get("/api/files/{file_id}/history")
def get_file_history(file_id: str):
    pdf_path(file_id)
    return history_state(file_id)


@app.post("/api/files/{file_id}/undo")
def undo_file_change(file_id: str):
    path = pdf_path(file_id)
    undo_dir, redo_dir = history_dirs(file_id)
    snapshots = sorted(undo_dir.glob("*.pdf"))
    if not snapshots:
        raise HTTPException(status_code=400, detail="Tidak ada perubahan yang bisa dibatalkan.")

    current_snapshot = redo_dir / f"{time.time_ns()}_{uuid.uuid4().hex}.pdf"
    shutil.copy2(path, current_snapshot)
    previous_snapshot = snapshots[-1]
    os.replace(previous_snapshot, path)
    trim_history(redo_dir)
    return {"success": True, "message": "Perubahan terakhir dibatalkan.", **history_state(file_id)}


@app.post("/api/files/{file_id}/redo")
def redo_file_change(file_id: str):
    path = pdf_path(file_id)
    undo_dir, redo_dir = history_dirs(file_id)
    snapshots = sorted(redo_dir.glob("*.pdf"))
    if not snapshots:
        raise HTTPException(status_code=400, detail="Tidak ada perubahan yang bisa diulangi.")

    current_snapshot = undo_dir / f"{time.time_ns()}_{uuid.uuid4().hex}.pdf"
    shutil.copy2(path, current_snapshot)
    next_snapshot = snapshots[-1]
    os.replace(next_snapshot, path)
    trim_history(undo_dir)
    return {"success": True, "message": "Perubahan dibuka kembali.", **history_state(file_id)}


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    filename = Path(file.filename or "document.pdf").name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Hanya file PDF yang dapat diunggah.")
    content = await file.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Ukuran file melebihi batas 100 MB.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="File tidak memiliki header PDF yang valid.")
    return new_record(content, filename)


@app.get("/api/files/{file_id}/info")
def file_info(file_id: str):
    doc = open_document(file_id)
    result = {
        "file_id": file_id,
        "filename": read_meta(file_id).get("filename", "document.pdf"),
        "page_count": doc.page_count,
        "pages": [
            {"page": i, "width": round(doc[i].rect.width, 2), "height": round(doc[i].rect.height, 2),
             "rotation": doc[i].rotation}
            for i in range(doc.page_count)
        ],
    }
    doc.close()
    return result


@app.get("/api/files/{file_id}/download")
def download_pdf(file_id: str):
    path = pdf_path(file_id)
    filename = read_meta(file_id).get("filename", "document.pdf")
    stem = Path(filename).stem or "document"
    return FileResponse(path, media_type="application/pdf", filename=f"{stem}_edited.pdf")


@app.get("/api/files/{file_id}/pages/{page_index}/render")
def render_page(file_id: str, page_index: int, scale: float = 1.35):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    scale = max(0.25, min(float(scale), 3.0))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=True)
    image_bytes = pix.tobytes("png")
    doc.close()
    return Response(content=image_bytes, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/files/{file_id}/pages/{page_index}/text")
def page_text(file_id: str, page_index: int):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    text = page.get_text("text")
    doc.close()
    return {"page": page_index, "text": text}


@app.get("/api/files/{file_id}/pages/{page_index}/text-layout")
def page_text_layout(file_id: str, page_index: int):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    page_width = page.rect.width or 1
    page_height = page.rect.height or 1
    spans = collect_text_spans(page)
    output = []
    for index, span in enumerate(spans):
        x0, y0, x1, y1 = span["bbox"]
        output.append({
            "index": index,
            "text": span["text"],
            "x": x0 / page_width,
            "y": y0 / page_height,
            "w": max(0.001, (x1 - x0) / page_width),
            "h": max(0.001, (y1 - y0) / page_height),
            "font": span["font"],
            "size": span["size"],
            "color": span["color"],
            "alpha": span["alpha"],
            "flags": span["flags"],
            "bold": span["bold"],
            "italic": span["italic"],
            "underline": span["underline"],
            "block_index": span["block_index"],
            "block_x": span["block_bbox"][0] / page_width,
            "block_y": span["block_bbox"][1] / page_height,
            "block_w": max(0.001, (span["block_bbox"][2] - span["block_bbox"][0]) / page_width),
            "block_h": max(0.001, (span["block_bbox"][3] - span["block_bbox"][1]) / page_height),
        })
    doc.close()
    return {"page": page_index, "spans": output}


@app.post("/api/files/{file_id}/pages/{page_index}/edit-span")
def edit_text_span(file_id: str, page_index: int, payload: dict[str, Any]):
    new_text = str(payload.get("new_text", ""))
    try:
        span_index = int(payload.get("span_index", -1))
    except Exception:
        raise HTTPException(status_code=400, detail="Pilihan teks tidak valid.")

    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    spans = collect_text_spans(page)
    if span_index < 0 or span_index >= len(spans):
        doc.close()
        raise HTTPException(status_code=404, detail="Teks yang dipilih tidak ditemukan. Muat ulang mode Edit langsung.")

    span = spans[span_index]
    x0, y0, x1, y1 = span["bbox"]
    bbox = fitz.Rect(x0, y0, x1, y1)
    if bbox.is_empty or bbox.is_infinite:
        doc.close()
        raise HTTPException(status_code=400, detail="Area teks tidak valid.")

    requested_family = str(payload.get("font_family") or "original").lower()
    requested_style = str(payload.get("font_style") or "original").lower()
    requested_size = payload.get("font_size")
    requested_color = str(payload.get("font_color") or "original")
    if requested_family not in {"original", "helvetica", "arial", "times", "courier", "calibri", "verdana"}:
        doc.close()
        raise HTTPException(status_code=400, detail="Jenis font belum didukung.")
    if requested_style not in {"original", "normal", "bold", "italic", "bold_italic"}:
        doc.close()
        raise HTTPException(status_code=400, detail="Gaya font tidak valid.")

    original_size = max(5.0, min(float(span["size"]), 100.0))
    if requested_size in (None, ""):
        applied_size = original_size
    else:
        try:
            applied_size = max(4.0, min(float(requested_size), 100.0))
        except Exception:
            doc.close()
            raise HTTPException(status_code=400, detail="Ukuran font harus berupa angka antara 4 dan 100 pt.")

    is_ocr_layer = span["alpha"] == 0
    try:
        color = parse_hex_color(requested_color, span["color"], is_ocr_layer)
    except HTTPException:
        doc.close()
        raise

    original_font = str(span["font"])
    original_bold, original_italic = detect_original_style(original_font, span["flags"])
    style_bold, style_italic = font_style_flags(requested_style, span["flags"], original_font)
    bold = bool(payload.get("font_bold")) if "font_bold" in payload else style_bold
    italic = bool(payload.get("font_italic")) if "font_italic" in payload else style_italic
    underline = bool(payload.get("font_underline")) if "font_underline" in payload else bool(span["underline"])
    origin_x, origin_y = span["origin"]

    # Reuse the embedded face only if the selected face style is unchanged.
    embedded = None
    keep_original_face = (
        requested_family == "original"
        and bold == original_bold
        and italic == original_italic
    )
    if keep_original_face:
        embedded = extract_matching_font(doc, page, original_font)

    font_file_path = None
    temp_dir = None
    insert_font_name = None
    font_obj = None
    font_matched = False
    try:
        if embedded:
            extracted_name, extracted_ext, font_bytes = embedded
            temp_dir = tempfile.TemporaryDirectory(prefix="pdfpro-font-")
            font_file_path = str(Path(temp_dir.name) / f"source_font.{extracted_ext}")
            Path(font_file_path).write_bytes(font_bytes)
            insert_font_name = "PDFProOriginal"
            font_obj = fitz.Font(fontfile=font_file_path)
            font_matched = True
        else:
            system_font_path = None
            if requested_family != "original" or requested_style != "original" or requested_family == "original":
                system_font_path = find_system_font(requested_family, bold, italic, original_font)

            if system_font_path:
                temp_dir = tempfile.TemporaryDirectory(prefix="pdfpro-font-")
                font_file_path = str(Path(temp_dir.name) / Path(system_font_path).name)
                shutil.copy2(system_font_path, font_file_path)
                insert_font_name = "PDFProCustom"
                font_obj = fitz.Font(fontfile=font_file_path)
                font_matched = True
            else:
                insert_font_name = builtin_font_name(requested_family, bold, italic, original_font)
                font_obj = fitz.Font(fontname=insert_font_name)
                font_matched = requested_family in {"helvetica", "arial", "times", "courier"} or (
                    requested_family == "original" and normalize_font_name(original_font).startswith(
                        ("helvetica", "arial", "timesroman", "courier")
                    )
                )

        # The browser's inline editor reports its current width and height as
        # proportions of the rendered PDF page. This lets Enter create real
        # multiline text boxes instead of squeezing everything onto one baseline.
        try:
            width_ratio = float(payload.get("edit_box_width_ratio") or 0)
            height_ratio = float(payload.get("edit_box_height_ratio") or 0)
        except (TypeError, ValueError):
            doc.close()
            raise HTTPException(status_code=400, detail="Ukuran kotak edit tidak valid.")

        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        if not 0.04 <= width_ratio <= 1.0:
            width_ratio = min(1.0, max(0.22, (bbox.width + 100.0) / page_width))
        if not 0.01 <= height_ratio <= 1.0:
            height_ratio = min(1.0, max(0.045, (bbox.height * 2.2) / page_height))

        box_width = min(page_width - bbox.x0, max(bbox.width, page_width * width_ratio))
        box_height = min(page_height - bbox.y0, max(bbox.height + applied_size * 0.7, page_height * height_ratio))
        text_rect = fitz.Rect(
            bbox.x0,
            max(0, bbox.y0 - 0.25),
            min(page_width, bbox.x0 + box_width),
            min(page_height, bbox.y0 + box_height),
        )

        # Remove the original text. For OCR text, clear the entire white editor
        # area from the scanned image so the replacement can grow down cleanly.
        redact_rect = (text_rect if is_ocr_layer else bbox + (-0.35, -0.25, 0.35, 0.25))
        page.add_redact_annot(redact_rect, fill=(1, 1, 1))
        page.apply_redactions(images=2 if is_ocr_layer else 0, graphics=0, text=0)

        if new_text:
            # Use insert_textbox so explicit Enter characters and automatic
            # wrapping are retained. If the browser's measured height is a little
            # short, grow the PDF box until the full text fits or the page ends.
            line_height = 1.25
            inserted = False
            last_error = None
            try:
                for _attempt in range(12):
                    spare = page.insert_textbox(
                        text_rect,
                        new_text,
                        fontsize=applied_size,
                        fontname=insert_font_name,
                        fontfile=font_file_path,
                        color=color,
                        lineheight=line_height,
                        overlay=True,
                    )
                    if spare >= 0:
                        inserted = True
                        break
                    growth = max(abs(float(spare)) + applied_size * 0.6, applied_size * 1.5)
                    new_bottom = min(page_height, text_rect.y1 + growth)
                    if new_bottom <= text_rect.y1 + 0.1:
                        break
                    text_rect.y1 = new_bottom

                if not inserted:
                    raise ValueError("Teks terlalu panjang untuk ruang yang tersedia pada halaman PDF.")
            except Exception as exc:
                last_error = exc
                # If an embedded subset font cannot render the new characters,
                # retry the same multiline layout with a standard matching face.
                fallback = builtin_font_name(requested_family, bold, italic, original_font)
                if fallback == insert_font_name:
                    raise
                insert_font_name = fallback
                font_obj = fitz.Font(fontname=fallback)
                font_file_path = None
                font_matched = False
                for _attempt in range(12):
                    spare = page.insert_textbox(
                        text_rect,
                        new_text,
                        fontsize=applied_size,
                        fontname=insert_font_name,
                        color=color,
                        lineheight=line_height,
                        overlay=True,
                    )
                    if spare >= 0:
                        inserted = True
                        break
                    growth = max(abs(float(spare)) + applied_size * 0.6, applied_size * 1.5)
                    new_bottom = min(page_height, text_rect.y1 + growth)
                    if new_bottom <= text_rect.y1 + 0.1:
                        break
                    text_rect.y1 = new_bottom
                if not inserted:
                    raise ValueError(f"Teks tidak muat di kotak edit: {last_error}")

            if underline:
                # Draw underline for each explicit line. Automatic word wrapping
                # remains supported; the underline follows each user-entered line.
                underline_width = max(0.45, applied_size * 0.045)
                baseline = text_rect.y0 + float(getattr(font_obj, "ascender", 1.0)) * applied_size
                for line in new_text.splitlines() or [new_text]:
                    if line:
                        try:
                            text_width = font_obj.text_length(line, fontsize=applied_size)
                        except Exception:
                            text_width = fitz.get_text_length(
                                line,
                                fontname=builtin_font_name(requested_family, bold, italic, original_font),
                                fontsize=applied_size,
                            )
                        underline_y = baseline + max(0.8, applied_size * 0.075)
                        page.draw_line(
                            fitz.Point(text_rect.x0, underline_y),
                            fitz.Point(min(page_width, text_rect.x0 + text_width), underline_y),
                            color=color,
                            width=underline_width,
                            overlay=True,
                        )
                    baseline += applied_size * line_height
    except Exception as exc:
        if temp_dir:
            temp_dir.cleanup()
        doc.close()
        raise HTTPException(status_code=400, detail=f"Teks tidak dapat diperbarui: {exc}")
    finally:
        if temp_dir:
            temp_dir.cleanup()

    save_document(doc, file_id)
    return {
        "success": True,
        "message": "Teks berhasil diperbarui dengan pengaturan format yang dipilih.",
        "original_font": original_font,
        "applied_font": insert_font_name,
        "original_size": round(original_size, 2),
        "applied_size": round(applied_size, 2),
        "font_matched": font_matched,
        "scan_image_redacted": is_ocr_layer,
    }


@app.get("/api/files/{file_id}/search")
def search_document(file_id: str, q: str):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Kata pencarian tidak boleh kosong.")
    doc = open_document(file_id)
    matches = []
    for page_index in range(doc.page_count):
        page = doc[page_index]
        for rect in page.search_for(q.strip())[:100]:
            matches.append({
                "page": page_index,
                "x": rect.x0 / page.rect.width,
                "y": rect.y0 / page.rect.height,
                "w": rect.width / page.rect.width,
                "h": rect.height / page.rect.height,
            })
            if len(matches) >= 300:
                break
        if len(matches) >= 300:
            break
    doc.close()
    return {"query": q, "matches": matches, "count": len(matches)}


@app.post("/api/files/{file_id}/replace-text")
def replace_text(file_id: str, payload: dict[str, Any]):
    old_text = str(payload.get("old_text", "")).strip()
    new_text = str(payload.get("new_text", ""))
    page_index = payload.get("page", "all")
    font_size = max(5.0, min(float(payload.get("font_size", 10)), 48.0))
    if not old_text:
        raise HTTPException(status_code=400, detail="Teks yang akan diganti wajib diisi.")

    doc = open_document(file_id)
    page_indices = range(doc.page_count) if page_index == "all" else [int(page_index)]
    replacements: dict[int, list[fitz.Rect]] = {}
    for idx in page_indices:
        page = page_or_404(doc, idx)
        found = page.search_for(old_text)
        if found:
            replacements[idx] = found

    total = sum(len(items) for items in replacements.values())
    if total == 0:
        doc.close()
        raise HTTPException(status_code=404, detail="Teks tidak ditemukan. Jika PDF berupa hasil scan, jalankan OCR terlebih dahulu.")

    for idx, rects in replacements.items():
        page = doc[idx]
        for rect in rects:
            page.add_redact_annot(rect + (-1, -1, 1, 1), fill=(1, 1, 1))
        page.apply_redactions(images=2, graphics=1, text=0)
        if new_text:
            for rect in rects:
                target = rect + (-1, -1, 1, 1)
                inserted = False
                for size in [font_size, max(6, font_size - 1.5), max(5, font_size - 3)]:
                    spare = page.insert_textbox(
                        target, new_text, fontsize=size, fontname="helv",
                        color=(0, 0, 0), align=0, overlay=True
                    )
                    if spare >= 0:
                        inserted = True
                        break
                if not inserted:
                    # Best-effort fallback; long replacement text may extend beyond the original area.
                    page.insert_text((target.x0, target.y1 - 2), new_text, fontsize=max(5, font_size - 3),
                                     fontname="helv", color=(0, 0, 0), overlay=True)

    save_document(doc, file_id)
    return {"success": True, "replacements": total, "pages": list(replacements.keys()),
            "message": f"{total} kemunculan teks diproses."}


@app.post("/api/files/{file_id}/pages/{page_index}/add-text")
def add_text(file_id: str, page_index: int, payload: dict[str, Any]):
    text = str(payload.get("text", "")).strip()
    if not text:
        raise HTTPException(status_code=400, detail="Teks tidak boleh kosong.")
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    x = max(0.0, min(float(payload.get("x", 0.1)), 1.0)) * page.rect.width
    y = max(0.0, min(float(payload.get("y", 0.1)), 1.0)) * page.rect.height
    size = max(5.0, min(float(payload.get("font_size", 12)), 48.0))
    rect = fitz.Rect(x, y, min(page.rect.width, x + 280), min(page.rect.height, y + 100))
    spare = page.insert_textbox(rect, text, fontsize=size, fontname="helv",
                                color=(0, 0, 0), overlay=True)
    if spare < 0:
        doc.close()
        raise HTTPException(status_code=400, detail="Teks terlalu panjang untuk area yang tersedia. Coba teks lebih pendek.")
    save_document(doc, file_id)
    return {"success": True, "message": "Teks berhasil ditambahkan."}


@app.post("/api/files/{file_id}/pages/{page_index}/add-text-inline")
def add_text_inline(file_id: str, page_index: int, payload: dict[str, Any]):
    """Insert new multiline text at a clicked point, inheriting nearby text style."""
    text_value = str(payload.get("text", ""))
    if not text_value.strip():
        raise HTTPException(status_code=400, detail="Tulisan baru belum diisi.")

    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    page_width = float(page.rect.width)
    page_height = float(page.rect.height)

    try:
        x_ratio = max(0.0, min(float(payload.get("x", 0.1)), 1.0))
        y_ratio = max(0.0, min(float(payload.get("y", 0.1)), 1.0))
        width_ratio = max(0.06, min(float(payload.get("width_ratio", 0.42)), 1.0))
        height_ratio = max(0.015, min(float(payload.get("height_ratio", 0.08)), 1.0))
        requested_size = float(payload.get("font_size") or 12)
    except (TypeError, ValueError):
        doc.close()
        raise HTTPException(status_code=400, detail="Posisi, ukuran kotak, atau ukuran font tidak valid.")

    x = min(x_ratio * page_width, page_width - 2)
    y = min(y_ratio * page_height, page_height - 2)
    requested_size = max(4.0, min(requested_size, 100.0))
    width = min(page_width - x, max(40.0, page_width * width_ratio))
    height = min(page_height - y, max(requested_size * 1.8, page_height * height_ratio))
    text_rect = fitz.Rect(x, y, x + width, min(page_height, y + height))
    if text_rect.width < 20 or text_rect.height < 5:
        doc.close()
        raise HTTPException(status_code=400, detail="Ruang kosong yang dipilih terlalu kecil.")

    requested_family = str(payload.get("font_family") or "original").lower()
    if requested_family not in {"original", "helvetica", "arial", "times", "courier", "calibri", "verdana"}:
        doc.close()
        raise HTTPException(status_code=400, detail="Jenis font belum didukung.")

    source_font = str(payload.get("source_font") or "Helvetica")
    try:
        source_flags = int(payload.get("source_flags") or 0)
        source_color = int(payload.get("source_color") or 0)
    except (TypeError, ValueError):
        source_flags, source_color = 0, 0

    original_bold, original_italic = detect_original_style(source_font, source_flags)
    bold = bool(payload.get("font_bold")) if "font_bold" in payload else original_bold
    italic = bool(payload.get("font_italic")) if "font_italic" in payload else original_italic
    underline = bool(payload.get("font_underline", False))

    try:
        color = parse_hex_color(str(payload.get("font_color") or "original"), source_color, False)
    except HTTPException:
        doc.close()
        raise

    # Prefer the exact embedded font face from the nearest text run. If it is a
    # subset font without the newly typed glyphs, retry with a matching system/base font.
    embedded = extract_matching_font(doc, page, source_font) if requested_family == "original" else None
    temp_dir = None
    font_file_path = None
    font_name = None
    font_obj = None
    font_matched = False

    try:
        if embedded:
            _extracted_name, extracted_ext, font_bytes = embedded
            temp_dir = tempfile.TemporaryDirectory(prefix="nusantara-add-font-")
            font_file_path = str(Path(temp_dir.name) / f"nearby_font.{extracted_ext}")
            Path(font_file_path).write_bytes(font_bytes)
            font_name = "NusantaraAddedText"
            font_obj = fitz.Font(fontfile=font_file_path)
            font_matched = True
        else:
            system_font_path = find_system_font(requested_family, bold, italic, source_font)
            if system_font_path:
                temp_dir = tempfile.TemporaryDirectory(prefix="nusantara-add-font-")
                font_file_path = str(Path(temp_dir.name) / Path(system_font_path).name)
                shutil.copy2(system_font_path, font_file_path)
                font_name = "NusantaraAddedText"
                font_obj = fitz.Font(fontfile=font_file_path)
                font_matched = True
            else:
                font_name = builtin_font_name(requested_family, bold, italic, source_font)
                font_obj = fitz.Font(fontname=font_name)
                font_matched = requested_family in {"helvetica", "arial", "times", "courier"} or (
                    requested_family == "original" and normalize_font_name(source_font).startswith(
                        ("helvetica", "arial", "timesroman", "courier")
                    )
                )

        inserted = False
        last_spare = None
        line_height = 1.25
        for _attempt in range(20):
            if text_rect.y1 > page_height:
                text_rect.y1 = page_height
            if text_rect.height <= 0:
                break
            try:
                spare = page.insert_textbox(
                    text_rect,
                    text_value,
                    fontsize=requested_size,
                    fontname=font_name,
                    fontfile=font_file_path,
                    color=color,
                    lineheight=line_height,
                    overlay=True,
                )
            except Exception:
                last_spare = -1
                break
            last_spare = spare
            if spare is not None and spare >= 0:
                inserted = True
                break
            growth = max(abs(float(spare or 0)) + requested_size * 0.8, requested_size * 1.6)
            new_bottom = min(page_height, text_rect.y1 + growth)
            if new_bottom <= text_rect.y1 + 0.1:
                break
            text_rect.y1 = new_bottom

        if not inserted and font_file_path:
            # Some embedded/subset fonts do not contain characters newly typed.
            fallback = builtin_font_name(requested_family, bold, italic, source_font)
            font_name = fallback
            font_file_path = None
            font_obj = fitz.Font(fontname=fallback)
            font_matched = False
            for _attempt in range(20):
                spare = page.insert_textbox(
                    text_rect,
                    text_value,
                    fontsize=requested_size,
                    fontname=font_name,
                    color=color,
                    lineheight=line_height,
                    overlay=True,
                )
                if spare >= 0:
                    inserted = True
                    break
                growth = max(abs(float(spare)) + requested_size * 0.8, requested_size * 1.6)
                new_bottom = min(page_height, text_rect.y1 + growth)
                if new_bottom <= text_rect.y1 + 0.1:
                    break
                text_rect.y1 = new_bottom

        if not inserted:
            doc.close()
            raise HTTPException(
                status_code=400,
                detail="Tulisan tidak muat pada ruang halaman yang tersedia. Klik area yang lebih luas atau kecilkan ukuran font.",
            )

        if underline:
            # Underline each explicit line. Word-wrapped lines remain legible; the
            # line segments follow user-entered newlines.
            underline_width = max(0.45, requested_size * 0.045)
            baseline = text_rect.y0 + float(getattr(font_obj, "ascender", 1.0)) * requested_size
            for line in text_value.splitlines() or [text_value]:
                if line:
                    try:
                        line_width = font_obj.text_length(line, fontsize=requested_size)
                    except Exception:
                        line_width = fitz.get_text_length(line, fontname=builtin_font_name(
                            requested_family, bold, italic, source_font
                        ), fontsize=requested_size)
                    underline_y = baseline + max(0.8, requested_size * 0.075)
                    page.draw_line(
                        fitz.Point(text_rect.x0, underline_y),
                        fitz.Point(min(page_width, text_rect.x0 + line_width), underline_y),
                        color=color,
                        width=underline_width,
                        overlay=True,
                    )
                baseline += requested_size * line_height

        save_document(doc, file_id)
        return {
            "success": True,
            "font_matched": font_matched,
            "message": "Tulisan baru berhasil ditambahkan pada posisi yang dipilih.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        try:
            doc.close()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Tulisan baru gagal ditambahkan: {exc}")
    finally:
        if temp_dir:
            temp_dir.cleanup()



@app.post("/api/files/{file_id}/pages/{page_index}/move-text-block")
def move_text_block(file_id: str, page_index: int, payload: dict[str, Any]):
    """Move a complete PDF text block while keeping its original text styling."""
    try:
        block_index = int(payload.get("block_index", -1))
        dx_ratio = float(payload.get("dx_ratio", 0))
        dy_ratio = float(payload.get("dy_ratio", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Pilihan objek atau jarak pemindahan tidak valid.")

    if block_index < 0 or not (-2 <= dx_ratio <= 2) or not (-2 <= dy_ratio <= 2):
        raise HTTPException(status_code=400, detail="Posisi pemindahan tidak valid.")

    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    page_width = float(page.rect.width)
    page_height = float(page.rect.height)
    page_dict = page.get_text("dict")
    blocks = page_dict.get("blocks", [])
    if block_index >= len(blocks):
        doc.close()
        raise HTTPException(status_code=404, detail="Objek teks tidak ditemukan. Muat ulang mode Pindahkan Teks.")

    block = blocks[block_index]
    block_spans = []
    for line in block.get("lines", []):
        for span in line.get("spans", []):
            text_value = str(span.get("text", ""))
            bbox = span.get("bbox")
            if text_value.strip() and bbox:
                block_spans.append({
                    "text": text_value,
                    "bbox": tuple(float(v) for v in bbox),
                    "origin": tuple(float(v) for v in span.get("origin", (bbox[0], bbox[3]))),
                    "font": str(span.get("font", "Helvetica")),
                    "size": float(span.get("size", 10)),
                    "color": int(span.get("color", 0)),
                    "alpha": int(span.get("alpha", 255)),
                    "flags": int(span.get("flags", 0)),
                })

    if not block_spans:
        doc.close()
        raise HTTPException(status_code=404, detail="Objek ini tidak berisi teks yang dapat dipindahkan.")

    bounds = fitz.Rect(block_spans[0]["bbox"])
    for item in block_spans[1:]:
        bounds |= fitz.Rect(item["bbox"])

    # Avoid erasing text from a neighbouring PDF block if the PDF's text
    # extraction has overlapping or unusually merged bounding boxes.
    for other_index, other_block in enumerate(blocks):
        if other_index == block_index:
            continue
        for other_line in other_block.get("lines", []):
            for other_span in other_line.get("spans", []):
                other_bbox = other_span.get("bbox")
                if not other_bbox or not str(other_span.get("text", "")).strip():
                    continue
                overlap = bounds & fitz.Rect(other_bbox)
                if overlap.width > 0.5 and overlap.height > 0.5:
                    doc.close()
                    raise HTTPException(
                        status_code=409,
                        detail="Objek teks bertumpuk dengan teks lain. Pilih bagian teks yang lebih terpisah agar tulisan lain tidak ikut berubah.",
                    )

    dx = dx_ratio * page_width
    dy = dy_ratio * page_height
    # Keep the complete object on the page, even when the pointer is dragged
    # beyond a page edge.
    dx = max(-bounds.x0, min(dx, page_width - bounds.x1))
    dy = max(-bounds.y0, min(dy, page_height - bounds.y1))
    if abs(dx) < 0.15 and abs(dy) < 0.15:
        doc.close()
        return {"success": True, "moved": False, "message": "Posisi tulisan tidak berubah."}

    # Detect only short underline strokes that closely match the text span width.
    # Long table borders and cell outlines are deliberately excluded.
    underline_segments = []
    page_drawings = page.get_drawings()
    for item in block_spans:
        span_rect = fitz.Rect(item["bbox"])
        if not span_has_underline(page, span_rect):
            continue
        for drawing in page_drawings:
            stroke = drawing.get("color")
            if not stroke:
                continue
            for primitive in drawing.get("items", []):
                if primitive[0] != "l":
                    continue
                p1, p2 = primitive[1], primitive[2]
                if abs(p1.y - p2.y) > 1.25:
                    continue
                line_x0, line_x1 = sorted((p1.x, p2.x))
                line_y = (p1.y + p2.y) / 2
                line_width = line_x1 - line_x0
                if not (span_rect.y1 - 6.5 <= line_y <= span_rect.y1 + 3.5):
                    continue
                if abs(line_x0 - span_rect.x0) > 2.5 or abs(line_x1 - span_rect.x1) > 3.0:
                    continue
                if not (span_rect.width * 0.72 <= line_width <= span_rect.width * 1.28):
                    continue
                signature = (round(line_x0, 2), round(line_y, 2), round(line_x1, 2))
                if not any(seg["signature"] == signature for seg in underline_segments):
                    underline_segments.append({
                        "signature": signature,
                        "x0": line_x0,
                        "x1": line_x1,
                        "y": line_y,
                        "width": float(drawing.get("width") or 0.6),
                        "color": tuple(stroke),
                        "opacity": float(drawing.get("stroke_opacity") or 1.0),
                    })

    # Capture the local page background before redaction so old underline strokes
    # can be covered without painting over a colored table cell.
    page_pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False) if underline_segments else None

    def sample_underline_background(segment):
        if page_pix is None:
            return (1.0, 1.0, 1.0)
        scale = 2.0
        stroke = segment["color"]
        candidates = []
        for offset in (-4.0, -3.0, 3.0, 4.0, 5.0):
            py = int(round((segment["y"] + offset) * scale))
            if py < 0 or py >= page_pix.height:
                continue
            samples = []
            for fraction in (0.22, 0.5, 0.78):
                px = int(round((segment["x0"] + (segment["x1"] - segment["x0"]) * fraction) * scale))
                if px < 0 or px >= page_pix.width:
                    continue
                offset_byte = (py * page_pix.width + px) * page_pix.n
                pixel = page_pix.samples[offset_byte:offset_byte + 3]
                if len(pixel) == 3:
                    samples.append(tuple(pixel))
            if len(samples) != 3:
                continue
            mean = tuple(sum(pixel[channel] for pixel in samples) / len(samples) for channel in range(3))
            variance = sum(
                (pixel[channel] - mean[channel]) ** 2
                for pixel in samples for channel in range(3)
            ) / 9
            distance = sum((mean[channel] - stroke[channel] * 255) ** 2 for channel in range(3))
            candidates.append((variance - distance * 0.02, mean))
        if not candidates:
            return (1.0, 1.0, 1.0)
        _score, best = min(candidates, key=lambda item: item[0])
        return tuple(max(0.0, min(value / 255.0, 1.0)) for value in best)

    for segment in underline_segments:
        segment["background"] = sample_underline_background(segment)

    # Capture font resources before applying redactions.
    temp_dir = tempfile.TemporaryDirectory(prefix="nusantara-move-text-")
    prepared_fonts = []
    font_matched = True
    try:
        for index, item in enumerate(block_spans):
            font_name = item["font"]
            bold, italic = detect_original_style(font_name, item["flags"])
            embedded = extract_matching_font(doc, page, font_name)
            font_file_path = None
            insert_font_name = None

            if embedded:
                _extracted_name, ext, content = embedded
                font_file_path = str(Path(temp_dir.name) / f"move_font_{index}.{ext}")
                Path(font_file_path).write_bytes(content)
                insert_font_name = f"NusantaraMoveFont{index}"
            else:
                system_font = find_system_font("original", bold, italic, font_name)
                if system_font:
                    font_file_path = str(Path(temp_dir.name) / f"move_font_{index}{Path(system_font).suffix}")
                    shutil.copy2(system_font, font_file_path)
                    insert_font_name = f"NusantaraMoveFont{index}"
                else:
                    insert_font_name = builtin_font_name("original", bold, italic, font_name)
                    standard_font = normalize_font_name(font_name).startswith(
                        ("helvetica", "arial", "timesroman", "courier")
                    )
                    if not standard_font:
                        font_matched = False

            prepared_fonts.append({
                "font_name": insert_font_name,
                "font_file": font_file_path,
            })

        is_ocr_block = all(item["alpha"] == 0 for item in block_spans)

        # Normal PDF text is removed transparently so table borders, fills,
        # images, and vector graphics remain intact. For an invisible OCR layer,
        # the visible letters belong to the scanned page image: clear their old
        # image area, then recreate the text visibly at the destination.
        redact_rect = fitz.Rect(bounds)
        padding = 0.8 if is_ocr_block else 0.35
        redact_rect.x0 = max(0, redact_rect.x0 - padding)
        redact_rect.y0 = max(0, redact_rect.y0 - padding)
        redact_rect.x1 = min(page_width, redact_rect.x1 + padding)
        redact_rect.y1 = min(page_height, redact_rect.y1 + padding)
        page.add_redact_annot(
            redact_rect,
            fill=(1, 1, 1) if is_ocr_block else None,
            cross_out=False,
        )
        page.apply_redactions(images=2 if is_ocr_block else 0, graphics=0, text=0)

        # Hide the old underline strokes with their sampled cell background,
        # then redraw them at the destination. Table borders are not matched by
        # the strict span-width test above and remain untouched.
        for segment in underline_segments:
            half_height = max(1.0, segment["width"] * 1.5)
            cover = fitz.Rect(
                segment["x0"] - 0.15,
                segment["y"] - half_height,
                segment["x1"] + 0.15,
                segment["y"] + half_height,
            )
            page.draw_rect(
                cover,
                color=segment["background"],
                fill=segment["background"],
                width=0.1,
                overlay=True,
            )
            page.draw_line(
                fitz.Point(segment["x0"] + dx, segment["y"] + dy),
                fitz.Point(segment["x1"] + dx, segment["y"] + dy),
                color=segment["color"],
                width=segment["width"],
                overlay=True,
                stroke_opacity=segment["opacity"],
            )

        # Reinsert each text run at the same relative offset. This preserves
        # separate font faces, sizes, colors, and invisible OCR text layers.
        for item, font_spec in zip(block_spans, prepared_fonts):
            origin_x, origin_y = item["origin"]
            color_int = item["color"]
            color = (
                ((color_int >> 16) & 255) / 255,
                ((color_int >> 8) & 255) / 255,
                (color_int & 255) / 255,
            )
            opacity = 1.0 if is_ocr_block else max(0.0, min(item["alpha"] / 255.0, 1.0))
            try:
                page.insert_text(
                    (origin_x + dx, origin_y + dy),
                    item["text"],
                    fontsize=item["size"],
                    fontname=font_spec["font_name"],
                    fontfile=font_spec["font_file"],
                    color=color,
                    fill_opacity=opacity,
                    overlay=True,
                )
            except Exception:
                fallback = builtin_font_name(
                    "original",
                    *detect_original_style(item["font"], item["flags"]),
                    item["font"],
                )
                page.insert_text(
                    (origin_x + dx, origin_y + dy),
                    item["text"],
                    fontsize=item["size"],
                    fontname=fallback,
                    color=color,
                    fill_opacity=opacity,
                    overlay=True,
                )
                font_matched = False

        save_document(doc, file_id)
        return {
            "success": True,
            "moved": True,
            "font_matched": font_matched,
            "ocr_rebuilt": is_ocr_block,
            "message": (
                "Tulisan OCR berhasil dipindahkan. Area teks pada scan yang lama dibersihkan dan teks ditulis ulang di posisi baru."
                if is_ocr_block else "Tulisan berhasil dipindahkan."
            ),
        }
    except HTTPException:
        try:
            doc.close()
        except Exception:
            pass
        raise
    except Exception as exc:
        try:
            doc.close()
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Tulisan gagal dipindahkan: {exc}")
    finally:
        temp_dir.cleanup()



@app.post("/api/files/{file_id}/pages/{page_index}/highlight")
def highlight_region(file_id: str, page_index: int, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    rect = rect_from_ratios(page, payload["x"], payload["y"], payload["w"], payload["h"])
    annot = page.add_highlight_annot(rect)
    annot.update()
    save_document(doc, file_id)
    return {"success": True, "message": "Highlight ditambahkan."}


@app.post("/api/files/{file_id}/pages/{page_index}/erase")
def erase_region(file_id: str, page_index: int, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    rect = rect_from_ratios(page, payload["x"], payload["y"], payload["w"], payload["h"])
    page.add_redact_annot(rect, fill=(1, 1, 1))
    page.apply_redactions(images=2, graphics=1, text=0)
    save_document(doc, file_id)
    return {"success": True, "message": "Area terpilih ditutup/dihapus."}


@app.post("/api/files/{file_id}/pages/{page_index}/rectangle")
def draw_rectangle(file_id: str, page_index: int, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    rect = rect_from_ratios(page, payload["x"], payload["y"], payload["w"], payload["h"])
    page.draw_rect(rect, color=(0.85, 0.12, 0.12), width=1.8, overlay=True)
    save_document(doc, file_id)
    return {"success": True, "message": "Kotak berhasil ditambahkan."}


@app.post("/api/files/{file_id}/pages/{page_index}/note")
def add_note(file_id: str, page_index: int, payload: dict[str, Any]):
    note = str(payload.get("note", "")).strip()
    if not note:
        raise HTTPException(status_code=400, detail="Catatan tidak boleh kosong.")
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    point = fitz.Point(float(payload.get("x", 0.1)) * page.rect.width,
                       float(payload.get("y", 0.1)) * page.rect.height)
    page.add_text_annot(point, note)
    save_document(doc, file_id)
    return {"success": True, "message": "Komentar berhasil ditambahkan."}


@app.post("/api/files/{file_id}/pages/{page_index}/image")
async def add_image(file_id: str, page_index: int, x: float = 0.1, y: float = 0.1,
                    file: UploadFile = File(...)):
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Ukuran gambar melebihi 20 MB.")
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    width = page.rect.width * 0.28
    height = page.rect.height * 0.20
    x = max(0.0, min(float(x), 0.72))
    y = max(0.0, min(float(y), 0.80))
    rect = fitz.Rect(x * page.rect.width, y * page.rect.height,
                     min(page.rect.width, x * page.rect.width + width),
                     min(page.rect.height, y * page.rect.height + height))
    try:
        page.insert_image(rect, stream=content, keep_proportion=True, overlay=True)
    except Exception as exc:
        doc.close()
        raise HTTPException(status_code=400, detail=f"Gambar tidak dapat dimasukkan: {exc}")
    save_document(doc, file_id)
    return {"success": True, "message": "Gambar berhasil ditambahkan."}


@app.post("/api/files/{file_id}/pages/{page_index}/signature")
def add_signature(file_id: str, page_index: int, payload: dict[str, Any]):
    data_url = str(payload.get("data_url", ""))
    if "," not in data_url:
        raise HTTPException(status_code=400, detail="Data tanda tangan tidak valid.")
    try:
        image_bytes = base64.b64decode(data_url.split(",", 1)[1])
    except Exception:
        raise HTTPException(status_code=400, detail="Data tanda tangan tidak dapat dibaca.")
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    x = max(0.0, min(float(payload.get("x", 0.55)), 0.68))
    y = max(0.0, min(float(payload.get("y", 0.8)), 0.82))
    rect = fitz.Rect(x * page.rect.width, y * page.rect.height,
                     min(page.rect.width, x * page.rect.width + page.rect.width * 0.30),
                     min(page.rect.height, y * page.rect.height + page.rect.height * 0.12))
    page.insert_image(rect, stream=image_bytes, keep_proportion=True, overlay=True)
    save_document(doc, file_id)
    return {"success": True, "message": "Tanda tangan berhasil ditambahkan."}


@app.post("/api/files/{file_id}/ocr")
def run_ocr(file_id: str, payload: dict[str, Any]):
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        raise HTTPException(status_code=500, detail="Paket OCR belum terpasang. Jalankan pip install pytesseract Pillow.")
    tesseract_cmd = os.environ.get("TESSERACT_CMD")
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    if not shutil.which(pytesseract.pytesseract.tesseract_cmd) and not Path(pytesseract.pytesseract.tesseract_cmd).exists():
        raise HTTPException(status_code=500, detail="Tesseract OCR belum terpasang. Lihat panduan instalasi di README.md.")

    lang = str(payload.get("lang", "eng"))
    page_choice = payload.get("page", "all")
    dpi_scale = max(1.5, min(float(payload.get("scale", 2.5)), 4.0))
    doc = open_document(file_id)
    indices = range(doc.page_count) if page_choice == "all" else [int(page_choice)]
    pages_processed = 0
    words_added = 0
    try:
        for idx in indices:
            page = page_or_404(doc, idx)
            pix = page.get_pixmap(matrix=fitz.Matrix(dpi_scale, dpi_scale), alpha=False)
            image = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            data = pytesseract.image_to_data(image, lang=lang, output_type=pytesseract.Output.DICT)
            lines: dict[tuple[int, int, int], list[int]] = {}
            for i, word in enumerate(data.get("text", [])):
                word = str(word).strip()
                try:
                    confidence = float(data["conf"][i])
                except Exception:
                    confidence = -1
                if not word or confidence < 20:
                    continue
                key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
                lines.setdefault(key, []).append(i)

            sx = page.rect.width / pix.width
            sy = page.rect.height / pix.height
            for indices_in_line in lines.values():
                line_text = " ".join(str(data["text"][i]).strip() for i in indices_in_line if str(data["text"][i]).strip())
                if not line_text:
                    continue
                x0 = min(int(data["left"][i]) for i in indices_in_line) * sx
                y0 = min(int(data["top"][i]) for i in indices_in_line) * sy
                x1 = max(int(data["left"][i]) + int(data["width"][i]) for i in indices_in_line) * sx
                y1 = max(int(data["top"][i]) + int(data["height"][i]) for i in indices_in_line) * sy
                fontsize = max(4.0, min(22.0, (y1 - y0) * 0.72))
                # Invisible OCR layer: the scanned page image remains visible.
                page.insert_text((x0, y1 - 1), line_text, fontsize=fontsize,
                                 fontname="helv", render_mode=3, overlay=True)
                words_added += len(indices_in_line)
            pages_processed += 1
    except Exception as exc:
        doc.close()
        raise HTTPException(status_code=500, detail=f"OCR gagal. Periksa bahasa Tesseract ({lang}) dan instalasi OCR: {exc}")
    save_document(doc, file_id)
    return {"success": True, "pages_processed": pages_processed, "words_indexed": words_added,
            "message": "OCR selesai. Lapisan teks tersembunyi ditambahkan agar isi scan dapat dicari."}


@app.post("/api/files/{file_id}/pages/{page_index}/rotate")
def rotate_page(file_id: str, page_index: int, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    angle = int(payload.get("angle", 90))
    if angle not in (90, 180, 270, -90, -180, -270):
        doc.close()
        raise HTTPException(status_code=400, detail="Rotasi harus 90, 180, atau 270 derajat.")
    page.set_rotation((page.rotation + angle) % 360)
    save_document(doc, file_id)
    return {"success": True, "message": "Halaman berhasil diputar."}


@app.post("/api/files/{file_id}/pages/{page_index}/delete")
def delete_page(file_id: str, page_index: int):
    doc = open_document(file_id)
    page_or_404(doc, page_index)
    if doc.page_count <= 1:
        doc.close()
        raise HTTPException(status_code=400, detail="Dokumen harus memiliki minimal satu halaman.")
    doc.delete_page(page_index)
    save_document(doc, file_id)
    return {"success": True, "message": "Halaman berhasil dihapus."}


@app.post("/api/files/{file_id}/reorder")
def reorder_pages(file_id: str, payload: dict[str, Any]):
    order = payload.get("order")
    doc = open_document(file_id)
    if not isinstance(order, list) or sorted(order) != list(range(doc.page_count)):
        doc.close()
        raise HTTPException(status_code=400, detail="Urutan halaman tidak valid.")
    doc.select([int(x) for x in order])
    save_document(doc, file_id)
    return {"success": True, "message": "Urutan halaman berhasil diperbarui."}


@app.post("/api/files/{file_id}/split")
def split_pdf(file_id: str, payload: dict[str, Any]):
    pages = payload.get("pages", [])
    source = open_document(file_id)
    if not pages:
        source.close()
        raise HTTPException(status_code=400, detail="Pilih minimal satu halaman.")
    if any(not isinstance(p, int) or p < 0 or p >= source.page_count for p in pages):
        source.close()
        raise HTTPException(status_code=400, detail="Daftar halaman tidak valid.")
    result = fitz.open()
    for p in pages:
        result.insert_pdf(source, from_page=p, to_page=p)
    source.close()
    output = result.tobytes(garbage=4, deflate=True)
    result.close()
    return new_record(output, "PDF_split.pdf")


@app.post("/api/merge")
def merge_pdfs(payload: dict[str, Any]):
    file_ids = payload.get("file_ids", [])
    if not isinstance(file_ids, list) or len(file_ids) < 2:
        raise HTTPException(status_code=400, detail="Pilih minimal dua dokumen untuk digabung.")
    merged = fitz.open()
    try:
        for file_id in file_ids:
            source = open_document(str(file_id))
            merged.insert_pdf(source)
            source.close()
        output = merged.tobytes(garbage=4, deflate=True)
    except Exception:
        merged.close()
        raise
    merged.close()
    return new_record(output, "PDF_merged.pdf")


# ---------------------------------------------------------------------------
# NUSANTARA PDF PRO EDITOR v2.0 — document tools and local productivity APIs
# ---------------------------------------------------------------------------

MAX_IMPORT_BYTES = 100 * 1024 * 1024


def _safe_filename(name: str) -> str:
    base = Path(name or "document").name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    return base[:120] or "document"


def _libreoffice_binary() -> str | None:
    configured = os.environ.get("LIBREOFFICE_PATH")
    if configured and Path(configured).exists():
        return configured
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice/program/soffice.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "LibreOffice/program/soffice.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
    return None


def _text_to_pdf_bytes(text_value: str, title: str = "Document") -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    margin = 42
    rect = fitz.Rect(margin, margin, page.rect.width - margin, page.rect.height - margin)
    remaining = text_value or " "
    while remaining:
        spare = page.insert_textbox(rect, remaining, fontsize=10, fontname="helv",
                                    lineheight=1.35, align=0)
        if spare >= 0:
            break
        # Split by lines into pages when the text does not fit.
        lines = remaining.splitlines()
        if len(lines) <= 1:
            cut = max(1, int(len(remaining) * 0.72))
            chunk, remaining = remaining[:cut], remaining[cut:]
        else:
            cut = max(1, int(len(lines) * 0.72))
            chunk, remaining = "\n".join(lines[:cut]), "\n".join(lines[cut:])
        page.insert_textbox(rect, chunk, fontsize=10, fontname="helv", lineheight=1.35)
        if remaining:
            page = doc.new_page(width=595, height=842)
    output = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return output


def _convert_file_to_pdf(content: bytes, filename: str) -> bytes:
    """Convert supported input files to PDF. Office/HTML needs LibreOffice."""
    name = _safe_filename(filename)
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        test = fitz.open(stream=content, filetype="pdf")
        if test.is_encrypted:
            test.close()
            raise HTTPException(status_code=400, detail=f"{name}: PDF masih dilindungi kata sandi.")
        test.close()
        return content

    if ext in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}:
        try:
            from PIL import Image, ImageOps
            image = Image.open(io.BytesIO(content))
            frames = []
            try:
                for frame_index in range(getattr(image, "n_frames", 1)):
                    image.seek(frame_index)
                    frame = ImageOps.exif_transpose(image.copy()).convert("RGB")
                    frames.append(frame)
                if not frames:
                    raise ValueError("Gambar kosong.")
                output = io.BytesIO()
                frames[0].save(output, format="PDF", save_all=True,
                               append_images=frames[1:], resolution=150.0)
                return output.getvalue()
            finally:
                for frame in frames:
                    frame.close()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Gambar {name} tidak dapat dikonversi: {exc}")

    if ext in {".txt", ".md", ".csv"}:
        try:
            text_value = content.decode("utf-8-sig", errors="replace")
            return _text_to_pdf_bytes(text_value, name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Teks {name} tidak dapat dikonversi: {exc}")

    if ext in {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".html", ".htm", ".rtf"}:
        binary = _libreoffice_binary()
        if not binary:
            raise HTTPException(
                status_code=501,
                detail=f"Konversi {ext} membutuhkan LibreOffice. Pasang LibreOffice, lalu buka ulang aplikasi."
            )
        with tempfile.TemporaryDirectory(prefix="nusantara-convert-") as temp:
            input_path = Path(temp) / name
            input_path.write_bytes(content)
            result = subprocess.run(
                [binary, "--headless", "--convert-to", "pdf", "--outdir", temp, str(input_path)],
                capture_output=True, text=True, timeout=120
            )
            output_path = Path(temp) / f"{input_path.stem}.pdf"
            if result.returncode != 0 or not output_path.exists():
                detail = (result.stderr or result.stdout or "LibreOffice gagal mengonversi dokumen.")[-1200:]
                raise HTTPException(status_code=422, detail=f"Konversi {name} gagal: {detail}")
            return output_path.read_bytes()

    raise HTTPException(
        status_code=415,
        detail=f"Format {ext or '(tanpa ekstensi)'} belum didukung. Gunakan PDF, DOCX, XLSX, PPTX, JPG, PNG, TIFF, HTML, RTF, TXT, atau CSV."
    )


def _pdf_text_pages(doc: fitz.Document) -> list[str]:
    return [doc[i].get_text("text") for i in range(doc.page_count)]


def _download_response(data: bytes, filename: str, media_type: str) -> Response:
    safe = _safe_filename(filename)
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"'}
    )


@app.post("/api/import-convert")
async def import_and_convert(files: list[UploadFile] = File(...)):
    """Convert multiple supported formats and combine them in their upload order."""
    if not files:
        raise HTTPException(status_code=400, detail="Pilih minimal satu file.")
    merged = fitz.open()
    names = []
    try:
        for upload in files:
            filename = _safe_filename(upload.filename or "document")
            content = await upload.read()
            if len(content) > MAX_IMPORT_BYTES:
                raise HTTPException(status_code=413, detail=f"{filename} melebihi batas 100 MB.")
            pdf_bytes = _convert_file_to_pdf(content, filename)
            source = fitz.open(stream=pdf_bytes, filetype="pdf")
            merged.insert_pdf(source)
            source.close()
            names.append(filename)
        output = merged.tobytes(garbage=4, deflate=True)
    finally:
        merged.close()
    result = new_record(output, "Nusantara_Combined_Converted.pdf")
    result["source_files"] = names
    return result


@app.get("/api/files/{file_id}/export/{format_name}")
def export_document(file_id: str, format_name: str):
    """Export readable text/layout content to common office formats."""
    fmt = format_name.lower()
    allowed = {"docx", "xlsx", "pptx", "rtf", "html", "txt", "images"}
    if fmt not in allowed:
        raise HTTPException(status_code=400, detail="Format ekspor belum didukung.")
    doc = open_document(file_id)
    pages = _pdf_text_pages(doc)
    filename = Path(read_meta(file_id).get("filename", "document.pdf")).stem or "document"
    try:
        if fmt == "txt":
            data = "\n\n".join(f"--- HALAMAN {i+1} ---\n{text}" for i, text in enumerate(pages)).encode("utf-8")
            return _download_response(data, f"{filename}.txt", "text/plain; charset=utf-8")
        if fmt == "rtf":
            def rtf_escape(value: str) -> str:
                value = value.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
                return value.replace("\n", r"\par " )
            body = r"{\rtf1\ansi\deff0 " + r"\par ".join(rtf_escape(p) for p in pages) + "}"
            return _download_response(body.encode("utf-8"), f"{filename}.rtf", "application/rtf")
        if fmt == "html":
            chunks = ['<!doctype html><html lang="id"><meta charset="utf-8"><title>PDF Export</title><style>body{font:14px Arial;max-width:900px;margin:32px auto}section{white-space:pre-wrap;border-bottom:1px solid #ddd;padding:24px 0;min-height:800px}</style><body>']
            chunks += [f"<section><h3>Halaman {i+1}</h3>{html.escape(text)}</section>" for i, text in enumerate(pages)]
            chunks.append("</body></html>")
            return _download_response("".join(chunks).encode("utf-8"), f"{filename}.html", "text/html; charset=utf-8")
        if fmt == "images":
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for i in range(doc.page_count):
                    pix = doc[i].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    archive.writestr(f"page-{i+1:04d}.png", pix.tobytes("png"))
            return _download_response(buffer.getvalue(), f"{filename}_pages.zip", "application/zip")
        if fmt == "docx":
            try:
                from docx import Document
            except ImportError:
                raise HTTPException(status_code=501, detail="Ekspor DOCX membutuhkan python-docx. Jalankan pip install python-docx.")
            output_doc = Document()
            output_doc.add_heading(filename, 0)
            for i, text in enumerate(pages):
                if i:
                    output_doc.add_page_break()
                output_doc.add_heading(f"Halaman {i+1}", level=2)
                for line in text.splitlines():
                    output_doc.add_paragraph(line)
            buffer = io.BytesIO()
            output_doc.save(buffer)
            return _download_response(buffer.getvalue(), f"{filename}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        if fmt == "xlsx":
            try:
                from openpyxl import Workbook
            except ImportError:
                raise HTTPException(status_code=501, detail="Ekspor XLSX membutuhkan openpyxl. Jalankan pip install openpyxl.")
            workbook = Workbook()
            workbook.remove(workbook.active)
            for i, text in enumerate(pages):
                sheet = workbook.create_sheet(f"Halaman {i+1}"[:31])
                for row_index, line in enumerate(text.splitlines(), 1):
                    sheet.cell(row=row_index, column=1, value=line)
            buffer = io.BytesIO()
            workbook.save(buffer)
            return _download_response(buffer.getvalue(), f"{filename}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if fmt == "pptx":
            try:
                from pptx import Presentation
                from pptx.util import Inches, Pt
            except ImportError:
                raise HTTPException(status_code=501, detail="Ekspor PPTX membutuhkan python-pptx. Jalankan pip install python-pptx.")
            presentation = Presentation()
            for i, text in enumerate(pages):
                slide = presentation.slides.add_slide(presentation.slide_layouts[6])
                box = slide.shapes.add_textbox(Inches(.6), Inches(.5), Inches(12), Inches(6.2))
                frame = box.text_frame
                frame.word_wrap = True
                frame.text = f"Halaman {i+1}\n{text[:8000]}"
                for paragraph in frame.paragraphs:
                    for run in paragraph.runs:
                        run.font.size = Pt(12)
            buffer = io.BytesIO()
            presentation.save(buffer)
            return _download_response(buffer.getvalue(), f"{filename}.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation")
    finally:
        doc.close()


@app.post("/api/files/{file_id}/header-footer")
def add_header_footer(file_id: str, payload: dict[str, Any]):
    header = str(payload.get("header", ""))[:250]
    footer = str(payload.get("footer", ""))[:250]
    page_numbers = bool(payload.get("page_numbers", False))
    watermark = str(payload.get("watermark", ""))[:100]
    doc = open_document(file_id)
    total = doc.page_count
    date_label = dt.date.today().strftime("%d-%m-%Y")
    for i in range(total):
        page = doc[i]
        rect = page.rect
        page_header = header.replace("{date}", date_label).replace("{page}", str(i+1)).replace("{pages}", str(total))
        if page_header:
            page.insert_text((36, 24), page_header, fontsize=8, fontname="helv", color=(.25,.25,.25), overlay=True)
        footer_text = footer.replace("{date}", date_label).replace("{page}", str(i+1)).replace("{pages}", str(total))
        if page_numbers:
            footer_text = (footer_text + "   " if footer_text else "") + f"{i+1} / {total}"
        if footer_text:
            page.insert_text((36, rect.height - 18), footer_text, fontsize=8, fontname="helv", color=(.25,.25,.25), overlay=True)
        if watermark:
            page.insert_textbox(
                fitz.Rect(40, rect.height * .42, rect.width - 40, rect.height * .58),
                watermark, fontsize=min(42, rect.width / max(1, len(watermark)) * 2.2),
                fontname="hebo", color=(.78,.78,.78), align=1, rotate=0, overlay=True
            )
    save_document(doc, file_id)
    return {"success": True, "message": "Header/footer, nomor halaman, atau watermark berhasil diterapkan."}


@app.post("/api/files/{file_id}/bates")
def add_bates_numbering(file_id: str, payload: dict[str, Any]):
    prefix = re.sub(r"[^A-Za-z0-9._-]", "", str(payload.get("prefix", "NPE"))[:24])
    start = max(1, min(int(payload.get("start", 1)), 999999999))
    digits = max(3, min(int(payload.get("digits", 6)), 12))
    doc = open_document(file_id)
    for i in range(doc.page_count):
        label = f"{prefix}-{start+i:0{digits}d}"
        page = doc[i]
        page.insert_text((page.rect.width - 130, page.rect.height - 18), label,
                         fontsize=8, fontname="helv", color=(.15,.15,.15), overlay=True)
    save_document(doc, file_id)
    return {"success": True, "message": "Bates numbering berhasil diterapkan."}


@app.post("/api/files/{file_id}/compress")
def compress_pdf(file_id: str):
    doc = open_document(file_id)
    data = doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    doc.close()
    return _download_response(data, "Nusantara_Compressed.pdf", "application/pdf")


@app.post("/api/files/{file_id}/protect")
def protect_pdf(file_id: str, payload: dict[str, Any]):
    user_pw = str(payload.get("user_password", ""))
    owner_pw = str(payload.get("owner_password", "")) or user_pw
    if len(user_pw) < 6:
        raise HTTPException(status_code=400, detail="Kata sandi minimal 6 karakter.")
    doc = open_document(file_id)
    try:
        data = doc.tobytes(
            garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_pw, owner_pw=owner_pw,
            permissions=fitz.PDF_PERM_PRINT | fitz.PDF_PERM_ACCESSIBILITY
        )
    finally:
        doc.close()
    return _download_response(data, "Nusantara_Protected.pdf", "application/pdf")


@app.post("/api/files/{file_id}/sanitize")
def sanitize_pdf(file_id: str):
    doc = open_document(file_id)
    try:
        doc.scrub(
            attached_files=True, clean_pages=True, embedded_files=True,
            hidden_text=True, javascript=True, metadata=True, redactions=True,
            remove_links=True, reset_fields=False, reset_responses=True,
            thumbnails=True, xml_metadata=True
        )
        doc.set_metadata({})
        save_document(doc, file_id)
    except Exception:
        try:
            doc.close()
        except Exception:
            pass
        raise
    return {"success": True, "message": "Sanitasi selesai: metadata, JavaScript, lampiran tertanam, tautan, thumbnail, dan data tersembunyi yang didukung telah dibersihkan."}


def _find_pii_matches(doc: fitz.Document) -> list[dict[str, Any]]:
    patterns = [
        ("Email", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)),
        ("NIK", re.compile(r"\b\d{16}\b")),
        ("Nomor telepon", re.compile(r"(?<!\d)(?:\+?62|0)8\d{7,12}(?!\d)")),
        ("Nomor rekening/angka panjang", re.compile(r"(?<!\d)\d{10,16}(?!\d)")),
    ]
    results = []
    for page_index in range(doc.page_count):
        page = doc[page_index]
        for span in collect_text_spans(page):
            value = span["text"]
            for label, pattern in patterns:
                for match in pattern.finditer(value):
                    masked = match.group(0)
                    masked = masked[:2] + "••••" + masked[-2:] if len(masked) > 6 else "••••"
                    results.append({
                        "page": page_index, "type": label, "masked": masked,
                        "rect": list(span["bbox"])
                    })
                    break
    deduplicated = []
    seen = set()
    priority = {"NIK": 0, "Email": 1, "Nomor telepon": 2, "Nomor rekening/angka panjang": 3}
    for item in sorted(results, key=lambda x: priority.get(x["type"], 9)):
        key = (item["page"], tuple(round(v, 1) for v in item["rect"]))
        if key not in seen:
            seen.add(key)
            deduplicated.append(item)
    return deduplicated


@app.post("/api/files/{file_id}/pii-scan")
def scan_sensitive_data(file_id: str):
    doc = open_document(file_id)
    matches = _find_pii_matches(doc)
    doc.close()
    for index, item in enumerate(matches, 1):
        item["candidate"] = index
    return {"count": len(matches), "matches": matches,
            "message": "Hasil pemindaian adalah kandidat. Periksa satu per satu sebelum redaksi permanen."}


@app.post("/api/files/{file_id}/pii-redact")
def redact_sensitive_data(file_id: str, payload: dict[str, Any]):
    doc = open_document(file_id)
    matches = _find_pii_matches(doc)
    selected = payload.get("indices")
    if isinstance(selected, list):
        selected_set = {int(x) for x in selected if str(x).isdigit()}
        matches = [item for index, item in enumerate(matches, 1) if index in selected_set]
    if not matches:
        doc.close()
        raise HTTPException(status_code=400, detail="Tidak ada kandidat yang dipilih untuk diredaksi.")
    per_page: dict[int, list[fitz.Rect]] = {}
    for item in matches:
        per_page.setdefault(item["page"], []).append(fitz.Rect(item["rect"]))
    for page_index, rects in per_page.items():
        page = doc[page_index]
        for rect in rects:
            page.add_redact_annot(rect, fill=(0, 0, 0))
        page.apply_redactions(images=2, graphics=0, text=0)
    save_document(doc, file_id)
    return {"success": True, "redacted": len(matches),
            "message": f"{len(matches)} kandidat data sensitif telah diredaksi permanen. Periksa hasilnya."}


@app.post("/api/files/{file_id}/compare")
async def compare_pdf(file_id: str, file: UploadFile = File(...)):
    source_doc = open_document(file_id)
    filename = _safe_filename(file.filename or "compare.pdf")
    content = await file.read()
    if len(content) > MAX_IMPORT_BYTES:
        source_doc.close()
        raise HTTPException(status_code=413, detail="File pembanding melebihi batas 100 MB.")
    other_bytes = _convert_file_to_pdf(content, filename)
    other_doc = fitz.open(stream=other_bytes, filetype="pdf")
    left_pages = _pdf_text_pages(source_doc)
    right_pages = _pdf_text_pages(other_doc)
    left_text = "\n".join(left_pages)
    right_text = "\n".join(right_pages)
    if not left_text.strip() and not right_text.strip():
        source_doc.close()
        other_doc.close()
        return {
            "before_pages": len(left_pages), "after_pages": len(right_pages),
            "similarity_percent": None, "change_count": None, "changes": [],
            "warning": "Kedua dokumen tidak memiliki lapisan teks. Jalankan OCR terlebih dahulu; perbandingan visual belum tersedia."
        }
    matcher = difflib.SequenceMatcher(a=left_text.split(), b=right_text.split())
    changes = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            changes.append({
                "type": tag,
                "before": " ".join(left_text.split()[i1:i2])[:240],
                "after": " ".join(right_text.split()[j1:j2])[:240]
            })
    summary = {
        "before_pages": source_doc.page_count, "after_pages": other_doc.page_count,
        "similarity_percent": round(matcher.ratio() * 100, 2),
        "change_count": len(changes), "changes": changes[:250]
    }
    source_doc.close()
    other_doc.close()
    return summary


@app.post("/api/files/{file_id}/extract-data")
def extract_document_data(file_id: str, payload: dict[str, Any]):
    fmt = str(payload.get("format", "json")).lower()
    doc = open_document(file_id)
    text_value = "\n".join(_pdf_text_pages(doc))
    doc.close()
    patterns = {
        "emails": re.findall(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text_value, re.I),
        "dates": re.findall(r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]+\s+\d{4})\b", text_value),
        "amounts": re.findall(r"(?:Rp\.?\s*)?[\d.]+(?:,\d{2})?", text_value),
        "phones": re.findall(r"(?<!\d)(?:\+?62|0)8\d{7,12}(?!\d)", text_value),
        "nik_candidates": re.findall(r"\b\d{16}\b", text_value),
        "invoice_numbers": re.findall(r"(?im)(?:invoice|faktur|no\.?\s*invoice)\s*[:#-]?\s*([A-Z0-9./-]{4,})", text_value),
    }
    rows = [{"field": key, "value": value} for key, values in patterns.items() for value in values]
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=["field", "value"])
        writer.writeheader()
        writer.writerows(rows)
        return _download_response(buffer.getvalue().encode("utf-8-sig"), "Nusantara_Extracted_Data.csv", "text/csv")
    if fmt == "xlsx":
        try:
            from openpyxl import Workbook
        except ImportError:
            raise HTTPException(status_code=501, detail="Ekspor XLSX membutuhkan openpyxl.")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Data Ekstraksi"
        sheet.append(["Field", "Value"])
        for row in rows:
            sheet.append([row["field"], row["value"]])
        buffer = io.BytesIO()
        workbook.save(buffer)
        return _download_response(buffer.getvalue(), "Nusantara_Extracted_Data.xlsx",
                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return {"data": patterns, "warning": "Hasil ekstraksi berbasis pola teks; wajib diverifikasi sebelum digunakan sebagai data bisnis."}


@app.post("/api/files/{file_id}/assistant")
def local_document_assistant(file_id: str, payload: dict[str, Any]):
    question = str(payload.get("question", "")).strip()
    doc = open_document(file_id)
    pages = _pdf_text_pages(doc)
    doc.close()
    full_text = "\n".join(pages)

    # Optional Local LLM integration through Ollama on the same machine.
    # Disabled by default; no document is sent to a hosted API.
    if os.environ.get("NPE_OLLAMA_ENABLED", "0") == "1":
        import urllib.request
        base_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
        model_name = os.environ.get("OLLAMA_MODEL", "llama3.2")
        prompt = (
            "Anda adalah asisten dokumen lokal. Jawab hanya berdasarkan isi PDF berikut. "
            "Jika informasi tidak ditemukan, katakan tidak ditemukan. Gunakan bahasa Indonesia.\n\n"
            f"Pertanyaan/tugas: {question or 'Buat ringkasan terstruktur dokumen ini.'}\n\n"
            f"Isi dokumen (potongan maksimum 18000 karakter):\n{full_text[:18000]}"
        )
        request_data = json.dumps({"model": model_name, "prompt": prompt, "stream": False}).encode("utf-8")
        request = urllib.request.Request(
            f"{base_url}/api/generate", data=request_data,
            headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode("utf-8"))
            return {"answer": result.get("response", "").strip(),
                    "mode": "ollama-local", "model": model_name,
                    "warning": "Diproses oleh model Ollama lokal. Hasil tetap perlu diverifikasi."}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Ollama lokal tidak dapat diakses: {exc}")

    words = re.findall(r"\w+", full_text.lower())
    if not question:
        sentences = re.split(r"(?<=[.!?])\s+", full_text)
        summary = " ".join([s.strip() for s in sentences if len(s.strip()) > 35][:8])
        return {"answer": summary[:5000] or "Dokumen belum memiliki teks yang dapat diringkas. Jalankan OCR jika berupa scan.",
                "mode": "offline-extractive", "warning": "Ringkasan ekstraktif lokal; bukan LLM generatif."}
    terms = [t for t in re.findall(r"\w+", question.lower()) if len(t) > 2]
    sentences = re.split(r"(?<=[.!?])\s+", full_text)
    scored = []
    for sentence in sentences:
        lower = sentence.lower()
        score = sum(lower.count(term) for term in terms)
        if score:
            scored.append((score, sentence.strip()))
    scored.sort(key=lambda item: item[0], reverse=True)
    answer = "\n".join(f"• {sentence}" for _, sentence in scored[:8])
    return {"answer": answer or "Saya tidak menemukan bagian yang cocok. Coba gunakan kata kunci lain atau pastikan dokumen sudah di-OCR.",
            "mode": "offline-keyword-retrieval", "warning": "Pencarian jawaban lokal berbasis kata kunci, bukan LLM generatif."}


@app.get("/api/library-search")
def search_pdf_library(q: str):
    query = q.strip().lower()
    if len(query) < 2:
        raise HTTPException(status_code=400, detail="Masukkan minimal dua karakter.")
    results = []
    for path in DATA_DIR.glob("*.pdf"):
        file_id = path.stem
        try:
            doc = fitz.open(str(path))
            if doc.is_encrypted:
                doc.close()
                continue
            matches = []
            for page_index in range(doc.page_count):
                text_value = doc[page_index].get_text("text")
                if query in text_value.lower():
                    snippet_index = text_value.lower().find(query)
                    matches.append({"page": page_index + 1,
                                    "snippet": text_value[max(0, snippet_index-80):snippet_index+180].replace("\n", " ")})
            doc.close()
            if matches:
                results.append({"file_id": file_id, "filename": read_meta(file_id).get("filename", path.name),
                                "matches": matches[:20]})
        except Exception:
            continue
    return {"query": q, "results": results[:100]}


@app.post("/api/files/{file_id}/preflight")
def preflight_pdf(file_id: str):
    doc = open_document(file_id)
    pages = []
    for i in range(doc.page_count):
        page = doc[i]
        images = page.get_images(full=True)
        text_chars = len(page.get_text("text").strip())
        pages.append({
            "page": i + 1, "width_pt": round(page.rect.width, 1),
            "height_pt": round(page.rect.height, 1),
            "rotation": page.rotation, "text_characters": text_chars,
            "images": len(images), "annotations": len(list(page.annots() or [])),
            "widgets": len(list(page.widgets() or []))
        })
    fonts = sorted({str(item[3]) for i in range(doc.page_count) for item in doc[i].get_fonts(full=True)})
    metadata = doc.metadata or {}
    result = {
        "page_count": doc.page_count, "pages": pages, "fonts": fonts,
        "metadata_present": bool(metadata.get("title") or metadata.get("author") or metadata.get("subject")),
        "tag_structure_status": "not_verified",
        "warnings": []
    }
    if any(p["text_characters"] == 0 and p["images"] for p in pages):
        result["warnings"].append("Ada halaman berbasis gambar tanpa teks OCR.")
    if not fonts:
        result["warnings"].append("Tidak ditemukan font teks tertanam/terpakai.")
    if any(p["width_pt"] > 2000 or p["height_pt"] > 2000 for p in pages):
        result["warnings"].append("Ada ukuran halaman sangat besar; periksa kesiapan cetak.")
    doc.close()
    result["note"] = "Pemeriksaan teknis dasar. Ini bukan sertifikasi PDF/UA, WCAG, atau preflight percetakan tersertifikasi."
    return result


@app.post("/api/files/{file_id}/form-field")
def add_fillable_form_field(file_id: str, payload: dict[str, Any]):
    doc = open_document(file_id)
    page_index = int(payload.get("page", 0))
    page = page_or_404(doc, page_index)
    rect = rect_from_ratios(page, float(payload.get("x", .1)), float(payload.get("y", .1)),
                            float(payload.get("w", .3)), float(payload.get("h", .04)))
    field_name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(payload.get("name", f"field_{uuid.uuid4().hex[:8]}")))[:64]
    field_type = str(payload.get("type", "text")).lower()
    widget = fitz.Widget()
    widget.field_name = field_name
    widget.field_label = str(payload.get("label", field_name))[:120]
    widget.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX if field_type == "checkbox" else fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = rect
    if widget.field_type == fitz.PDF_WIDGET_TYPE_TEXT:
        widget.field_value = str(payload.get("value", ""))[:500]
        widget.text_font = "Helv"
        widget.text_fontsize = max(6, min(float(payload.get("font_size", 10)), 24))
    else:
        widget.field_value = "Off"
    widget.border_width = 1
    widget.border_color = (0.2, 0.4, 0.7)
    widget.fill_color = (1, 1, 1)
    page.add_widget(widget)
    save_document(doc, file_id)
    return {"success": True, "message": "Field formulir interaktif berhasil ditambahkan."}


@app.post("/api/files/{file_id}/enhance-scan")
def enhance_scanned_pdf(file_id: str, payload: dict[str, Any]):
    """Raster enhancement; output is a flattened copy to avoid destroying original."""
    doc = open_document(file_id)
    try:
        from PIL import Image, ImageEnhance, ImageOps, ImageFilter
    except ImportError:
        doc.close()
        raise HTTPException(status_code=501, detail="Fitur Enhance Scan membutuhkan Pillow.")
    output = fitz.open()
    try:
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
            image = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
            image = ImageOps.autocontrast(image, cutoff=1)
            image = ImageEnhance.Contrast(image).enhance(1.25)
            image = ImageEnhance.Sharpness(image).enhance(1.5)
            image = image.filter(ImageFilter.MedianFilter(size=3))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", optimize=True)
            new_page = output.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, stream=buffer.getvalue())
            image.close()
        data = output.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()
        output.close()
    return _download_response(data, "Nusantara_Enhanced_Scan.pdf", "application/pdf")


@app.post("/api/files/{file_id}/measure")
def measure_pdf_distance(file_id: str, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, int(payload.get("page", 0)))
    p1 = fitz.Point(float(payload.get("x1", 0)) * page.rect.width,
                    float(payload.get("y1", 0)) * page.rect.height)
    p2 = fitz.Point(float(payload.get("x2", 0)) * page.rect.width,
                    float(payload.get("y2", 0)) * page.rect.height)
    dx = abs(p2.x - p1.x)
    dy = abs(p2.y - p1.y)
    points_distance = math.hypot(dx, dy)
    points_per_unit = max(.001, float(payload.get("points_per_unit", 72)))
    width_units = dx / points_per_unit
    height_units = dy / points_per_unit
    result = {"distance_points": round(points_distance, 2),
              "distance_units": round(points_distance / points_per_unit, 4),
              "width_units": round(width_units, 4),
              "height_units": round(height_units, 4),
              "area_units_squared": round(width_units * height_units, 6),
              "perimeter_units": round(2 * (width_units + height_units), 4),
              "unit": str(payload.get("unit", "inch"))}
    doc.close()
    return result


@app.post("/api/files/{file_id}/action-wizard")
def run_action_wizard(file_id: str, payload: dict[str, Any]):
    """Run a constrained sequence of local PDF actions."""
    actions = payload.get("actions", [])
    if not isinstance(actions, list) or not actions:
        raise HTTPException(status_code=400, detail="Pilih minimal satu aksi.")
    messages = []
    for action in actions:
        name = str(action).lower()
        if name == "sanitize":
            sanitize_pdf(file_id)
            messages.append("Sanitasi")
        elif name == "header-footer":
            add_header_footer(file_id, {"header": payload.get("header", ""),
                                         "footer": payload.get("footer", ""),
                                         "page_numbers": payload.get("page_numbers", False),
                                         "watermark": payload.get("watermark", "")})
            messages.append("Header/footer")
        elif name == "bates":
            add_bates_numbering(file_id, {"prefix": payload.get("prefix", "NPE"),
                                          "start": payload.get("start", 1),
                                          "digits": payload.get("digits", 6)})
            messages.append("Bates numbering")
        else:
            raise HTTPException(status_code=400, detail=f"Aksi wizard belum didukung: {name}")
    return {"success": True, "message": "Berhasil menjalankan: " + ", ".join(messages)}


@app.post("/api/files/{file_id}/portfolio")
async def create_pdf_portfolio(file_id: str, files: list[UploadFile] = File(default=[])):
    """Create a portable ZIP portfolio while preserving every attachment's original format."""
    pdf = pdf_path(file_id).read_bytes()
    meta = read_meta(file_id)
    buffer = io.BytesIO()
    manifest = {
        "title": meta.get("filename", "document.pdf"),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "description": "Nusantara PDF Portfolio package. Files remain in their original formats.",
        "attachments": []
    }
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("portfolio/main-document.pdf", pdf)
        for index, upload in enumerate(files):
            name = _safe_filename(upload.filename or f"attachment-{index+1}")
            content = await upload.read()
            if len(content) > MAX_IMPORT_BYTES:
                raise HTTPException(status_code=413, detail=f"Lampiran {name} melebihi 100 MB.")
            archive.writestr(f"portfolio/attachments/{index+1:03d}_{name}", content)
            manifest["attachments"].append({"name": name, "size_bytes": len(content)})
        archive.writestr("portfolio/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return _download_response(buffer.getvalue(), "Nusantara_PDF_Portfolio.zip", "application/zip")


@app.post("/api/upload-protected")
async def upload_protected_pdf(file: UploadFile = File(...), password: str = Form("")):
    filename = _safe_filename(file.filename or "protected.pdf")
    content = await file.read()
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="PDF melebihi batas 100 MB.")
    try:
        doc = fitz.open(stream=content, filetype="pdf")
        if doc.is_encrypted and not doc.authenticate(password):
            doc.close()
            raise HTTPException(status_code=401, detail="Kata sandi PDF salah.")
        data = doc.tobytes(garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
        doc.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"PDF tidak dapat dibuka: {exc}")
    return new_record(data, filename)


@app.get("/api/files/{file_id}/pages/{page_index}/images")
def list_page_images(file_id: str, page_index: int):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    items = []
    for index, image in enumerate(page.get_images(full=True)):
        xref = int(image[0])
        rects = page.get_image_rects(xref)
        items.append({
            "index": index, "xref": xref, "width": int(image[2]), "height": int(image[3]),
            "occurrences": len(rects),
            "rects": [[round(r.x0/page.rect.width, 5), round(r.y0/page.rect.height, 5),
                       round(r.width/page.rect.width, 5), round(r.height/page.rect.height, 5)] for r in rects]
        })
    doc.close()
    return {"images": items}


@app.post("/api/files/{file_id}/pages/{page_index}/replace-image")
async def replace_pdf_image(file_id: str, page_index: int, image_index: int, file: UploadFile = File(...)):
    content = await file.read()
    if len(content) > 30 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Gambar pengganti melebihi 30 MB.")
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    images = page.get_images(full=True)
    if image_index < 0 or image_index >= len(images):
        doc.close()
        raise HTTPException(status_code=404, detail="Objek gambar tidak ditemukan.")
    try:
        from PIL import Image
        Image.open(io.BytesIO(content)).verify()
        page.replace_image(int(images[image_index][0]), stream=content)
        save_document(doc, file_id)
        return {"success": True, "message": "Gambar PDF berhasil diganti. Posisi dan ukuran objek mengikuti gambar sebelumnya."}
    except HTTPException:
        raise
    except Exception as exc:
        try:
            doc.close()
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=f"Gambar tidak dapat diganti: {exc}")


@app.post("/api/files/{file_id}/pages/{page_index}/transform-image")
def transform_pdf_image(file_id: str, page_index: int, payload: dict[str, Any]):
    doc = open_document(file_id)
    page = page_or_404(doc, page_index)
    images = page.get_images(full=True)
    try:
        image_index = int(payload.get("image_index", -1))
    except Exception:
        doc.close()
        raise HTTPException(status_code=400, detail="Nomor gambar tidak valid.")
    if image_index < 0 or image_index >= len(images):
        doc.close()
        raise HTTPException(status_code=404, detail="Objek gambar tidak ditemukan.")
    try:
        from PIL import Image
        xref = int(images[image_index][0])
        extracted = doc.extract_image(xref)
        image = Image.open(io.BytesIO(extracted["image"])).convert("RGBA")
        operation = str(payload.get("operation", "rotate")).lower()
        if operation == "rotate":
            angle = int(payload.get("angle", 90))
            if angle not in (90, 180, 270):
                raise HTTPException(status_code=400, detail="Rotasi gambar hanya 90, 180, atau 270 derajat.")
            image = image.rotate(-angle, expand=True)
        elif operation == "crop":
            x = max(0.0, min(float(payload.get("x", 0)), 1.0))
            y = max(0.0, min(float(payload.get("y", 0)), 1.0))
            w = max(0.01, min(float(payload.get("w", 1)), 1.0-x))
            h = max(0.01, min(float(payload.get("h", 1)), 1.0-y))
            box = (int(x*image.width), int(y*image.height),
                   max(int((x+w)*image.width), int(x*image.width)+1),
                   max(int((y+h)*image.height), int(y*image.height)+1))
            image = image.crop(box)
        else:
            raise HTTPException(status_code=400, detail="Operasi gambar tidak dikenal.")
        output = io.BytesIO()
        image.save(output, format="PNG")
        page.replace_image(xref, stream=output.getvalue())
        save_document(doc, file_id)
        return {"success": True, "message": "Transformasi gambar berhasil diterapkan pada objek gambar."}
    except HTTPException:
        doc.close()
        raise
    except Exception as exc:
        doc.close()
        raise HTTPException(status_code=400, detail=f"Transformasi gambar gagal: {exc}")
