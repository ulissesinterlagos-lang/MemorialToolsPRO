"""Motor de Object Snap (OSNAP) para o sistema CAD."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from core.cad_model import CadEntity, CircleEntity, LineEntity, PointEntity, PolylineEntity

@dataclass
class SnapPoint:
    x: float
    y: float
    z: float
    snap_type: str
    entity_id: str
    distance: float

def get_snaps(
    cursor_pos: tuple[float, float],
    entities: Sequence[CadEntity],
    tolerance: float = 1.0,
    layers_dict: dict | None = None,
) -> list[SnapPoint]:
    """Calcula todos os pontos de snap possíveis, priorizando pontos exatos sobre NEAREST e filtrando por visibilidade da camada."""
    snaps: list[SnapPoint] = []
    cx, cy = cursor_pos

    for ent in entities:
        if not ent.visible:
            continue
        if layers_dict and ent.layer in layers_dict:
            lay = layers_dict[ent.layer]
            if hasattr(lay, "visible") and not lay.visible:
                continue
        
        # 1. Snap de Ponto (Node)
        if isinstance(ent, PointEntity):
            dist = math.hypot(ent.x - cx, ent.y - cy)
            if dist <= tolerance:
                snaps.append(SnapPoint(ent.x, ent.y, ent.z, "NODE", ent.entity_id, dist))

        # 2. Snap de Endpoint, Midpoint e Vertex
        elif isinstance(ent, (LineEntity, PolylineEntity)):
            pts = []
            if isinstance(ent, LineEntity):
                pts = [ent.start, ent.end]
            else:
                pts = ent.vertices

            # Endpoint / Vertex
            for i, p in enumerate(pts):
                dist = math.hypot(p[0] - cx, p[1] - cy)
                if dist <= tolerance:
                    stype = "ENDPOINT" if (i == 0 or i == len(pts) - 1) else "VERTEX"
                    snaps.append(SnapPoint(p[0], p[1], p[2], stype, ent.entity_id, dist))

            # Midpoint
            for i in range(len(pts) - 1):
                p1, p2 = pts[i], pts[i + 1]
                mid = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0, (p1[2] + p2[2]) / 2.0)
                dist = math.hypot(mid[0] - cx, mid[1] - cy)
                if dist <= tolerance:
                    snaps.append(SnapPoint(mid[0], mid[1], mid[2], "MIDPOINT", ent.entity_id, dist))

            # Nearest
            for i in range(len(pts) - 1):
                p1, p2 = pts[i], pts[i + 1]
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                length_sq = dx * dx + dy * dy
                if length_sq > 1e-9:
                    t = max(0.0, min(1.0, ((cx - p1[0]) * dx + (cy - p1[1]) * dy) / length_sq))
                    near_x, near_y = p1[0] + t * dx, p1[1] + t * dy
                    dist = math.hypot(near_x - cx, near_y - cy)
                    if dist <= tolerance:
                        if not any(s.entity_id == ent.entity_id and s.snap_type != "NEAREST" for s in snaps):
                            snaps.append(SnapPoint(near_x, near_y, p1[2], "NEAREST", ent.entity_id, dist))

        # 3. Snap de Centro em Círculo
        elif isinstance(ent, CircleEntity):
            dist = math.hypot(ent.center[0] - cx, ent.center[1] - cy)
            if dist <= tolerance:
                snaps.append(SnapPoint(ent.center[0], ent.center[1], ent.center[2], "CENTER", ent.entity_id, dist))

    return sorted(snaps, key=lambda s: s.distance)
