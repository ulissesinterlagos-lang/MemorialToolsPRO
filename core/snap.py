"""Motor de Object Snap (OSNAP) para o sistema CAD.

Calcula a atração magnética para entidades geométricas (Endpoint, Midpoint, Center, Node, Intersection, Perpendicular, Nearest).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from core.cad_model import CadEntity, LineEntity, PolylineEntity, CircleEntity, PointEntity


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
) -> list[SnapPoint]:
    """Calcula todos os pontos de snap possíveis para a posição do cursor."""
    snaps: list[SnapPoint] = []
    cx, cy = cursor_pos

    for ent in entities:
        # 1. Snap de Ponto (Node)
        if isinstance(ent, PointEntity):
            dist = math.hypot(ent.x - cx, ent.y - cy)
            if dist <= tolerance:
                snaps.append(SnapPoint(ent.x, ent.y, ent.z, "NODE", ent.entity_id, dist))

        # 2. Snap de Endpoint e Midpoint
        elif isinstance(ent, (LineEntity, PolylineEntity)):
            pts = []
            if isinstance(ent, LineEntity):
                pts = [ent.start, ent.end]
            else:
                pts = ent.vertices

            for i, p in enumerate(pts):
                dist = math.hypot(p[0] - cx, p[1] - cy)
                if dist <= tolerance:
                    stype = "ENDPOINT" if (i == 0 or i == len(pts) - 1) else "VERTEX"
                    snaps.append(SnapPoint(p[0], p[1], p[2], stype, ent.entity_id, dist))

            # Midpoint
            for i in range(len(pts) - 1):
                p1, p2 = pts[i], pts[i+1]
                mid = ((p1[0]+p2[0])/2, (p1[1]+p2[1])/2, (p1[2]+p2[2])/2)
                dist = math.hypot(mid[0] - cx, mid[1] - cy)
                if dist <= tolerance:
                    snaps.append(SnapPoint(mid[0], mid[1], mid[2], "MIDPOINT", ent.entity_id, dist))

        # 3. Snap de Centro
        elif isinstance(ent, CircleEntity):
            dist = math.hypot(ent.center[0] - cx, ent.center[1] - cy)
            if dist <= tolerance:
                snaps.append(SnapPoint(ent.center[0], ent.center[1], ent.center[2], "CENTER", ent.entity_id, dist))

    return sorted(snaps, key=lambda s: s.distance)
