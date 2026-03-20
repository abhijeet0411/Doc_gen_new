"""
generator.py — Document generation engine v2.
Supports per-user output dirs, mapping overrides, bulk batching,
PDF merging (Print All), and ZIP packaging (Download All).
"""
import os, uuid, zipfile, tempfile, shutil, subprocess, logging, io, base64
from pathlib import Path
from datetime import datetime
from typing import Optional

from pypdf import PdfWriter, PdfReader

import database as db
import template_engine as te
from config import OUTPUT_DIR, TEMP_DIR, BULK_BATCH_SIZE

logger = logging.getLogger(__name__)


def _uid():  return uuid.uuid4().hex[:8]
def _ts():   return datetime.now().strftime("%Y%m%d_%H%M%S")
def _safe(n): return "".join(c if c.isalnum() else "_" for c in n)


def _docx_to_pdf(docx_path: str, out_dir: str) -> Optional[str]:
    try:
        r = subprocess.run(
            ["soffice","--headless","--convert-to","pdf","--outdir",out_dir,docx_path],
            capture_output=True, text=True, timeout=60)
        pdf = Path(out_dir) / (Path(docx_path).stem + ".pdf")
        return str(pdf) if r.returncode == 0 and pdf.exists() else None
    except Exception as e:
        logger.error(f"[GEN] soffice: {e}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Single document
# ─────────────────────────────────────────────────────────────────────────────

def generate_one(template_id: int, row_data: dict,
                 out_dir: str = None,
                 mapping_override: dict = None) -> dict:
    tmpl = db.get_template(template_id)
    if not tmpl:
        return {"docx_path": None, "pdf_path": None, "error": "Template not found"}
    if not Path(tmpl["file_path"]).exists():
        return {"docx_path": None, "pdf_path": None, "error": "Template file missing"}

    # Resolve mapping: override wins over global config
    if mapping_override is not None:
        mapping = mapping_override
    else:
        mapping = te.load_mapping(tmpl["config_json"])

    outdir   = out_dir or OUTPUT_DIR
    stem     = f"{_safe(tmpl['template_name'])}_{_ts()}_{_uid()}"
    docx_out = str(Path(outdir) / f"{stem}.docx")

    try:
        te.fill_template(tmpl["file_path"], row_data, mapping, docx_out)
    except Exception as e:
        return {"docx_path": None, "pdf_path": None, "error": f"Fill error: {e}"}

    pdf_out = _docx_to_pdf(docx_out, outdir)
    return {"docx_path": docx_out, "pdf_path": pdf_out, "error": None}


# ─────────────────────────────────────────────────────────────────────────────
# Bulk generation
# ─────────────────────────────────────────────────────────────────────────────

def generate_bulk(template_id: int, rows: list[dict],
                  username: str = "",
                  out_dir: str = None,
                  mapping_override: dict = None) -> dict:
    if not rows:
        return {"pdf_paths": [], "merged_pdf": None, "zip_path": None,
                "errors": ["No records provided"], "count": 0}

    session_dir = Path(TEMP_DIR) / f"bulk_{_ts()}_{_uid()}"
    session_dir.mkdir(parents=True, exist_ok=True)

    pdf_paths, errors = [], []
    total = len(rows)
    logger.info(f"[GEN] Bulk: {total} docs, user={username}")

    for i in range(0, total, BULK_BATCH_SIZE):
        for j, row in enumerate(rows[i:i+BULK_BATCH_SIZE]):
            r = generate_one(template_id, row,
                             out_dir=str(session_dir),
                             mapping_override=mapping_override)
            if r["error"]:
                errors.append(f"Row {i+j+1}: {r['error']}")
            elif r["pdf_path"]:
                pdf_paths.append(r["pdf_path"])

    # Move to final output dir
    final_dir = Path(out_dir) if out_dir else Path(OUTPUT_DIR)
    final_dir.mkdir(parents=True, exist_ok=True)
    final_pdfs = []
    for p in pdf_paths:
        dest = final_dir / Path(p).name
        shutil.move(p, dest)
        final_pdfs.append(str(dest))

    merged = merge_pdfs(final_pdfs, username=username, out_dir=str(final_dir))
    zipped = zip_pdfs(final_pdfs, username=username, out_dir=str(final_dir))

    shutil.rmtree(session_dir, ignore_errors=True)
    return {"pdf_paths": final_pdfs, "merged_pdf": merged,
            "zip_path": zipped, "errors": errors, "count": len(final_pdfs)}


# ─────────────────────────────────────────────────────────────────────────────
# PDF merge  — PRINT ALL core
# ─────────────────────────────────────────────────────────────────────────────

def merge_pdfs(pdf_paths: list[str], username: str = "",
               out_dir: str = None) -> Optional[str]:
    """
    Merge all PDFs into ONE file for Print All.
    Single browser tab → single Ctrl+P dialog.
    """
    valid = [p for p in pdf_paths if p and Path(p).exists()]
    if not valid:
        return None

    outdir = Path(out_dir) if out_dir else Path(OUTPUT_DIR)
    dest   = str(outdir / f"combined_{_safe(username)}_{_ts()}_{_uid()}.pdf")

    writer = PdfWriter()
    for f in valid:
        try:
            for page in PdfReader(f).pages:
                writer.add_page(page)
        except Exception as e:
            logger.warning(f"[MERGE] Skipping {f}: {e}")

    if not writer.pages:
        return None

    with open(dest, "wb") as fh:
        writer.write(fh)

    logger.info(f"[MERGE] {len(valid)} PDFs → {dest} ({Path(dest).stat().st_size//1024}KB)")
    return dest


# ─────────────────────────────────────────────────────────────────────────────
# ZIP  — DOWNLOAD ALL core
# ─────────────────────────────────────────────────────────────────────────────

def zip_pdfs(pdf_paths: list[str], username: str = "",
             out_dir: str = None) -> Optional[str]:
    valid = [p for p in pdf_paths if p and Path(p).exists()]
    if not valid:
        return None

    outdir = Path(out_dir) if out_dir else Path(OUTPUT_DIR)
    dest   = str(outdir / f"documents_{_safe(username)}_{_ts()}_{_uid()}.zip")

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in valid:
            zf.write(f, Path(f).name)

    logger.info(f"[ZIP] {len(valid)} → {dest}")
    return dest


# ─────────────────────────────────────────────────────────────────────────────
# Preview
# ─────────────────────────────────────────────────────────────────────────────

def generate_preview(template_id: int, row_data: dict) -> list[str]:
    return generate_preview_with_mapping(template_id, row_data, mapping_override=None)

def generate_preview_with_mapping(template_id: int, row_data: dict,
                                   mapping_override: dict = None) -> list[str]:
    tmp = tempfile.mkdtemp(prefix="docgen_prev_")
    try:
        r = generate_one(template_id, row_data, out_dir=tmp,
                         mapping_override=mapping_override)
        if r["error"] or not r["pdf_path"]:
            return []
        from pdf2image import convert_from_path
        imgs   = convert_from_path(r["pdf_path"], dpi=120, fmt="jpeg")
        result = []
        for img in imgs:
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=82)
            result.append(f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}")
        return result
    except Exception as e:
        logger.error(f"[PREVIEW] {e}")
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────────────
# Listing / cleanup
# ─────────────────────────────────────────────────────────────────────────────

def list_outputs() -> list[dict]:
    out = []
    for f in sorted(Path(OUTPUT_DIR).iterdir(),
                    key=lambda p: p.stat().st_mtime, reverse=True):
        if f.is_file() and f.suffix in (".pdf",".docx",".zip"):
            out.append({"name": f.name, "path": str(f),
                        "size_kb": round(f.stat().st_size/1024,1),
                        "modified": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")})
    return out

def cleanup_old_files(max_age_hours: int = 48):
    import time
    cutoff = time.time() - max_age_hours * 3600
    for d in [OUTPUT_DIR, TEMP_DIR]:
        for f in Path(d).iterdir():
            try:
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
            except Exception:
                pass
