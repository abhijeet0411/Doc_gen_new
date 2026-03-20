"""
setup_demo.py — Bootstrap DocGen v2 with sample data and templates.
Run once: python setup_demo.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd
from pathlib import Path
from docx import Document
from docx.shared import Pt, RGBColor, Inches, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH

import database as db
import auth as auth_module
from config import UPLOAD_DIR, TEMPLATE_DIR

db.init_db()
auth_module.ensure_default_admin()
print("[SETUP] DB initialised.")

# ─── Sample Excel Dataset ─────────────────────────────────────────────────────
students = {
    "Name":          ["Rahul Sharma","Priya Patel","Amit Kumar","Sunita Verma",
                      "Rohan Singh","Deepa Nair","Kiran Rao","Meena Joshi","Arjun Gupta","Pooja Mehta"],
    "Roll No":       ["R001","R002","R003","R004","R005","R006","R007","R008","R009","R010"],
    "Class":         ["10-A","10-B","10-A","10-C","10-B","10-C","10-A","10-B","10-C","10-A"],
    "School":        ["St. Xavier's High School"] * 10,
    "Academic Year": ["2024-25"] * 10,
    "Math":          ["88","95","72","81","67","90","78","85","63","91"],
    "Math Grade":    ["A","A+","B+","A","B","A+","B+","A","B","A+"],
    "Science":       ["76","89","68","90","74","82","71","88","79","85"],
    "Sci Grade":     ["B+","A","B","A+","B+","A","B+","A","B+","A"],
    "English":       ["82","91","75","88","69","77","84","79","72","93"],
    "Eng Grade":     ["A","A+","B+","A","B","B+","A","B+","B+","A+"],
    "Total":         ["246","275","215","259","210","249","233","252","214","269"],
    "Percentage":    ["82.0%","91.7%","71.7%","86.3%","70.0%","83.0%","77.7%","84.0%","71.3%","89.7%"],
    "Final Grade":   ["A","A+","B+","A","B+","A","B+","A","B+","A+"],
    "Result":        ["PASS"] * 10,
    "Rank":          ["3","1","8","2","10","4","7","5","9","2"],
    "Date":          ["15-Mar-2025"] * 10,
    "Principal":     ["Dr. S. Krishnamurthy"] * 10,
}
df = pd.DataFrame(students)
excel_path = str(Path(UPLOAD_DIR) / "sample_students.xlsx")
df.to_excel(excel_path, index=False)
db.save_excel(file_name="sample_students.xlsx", file_path=excel_path, sheet_name="Sheet1")
print(f"[SETUP] Excel saved: {excel_path} ({len(df)} rows)")


# ─── Helper for styled paragraphs ─────────────────────────────────────────────
def styled(doc, text, size=12, bold=False, center=False, color=None, sb=0, sa=4):
    p = doc.add_paragraph()
    if center: p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(sb)
    p.paragraph_format.space_after  = Pt(sa)
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = bold
    if color: r.font.color.rgb = RGBColor(*color)
    return p


# ─── Template 1: Marksheet ────────────────────────────────────────────────────
def make_marksheet():
    doc = Document()
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Inches(.8)
        s.left_margin = s.right_margin = Inches(1)

    styled(doc, "{{School}}", 18, True, True, (26,82,118))
    styled(doc, "MARK SHEET — Academic Year {{Academic Year}}", 13, True, True, (40,116,166))
    doc.add_paragraph("─" * 65)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run("Student Name : "); r.font.bold = True
    p.add_run("{{Name}}")
    r2 = p.add_run("          Roll No : "); r2.font.bold = True
    p.add_run("{{Roll No}}")

    p2 = doc.add_paragraph()
    r = p2.add_run("Class        : "); r.font.bold = True
    p2.add_run("{{Class}}")

    doc.add_paragraph()
    table = doc.add_table(rows=5, cols=4)
    table.style = "Table Grid"
    headers = ["Subject","Marks Obtained","Max Marks","Grade"]
    for i,h in enumerate(headers):
        c = table.rows[0].cells[i]
        c.text = h; c.paragraphs[0].runs[0].font.bold = True
    for i,(sub,marks,maxm,grade) in enumerate([
        ("Mathematics","{{Math}}","100","{{Math Grade}}"),
        ("Science","{{Science}}","100","{{Sci Grade}}"),
        ("English","{{English}}","100","{{Eng Grade}}"),
        ("TOTAL","{{Total}}","300","{{Final Grade}}"),
    ], start=1):
        for j,v in enumerate([sub,marks,maxm,grade]):
            table.rows[i].cells[j].text = v
            if sub == "TOTAL":
                table.rows[i].cells[j].paragraphs[0].runs[0].font.bold = True

    doc.add_paragraph()
    styled(doc, "Percentage: {{Percentage}}     Rank: {{Rank}}     Result: {{Result}}", 11, True)
    doc.add_paragraph()
    styled(doc, "Date: {{Date}}", 10)
    styled(doc, "Principal: {{Principal}}", 10, True)

    path = str(Path(TEMPLATE_DIR) / "marksheet_template.docx")
    doc.save(path)
    tid = db.create_template("Marksheet Template", path, "docx", config={
        "mapping": {k:k for k in ["School","Academic Year","Name","Roll No","Class",
                                   "Math","Math Grade","Science","Sci Grade","English","Eng Grade",
                                   "Total","Final Grade","Percentage","Rank","Result","Date","Principal"]}
    })
    print(f"[SETUP] Marksheet template → id={tid}")
    return tid


# ─── Template 2: Certificate ──────────────────────────────────────────────────
def make_certificate():
    doc = Document()
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Inches(1)
        s.left_margin = s.right_margin = Inches(1.2)

    doc.add_paragraph()
    styled(doc, "✦ ─────────────────────────── ✦", 13, center=True, color=(180,140,0))
    styled(doc, "CERTIFICATE OF MERIT", 22, True, True, (26,82,118))
    styled(doc, "{{School}}", 13, True, True, (40,116,166))
    styled(doc, "✦ ─────────────────────────── ✦", 13, center=True, color=(180,140,0))
    doc.add_paragraph()
    styled(doc, "This is to certify that", 12, center=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4); p.paragraph_format.space_after = Pt(4)
    p.add_run("✦  ").font.size = Pt(11)
    r = p.add_run("{{Name}}"); r.font.size = Pt(22); r.font.bold = True
    r.font.color.rgb = RGBColor(26,82,118)
    p.add_run("  ✦").font.size = Pt(11)

    styled(doc, "Roll No: {{Roll No}}  |  Class: {{Class}}", 11, center=True, color=(100,100,100))
    doc.add_paragraph()
    styled(doc,
        "has successfully completed academic year {{Academic Year}} with outstanding performance,\n"
        "securing {{Total}} marks out of 300 ({{Percentage}}) and achieving Grade {{Final Grade}}.",
        12, center=True, color=(60,60,60))
    doc.add_paragraph()
    styled(doc, "Result: {{Result}}", 14, True, True, (30,130,76))
    doc.add_paragraph()
    doc.add_paragraph()
    styled(doc, "Issued on: {{Date}}", 10)
    styled(doc, "Principal: {{Principal}}", 10, True)

    path = str(Path(TEMPLATE_DIR) / "certificate_template.docx")
    doc.save(path)
    tid = db.create_template("Certificate of Merit", path, "docx", config={
        "mapping": {k:k for k in ["School","Name","Roll No","Class","Academic Year",
                                   "Total","Percentage","Final Grade","Result","Date","Principal"]}
    })
    print(f"[SETUP] Certificate template → id={tid}")
    return tid


ms_id   = make_marksheet()
cert_id = make_certificate()


# ─── Sample Users ─────────────────────────────────────────────────────────────
def make_user(uname, pw, role="user"):
    if not db.get_user(uname):
        uid = db.create_user(uname, auth_module.hash_password(pw), role)
        print(f"[SETUP] User: {uname}/{pw} (role={role})")
        return uid
    return db.get_user(uname)["id"]

clerk_id = make_user("marksheet_clerk", "clerk123")
cert_id2 = make_user("cert_officer",    "cert123")
super_id  = make_user("super_user",      "super123")

db.assign_template(clerk_id, ms_id)
db.assign_template(cert_id2, cert_id)
db.assign_template(super_id,  ms_id)
db.assign_template(super_id,  cert_id)

# Pre-populate Google Sheet cache with sample limits
for uname, max_docs in [("marksheet_clerk",50),("cert_officer",50),("super_user",200)]:
    db.upsert_gsheet_row(uname, True, "", max_docs, 0)

print("\n" + "=" * 60)
print("  DocGen v2 SETUP COMPLETE")
print("=" * 60)
print("""
  Users:
  ┌────────────────────┬────────────┬─────────────────────────┐
  │ Username           │ Password   │ Templates               │
  ├────────────────────┼────────────┼─────────────────────────┤
  │ admin              │ admin123   │ Admin (all access)      │
  │ marksheet_clerk    │ clerk123   │ Marksheet               │
  │ cert_officer       │ cert123    │ Certificate             │
  │ super_user         │ super123   │ Both (200 doc quota)    │
  └────────────────────┴────────────┴─────────────────────────┘

  Run: python app.py
  URL: http://127.0.0.1:5000
""")
