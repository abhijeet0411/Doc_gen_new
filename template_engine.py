"""
template_engine.py — Fill DOCX templates with {{Placeholder}} substitution.
Supports any Unicode including Devanagari (Marathi).
"""
import re, shutil
from pathlib import Path
from docx import Document

PLACEHOLDER_RE = re.compile(r"\{\{([^}]+)\}\}")


def extract_placeholders(file_path: str) -> list[str]:
    """Return sorted list of unique placeholder names from a DOCX."""
    doc   = Document(file_path)
    found = set()

    def scan_text(text):
        found.update(PLACEHOLDER_RE.findall(text))

    for para in doc.paragraphs:
        scan_text(para.text)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    scan_text(para.text)
    for section in doc.sections:
        for part in [section.header, section.footer]:
            if part:
                for para in part.paragraphs:
                    scan_text(para.text)
    return sorted(found)


def _replace_para(para, replacements: dict):
    full = "".join(r.text for r in para.runs)
    if "{{" not in full:
        return
    new = full
    for k, v in replacements.items():
        new = new.replace("{{" + k + "}}", str(v))
    if new == full:
        return
    if para.runs:
        para.runs[0].text = new
        for r in para.runs[1:]:
            r.text = ""
    else:
        para.add_run(new)


def fill_template(template_path: str, data: dict, mapping: dict, output_path: str) -> str:
    """
    Fill a DOCX template and save to output_path.
    mapping: {placeholder_name: excel_column_name}
    data:    {excel_column_name: value}
    """
    # Build replacements: placeholder → actual value
    repl = {}
    for ph, col in mapping.items():
        repl[ph] = data.get(col, "")
    # Also allow direct column-name placeholders (unmapped)
    for col, val in data.items():
        if col not in repl:
            repl[col] = val

    shutil.copy2(template_path, output_path)
    doc = Document(output_path)

    for para in doc.paragraphs:
        _replace_para(para, repl)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    _replace_para(para, repl)
    for section in doc.sections:
        for part in [section.header, section.footer]:
            if part:
                for para in part.paragraphs:
                    _replace_para(para, repl)

    doc.save(output_path)
    return output_path


def load_mapping(config_json: str) -> dict:
    import json
    try:
        return json.loads(config_json or "{}").get("mapping", {})
    except Exception:
        return {}


def build_config(mapping: dict, extra: dict = None) -> dict:
    cfg = {"mapping": mapping}
    if extra:
        cfg.update(extra)
    return cfg
