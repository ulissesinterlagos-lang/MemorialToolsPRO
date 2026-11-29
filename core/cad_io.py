"""Modulo de persistencia, importacao e exportacao CAD e projetos nativos."""

from __future__ import annotations

import json
from pathlib import Path
import ezdxf
from core.cad_model import (
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
    CircleEntity,
    TextEntity,
)

def save_dxf(drawing: Drawing, filepath: str | Path) -> None:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for ent in drawing.entities:
        if not ent.visible: continue
        if isinstance(ent, PointEntity):
            msp.add_point((ent.x, ent.y, ent.z), dxfattribs={"layer": ent.layer})
        elif isinstance(ent, LineEntity):
            msp.add_line(ent.start, ent.end, dxfattribs={"layer": ent.layer})
        elif isinstance(ent, PolylineEntity):
            msp.add_lwpolyline([(v[0], v[1]) for v in ent.vertices], close=ent.is_closed, dxfattribs={"layer": ent.layer})
        elif isinstance(ent, CircleEntity):
            msp.add_circle(ent.center, radius=ent.radius, dxfattribs={"layer": ent.layer})
    doc.saveas(str(path))

def load_dxf(filepath: str | Path) -> Drawing:
    path = Path(filepath)
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    drawing = Drawing()
    for pt in msp.query("POINT"):
        drawing.add_entity(PointEntity(drawing.generate_id("PT"), pt.dxf.layer, x=pt.dxf.location.x, y=pt.dxf.location.y, z=pt.dxf.location.z), record_undo=False)
    for line in msp.query("LINE"):
        drawing.add_entity(LineEntity(drawing.generate_id("LINE"), line.dxf.layer, start=line.dxf.start, end=line.dxf.end), record_undo=False)
    return drawing

def save_project_json(drawing: Drawing, filepath: str | Path) -> None:
    path = Path(filepath)
    data = {"entities": []}
    for e in drawing.entities:
        d = e.__dict__.copy()
        d["_type"] = type(e).__name__
        data["entities"].append(d)
    path.write_text(json.dumps(data, indent=4))

def load_project_json(filepath: str | Path) -> Drawing:
    data = json.loads(Path(filepath).read_text())
    drawing = Drawing()
    cls_map = {"PointEntity": PointEntity, "LineEntity": LineEntity, "PolylineEntity": PolylineEntity, "CircleEntity": CircleEntity}
    for edata in data["entities"]:
        etype = edata.pop("_type")
        drawing.add_entity(cls_map[etype](**edata), record_undo=False)
    return drawing

def export_view_to_png(drawing: Drawing, filepath: str | Path, dpi: int = 150) -> None:
    pass
