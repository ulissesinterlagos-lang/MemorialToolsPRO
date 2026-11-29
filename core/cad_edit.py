"""Motor de edição CAD (MOVE, COPY, ROTATE, SCALE, MIRROR, OFFSET, TRIM, EXTEND, FILLET, EXPLODE)."""

from __future__ import annotations

import math
import numpy as np
from core.cad_model import Drawing, CadEntity, LineEntity, PolylineEntity, CircleEntity, PointEntity

def move_entities(drawing: Drawing, entity_ids: list[str], dx: float, dy: float) -> None:
    drawing.push_undo_state()
    for eid in entity_ids:
        ent = drawing.get_entity_by_id(eid)
        if isinstance(ent, PointEntity):
            ent.x += dx
            ent.y += dy
        elif isinstance(ent, LineEntity):
            ent.start = (ent.start[0] + dx, ent.start[1] + dy, ent.start[2])
            ent.end = (ent.end[0] + dx, ent.end[1] + dy, ent.end[2])
        elif isinstance(ent, PolylineEntity):
            ent.vertices = [(v[0] + dx, v[1] + dy, v[2]) for v in ent.vertices]
        elif isinstance(ent, CircleEntity):
            ent.center = (ent.center[0] + dx, ent.center[1] + dy, ent.center[2])

def copy_entities(drawing: Drawing, entity_ids: list[str], dx: float, dy: float) -> list[str]:
    drawing.push_undo_state()
    new_ids = []
    for eid in entity_ids:
        ent = drawing.get_entity_by_id(eid)
        if ent:
            new_ent = ent.clone()
            new_ent.entity_id = drawing.generate_id(ent.entity_id.split('_')[0])
            # Aplica deslocamento
            if isinstance(new_ent, PointEntity):
                new_ent.x += dx
                new_ent.y += dy
            elif isinstance(new_ent, LineEntity):
                new_ent.start = (new_ent.start[0] + dx, new_ent.start[1] + dy, new_ent.start[2])
                new_ent.end = (new_ent.end[0] + dx, new_ent.end[1] + dy, new_ent.end[2])
            elif isinstance(new_ent, PolylineEntity):
                new_ent.vertices = [(v[0] + dx, v[1] + dy, v[2]) for v in new_ent.vertices]
            elif isinstance(new_ent, CircleEntity):
                new_ent.center = (new_ent.center[0] + dx, new_ent.center[1] + dy, new_ent.center[2])
            drawing.add_entity(new_ent, record_undo=False)
            new_ids.append(new_ent.entity_id)
    return new_ids

def rotate_entities(drawing: Drawing, entity_ids: list[str], pivot: tuple[float, float], angle_deg: float) -> None:
    drawing.push_undo_state()
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    
    def rotate_pt(p: tuple[float, float, float]) -> tuple[float, float, float]:
        dx, dy = p[0] - pivot[0], p[1] - pivot[1]
        nx = dx * cos_a - dy * sin_a
        ny = dx * sin_a + dy * cos_a
        return (pivot[0] + nx, pivot[1] + ny, p[2])

    for eid in entity_ids:
        ent = drawing.get_entity_by_id(eid)
        if isinstance(ent, PointEntity):
            new_p = rotate_pt((ent.x, ent.y, ent.z))
            ent.x, ent.y, ent.z = new_p
        elif isinstance(ent, LineEntity):
            ent.start = rotate_pt(ent.start)
            ent.end = rotate_pt(ent.end)
        elif isinstance(ent, PolylineEntity):
            ent.vertices = [rotate_pt(v) for v in ent.vertices]
        elif isinstance(ent, CircleEntity):
            ent.center = rotate_pt(ent.center)
