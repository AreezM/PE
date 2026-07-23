"""
Prime Experts — Construction Inspection Spot Mapping
FastAPI backend
Designed and Developed by Areez Mulla
"""
import os
import io
import csv
import shutil
import uuid

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional

from database import get_db, init_db

BASE_DIR = os.path.dirname(__file__)
STORAGE_DIR = os.path.join(BASE_DIR, "storage")
LAYOUTS_DIR = os.path.join(STORAGE_DIR, "layouts")
os.makedirs(LAYOUTS_DIR, exist_ok=True)
COVERS_DIR = os.path.join(STORAGE_DIR, "covers")
os.makedirs(COVERS_DIR, exist_ok=True)

app = FastAPI(title="Prime Experts API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/storage", StaticFiles(directory=STORAGE_DIR), name="storage")


@app.on_event("startup")
def startup():
    init_db()


# ---------- Schemas ----------

class ProjectCreate(BaseModel):
    name: str
    location: Optional[str] = ""
    client: Optional[str] = ""


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    location: Optional[str] = None
    client: Optional[str] = None


class SpotCreate(BaseModel):
    project_id: int
    layout_id: Optional[int] = None
    x_position: float
    y_position: float
    component: Optional[str] = ""


class SpotUpdate(BaseModel):
    spot_name: Optional[str] = None
    reporter: Optional[str] = None
    component: Optional[str] = None
    defect_type: Optional[str] = None
    crack_types: Optional[str] = None
    crack_width: Optional[str] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    description: Optional[str] = None
    recommendation: Optional[str] = None
    x_position: Optional[float] = None
    y_position: Optional[float] = None


# ---------- Helpers ----------

def row_to_dict(row):
    return dict(row) if row else None


def spot_photo_dir(project_id: int, spot_number: str):
    d = os.path.join(STORAGE_DIR, f"project_{project_id}", spot_number)
    os.makedirs(d, exist_ok=True)
    return d


def convert_pdf_to_image(pdf_bytes: bytes) -> bytes:
    """Convert first page of a PDF to a PNG image using PyMuPDF.

    Renders to a target max dimension rather than a fixed zoom factor —
    construction drawings are often exported on large sheet sizes (A0/A1 or
    bigger), and a flat 2.5x zoom on those produced gigantic images that
    then hung the browser when exporting the layout with spots overlaid.
    """
    import fitz  # PyMuPDF
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = doc.load_page(0)
    target_max_px = 3500
    longest_pt = max(page.rect.width, page.rect.height) or 1
    zoom = target_max_px / longest_pt
    zoom = max(0.3, min(zoom, 4.0))  # don't over-zoom tiny pages or under-shrink huge ones
    matrix = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=matrix)
    png_bytes = pix.tobytes("png")
    doc.close()
    return png_bytes


# ---------- Projects ----------

@app.post("/api/projects")
def create_project(p: ProjectCreate):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO project (name, location, client) VALUES (?, ?, ?)",
        (p.name, p.location, p.client),
    )
    conn.commit()
    pid = cur.lastrowid
    row = conn.execute("SELECT * FROM project WHERE id=?", (pid,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.get("/api/projects")
def list_projects():
    conn = get_db()
    projects = conn.execute("SELECT * FROM project ORDER BY created_date DESC").fetchall()
    result = []
    for proj in projects:
        pid = proj["id"]
        total_spots = conn.execute("SELECT COUNT(*) c FROM spot WHERE project_id=?", (pid,)).fetchone()["c"]
        open_issues = conn.execute(
            "SELECT COUNT(*) c FROM spot WHERE project_id=? AND status != 'completed'", (pid,)
        ).fetchone()["c"]
        critical = conn.execute(
            "SELECT COUNT(*) c FROM spot WHERE project_id=? AND severity='critical'", (pid,)
        ).fetchone()["c"]
        last_spot = conn.execute(
            "SELECT created_date FROM spot WHERE project_id=? ORDER BY created_date DESC LIMIT 1", (pid,)
        ).fetchone()
        d = row_to_dict(proj)
        d["total_spots"] = total_spots
        d["open_issues"] = open_issues
        d["critical"] = critical
        d["last_inspection"] = last_spot["created_date"] if last_spot else None
        result.append(d)
    conn.close()
    return result


@app.get("/api/projects/{project_id}")
def get_project(project_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Project not found")
    layouts = conn.execute(
        "SELECT * FROM layout WHERE project_id=? ORDER BY sort_order ASC, id ASC", (project_id,)
    ).fetchall()
    d = row_to_dict(row)
    d["layouts"] = [row_to_dict(l) for l in layouts]
    conn.close()
    return d


@app.put("/api/projects/{project_id}")
def update_project(project_id: int, p: ProjectUpdate):
    conn = get_db()
    row = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Project not found")

    fields = p.dict(exclude_unset=True)
    if fields:
        set_clause = ", ".join(f"{k}=?" for k in fields.keys())
        values = list(fields.values()) + [project_id]
        conn.execute(f"UPDATE project SET {set_clause} WHERE id=?", values)
        conn.commit()

    row = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.post("/api/projects/{project_id}/cover")
async def upload_project_cover(project_id: int, file: UploadFile = File(...)):
    conn = get_db()
    proj = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(404, "Project not found")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        ext = ".jpg"
    fname = f"{uuid.uuid4().hex}{ext}"
    fpath = os.path.join(COVERS_DIR, fname)
    with open(fpath, "wb") as f:
        shutil.copyfileobj(file.file, f)

    rel_path = f"/storage/covers/{fname}"
    conn.execute("UPDATE project SET cover_image=? WHERE id=?", (rel_path, project_id))
    conn.commit()
    row = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int):
    conn = get_db()
    conn.execute("DELETE FROM project WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    proj_dir = os.path.join(STORAGE_DIR, f"project_{project_id}")
    if os.path.exists(proj_dir):
        shutil.rmtree(proj_dir)
    return {"ok": True}


# ---------- Layouts (multiple per project: Ground Floor, Level 1, etc.) ----------

@app.post("/api/projects/{project_id}/layouts")
async def upload_layout(project_id: int, file: UploadFile = File(...), name: str = Form("Layout")):
    conn = get_db()
    proj = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(404, "Project not found")

    raw_bytes = await file.read()
    ext = os.path.splitext(file.filename or "")[1].lower()

    if ext == ".pdf":
        try:
            raw_bytes = convert_pdf_to_image(raw_bytes)
            ext = ".png"
        except Exception as e:
            conn.close()
            raise HTTPException(400, f"Could not convert PDF: {e}")

    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        ext = ".png"

    fname = f"{uuid.uuid4().hex}{ext}"
    fpath = os.path.join(LAYOUTS_DIR, fname)
    with open(fpath, "wb") as f:
        f.write(raw_bytes)

    rel_path = f"/storage/layouts/{fname}"

    max_order = conn.execute(
        "SELECT COALESCE(MAX(sort_order), -1) m FROM layout WHERE project_id=?", (project_id,)
    ).fetchone()["m"]

    cur = conn.execute(
        "INSERT INTO layout (project_id, name, file_path, original_name, sort_order) VALUES (?, ?, ?, ?, ?)",
        (project_id, name or "Layout", rel_path, file.filename, max_order + 1),
    )
    conn.commit()
    lid = cur.lastrowid
    row = conn.execute("SELECT * FROM layout WHERE id=?", (lid,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.get("/api/projects/{project_id}/layouts")
def list_layouts(project_id: int):
    conn = get_db()
    layouts = conn.execute(
        "SELECT * FROM layout WHERE project_id=? ORDER BY sort_order ASC, id ASC", (project_id,)
    ).fetchall()
    conn.close()
    return [row_to_dict(l) for l in layouts]


class LayoutRename(BaseModel):
    name: str


@app.put("/api/layouts/{layout_id}")
def rename_layout(layout_id: int, body: LayoutRename):
    conn = get_db()
    conn.execute("UPDATE layout SET name=? WHERE id=?", (body.name, layout_id))
    conn.commit()
    row = conn.execute("SELECT * FROM layout WHERE id=?", (layout_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Layout not found")
    return row_to_dict(row)


@app.delete("/api/layouts/{layout_id}")
def delete_layout(layout_id: int):
    conn = get_db()
    conn.execute("DELETE FROM layout WHERE id=?", (layout_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------- Spots ----------

@app.post("/api/spots")
def create_spot(s: SpotCreate):
    conn = get_db()
    proj = conn.execute("SELECT * FROM project WHERE id=?", (s.project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(404, "Project not found")

    count = conn.execute("SELECT COUNT(*) c FROM spot WHERE project_id=?", (s.project_id,)).fetchone()["c"]
    spot_number = f"SP-{count + 1:03d}"

    cur = conn.execute(
        """INSERT INTO spot (project_id, layout_id, spot_number, x_position, y_position, component)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (s.project_id, s.layout_id, spot_number, s.x_position, s.y_position, s.component or ""),
    )
    conn.commit()
    sid = cur.lastrowid
    row = conn.execute("SELECT * FROM spot WHERE id=?", (sid,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.get("/api/projects/{project_id}/spots")
def list_spots(project_id: int, layout_id: Optional[int] = None):
    conn = get_db()
    if layout_id is not None:
        spots = conn.execute(
            "SELECT * FROM spot WHERE project_id=? AND layout_id=? ORDER BY id ASC", (project_id, layout_id)
        ).fetchall()
    else:
        spots = conn.execute(
            "SELECT * FROM spot WHERE project_id=? ORDER BY id ASC", (project_id,)
        ).fetchall()
    result = []
    for s in spots:
        d = row_to_dict(s)
        photos = conn.execute("SELECT * FROM photo WHERE spot_id=? ORDER BY id ASC", (s["id"],)).fetchall()
        d["photos"] = [row_to_dict(p) for p in photos]
        result.append(d)
    conn.close()
    return result


@app.get("/api/spots/{spot_id}")
def get_spot(spot_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM spot WHERE id=?", (spot_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Spot not found")
    d = row_to_dict(row)
    photos = conn.execute("SELECT * FROM photo WHERE spot_id=? ORDER BY id ASC", (spot_id,)).fetchall()
    d["photos"] = [row_to_dict(p) for p in photos]
    conn.close()
    return d


@app.put("/api/spots/{spot_id}")
def update_spot(spot_id: int, s: SpotUpdate):
    conn = get_db()
    row = conn.execute("SELECT * FROM spot WHERE id=?", (spot_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Spot not found")

    fields = s.dict(exclude_unset=True)
    if fields:
        set_clause = ", ".join(f"{k}=?" for k in fields.keys())
        values = list(fields.values()) + [spot_id]
        conn.execute(f"UPDATE spot SET {set_clause} WHERE id=?", values)
        conn.commit()

    row = conn.execute("SELECT * FROM spot WHERE id=?", (spot_id,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.delete("/api/spots/{spot_id}")
def delete_spot(spot_id: int):
    conn = get_db()
    conn.execute("DELETE FROM spot WHERE id=?", (spot_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------- Photos ----------

@app.post("/api/spots/{spot_id}/photos")
async def upload_photo(spot_id: int, file: UploadFile = File(...)):
    conn = get_db()
    spot = conn.execute("SELECT * FROM spot WHERE id=?", (spot_id,)).fetchone()
    if not spot:
        conn.close()
        raise HTTPException(404, "Spot not found")

    project_id = spot["project_id"]
    spot_number = spot["spot_number"]
    folder = spot_photo_dir(project_id, spot_number)

    existing = len(os.listdir(folder))
    fname = f"image_{existing + 1:02d}.jpg"
    fpath = os.path.join(folder, fname)
    with open(fpath, "wb") as f:
        shutil.copyfileobj(file.file, f)

    rel_path = f"/storage/project_{project_id}/{spot_number}/{fname}"
    cur = conn.execute(
        "INSERT INTO photo (spot_id, image_path) VALUES (?, ?)", (spot_id, rel_path)
    )
    conn.commit()
    phid = cur.lastrowid
    row = conn.execute("SELECT * FROM photo WHERE id=?", (phid,)).fetchone()
    conn.close()
    return row_to_dict(row)


@app.delete("/api/photos/{photo_id}")
def delete_photo(photo_id: int):
    conn = get_db()
    photo = conn.execute("SELECT * FROM photo WHERE id=?", (photo_id,)).fetchone()
    if photo:
        fpath = os.path.join(BASE_DIR, photo["image_path"].lstrip("/"))
        if os.path.exists(fpath):
            os.remove(fpath)
        conn.execute("DELETE FROM photo WHERE id=?", (photo_id,))
        conn.commit()
    conn.close()
    return {"ok": True}


# ---------- Summary / Dashboard ----------

@app.get("/api/projects/{project_id}/summary")
def project_summary(project_id: int):
    conn = get_db()
    spots = conn.execute("SELECT * FROM spot WHERE project_id=?", (project_id,)).fetchall()
    total = len(spots)
    by_defect = {}
    by_severity = {"none": 0, "low": 0, "medium": 0, "high": 0, "critical": 0}
    by_status = {"open": 0, "monitoring": 0, "repair_required": 0, "completed": 0}
    for s in spots:
        dt_raw = (s["defect_type"] or "").strip()
        defect_list = [d.strip() for d in dt_raw.split(",") if d.strip()] or ["Unspecified"]
        for dt in defect_list:
            by_defect[dt] = by_defect.get(dt, 0) + 1
        sev = s["severity"] or "none"
        if sev in by_severity:
            by_severity[sev] += 1
        st = s["status"] or "open"
        if st in by_status:
            by_status[st] += 1
    conn.close()
    return {
        "total_spots": total,
        "by_defect_type": by_defect,
        "by_severity": by_severity,
        "by_status": by_status,
    }


# ---------- Export ----------

@app.get("/api/projects/{project_id}/export/csv")
def export_csv(project_id: int):
    conn = get_db()
    proj = conn.execute("SELECT * FROM project WHERE id=?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(404, "Project not found")
    spots = conn.execute(
        """SELECT spot.*, layout.name as layout_name FROM spot
           LEFT JOIN layout ON layout.id = spot.layout_id
           WHERE spot.project_id=? ORDER BY spot.id""",
        (project_id,),
    ).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Spot Number", "Spot Name", "Reporter", "Layout", "Component", "Defect Type", "Crack Type", "Crack Width",
        "Severity", "Status", "Description", "Recommendation", "Created Date"
    ])
    for s in spots:
        writer.writerow([
            s["spot_number"], s["spot_name"], s["reporter"], s["layout_name"], s["component"], s["defect_type"],
            s["crack_types"], s["crack_width"],
            s["severity"], s["status"], s["description"], s["recommendation"], s["created_date"]
        ])
    output.seek(0)
    filename = f"{proj['name'].replace(' ', '_')}_inspection_report.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.get("/")
def root():
    return {"status": "Prime Experts API running", "developed_by": "Areez Mulla"}
