from __future__ import annotations

import json
import threading
from pathlib import Path

HOLO_DIR = Path.home() / ".vortis" / "holo"
MESH_FILE = HOLO_DIR / "mesh.json"
TRIANGLE_CAP = 50000
_lock = threading.Lock()
_version = [0]


def _collect(bodies, tolerance: float):
    positions, indices, owner = [], [], []
    base = 0
    face_no = 0
    for b in range(1, bodies.Count + 1):
        faces = bodies.Item(b).Faces
        for f in range(1, faces.Count + 1):
            face_no += 1
            try:
                vcount, fcount, coords, _, idx = faces.Item(f).CalculateFacets(tolerance)
            except Exception:
                continue
            for i in range(0, vcount * 3, 3):
                positions += [round(coords[i] * 10, 3), round(coords[i + 1] * 10, 3), round(coords[i + 2] * 10, 3)]
            indices += [base + int(k) - 1 for k in idx[:fcount * 3]]
            owner += [face_no] * fcount
            base += vcount
    return positions, indices, owner


def extract(app, tolerance: float = 0.02) -> dict:
    doc = app.ActiveDocument
    bodies = doc.ComponentDefinition.SurfaceBodies
    if bodies.Count == 0:
        return {"name": str(doc.DisplayName), "positions": [], "indices": [], "faces": []}
    positions, indices, owner = [], [], []
    for _ in range(4):
        positions, indices, owner = _collect(bodies, tolerance)
        if len(indices) // 3 <= TRIANGLE_CAP:
            break
        tolerance *= 2.5
    return {"name": str(doc.DisplayName), "positions": positions, "indices": indices, "faces": owner}


def publish(app) -> int:
    data = extract(app)
    with _lock:
        _version[0] += 1
        data["version"] = _version[0]
        HOLO_DIR.mkdir(parents=True, exist_ok=True)
        tmp = MESH_FILE.with_suffix(".part")
        tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        tmp.replace(MESH_FILE)
    return _version[0]


def current() -> bytes:
    with _lock:
        try:
            return MESH_FILE.read_bytes()
        except OSError:
            return b""
