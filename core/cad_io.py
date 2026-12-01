"""Modulo de persistencia, importacao e exportacao CAD e projetos nativos."""

from __future__ import annotations

import json
import math
from pathlib import Path

import ezdxf
from ezdxf.colors import aci2rgb

from core.cad_model import (
    ArcEntity,
    CadEntity,
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
    TextEntity,
)


_ACI_RGB: dict[int, tuple[int, int, int]] = {
    1: (255, 0, 0),
    2: (255, 255, 0),
    3: (0, 255, 0),
    4: (0, 255, 255),
    5: (0, 0, 255),
    6: (255, 0, 255),
    7: (255, 255, 255),
    8: (128, 128, 128),
    9: (192, 192, 192),
    10: (255, 255, 255),
    11: (255, 128, 0),
    12: (255, 192, 0),
    13: (255, 255, 128),
    14: (128, 255, 128),
    15: (0, 255, 128),
    16: (0, 128, 128),
    17: (0, 128, 255),
    18: (0, 0, 128),
    19: (128, 0, 128),
    20: (128, 0, 0),
    21: (192, 192, 192),
    22: (255, 128, 128),
    23: (255, 192, 192),
    24: (255, 255, 192),
    25: (192, 255, 192),
    26: (128, 255, 192),
    27: (128, 255, 255),
    28: (128, 192, 255),
    29: (128, 128, 255),
    30: (192, 128, 255),
    31: (192, 128, 192),
}


def _rgb_to_aci(rgb: tuple[float, float, float] | None) -> int:
    if rgb is None:
        return 0
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])
    best_aci, best_dist = 7, None
    for aci, ref in _ACI_RGB.items():
        dist = (r - ref[0]) ** 2 + (g - ref[1]) ** 2 + (b - ref[2]) ** 2
        if best_dist is None or dist < best_dist:
            best_aci, best_dist = aci, dist
    return best_aci


def _aci_to_rgb(aci: int | None) -> tuple[int, int, int] | None:
    if not isinstance(aci, int) or aci <= 0 or aci == 256:
        return None
    rgb = aci2rgb(aci)
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def save_dxf(drawing: Drawing, filepath: str | Path) -> None:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for name, lay in drawing.layers.items():
        if name in doc.layers:
            continue
        dxfattribs: dict = {}
        if lay.color_rgb is not None:
            dxfattribs["color"] = _rgb_to_aci(lay.color_rgb)
        doc.layers.new(name, dxfattribs=dxfattribs)
    for ent in drawing.entities:
        if not ent.visible:
            continue
        dxfattribs = {"layer": ent.layer}
        if ent.color is not None:
            dxfattribs["color"] = _rgb_to_aci(ent.color)
        if isinstance(ent, PointEntity):
            msp.add_point((ent.x, ent.y, ent.z), dxfattribs=dxfattribs)
        elif isinstance(ent, LineEntity):
            msp.add_line(ent.start, ent.end, dxfattribs=dxfattribs)
        elif isinstance(ent, PolylineEntity):
            if not ent.vertices:
                continue
            msp.add_lwpolyline(
                [(v[0], v[1]) for v in ent.vertices],
                close=ent.is_closed,
                dxfattribs=dxfattribs,
            )
        elif isinstance(ent, CircleEntity):
            msp.add_circle(ent.center, radius=ent.radius, dxfattribs=dxfattribs)
        elif isinstance(ent, ArcEntity):
            msp.add_arc(ent.center, radius=ent.radius, start_angle=ent.start_angle, end_angle=ent.end_angle, dxfattribs=dxfattribs)
        elif isinstance(ent, TextEntity):
            msp.add_text(ent.text, dxfattribs={**dxfattribs, "height": ent.height, "insert": ent.position, "rotation": ent.rotation_deg})
    doc.saveas(str(path))


def load_dxf(filepath: str | Path) -> Drawing:
    path = Path(filepath)
    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    drawing = Drawing()
    for layer in doc.layers:
        name = layer.dxf.name
        if name in drawing.layers or name == "Defpoints":
            continue
        drawing.add_layer(name, color_rgb=_aci_to_rgb(layer.dxf.color) or (255, 255, 255))
    for pt in msp.query("POINT"):
        drawing.add_entity(
            PointEntity(
                drawing.generate_id("PT"),
                pt.dxf.layer,
                color=_aci_to_rgb(pt.dxf.color),
                x=pt.dxf.location.x,
                y=pt.dxf.location.y,
                z=pt.dxf.location.z,
            ),
            record_undo=False,
        )
    for line in msp.query("LINE"):
        drawing.add_entity(
            LineEntity(
                drawing.generate_id("LINE"),
                line.dxf.layer,
                color=_aci_to_rgb(line.dxf.color),
                start=tuple(line.dxf.start),
                end=tuple(line.dxf.end),
            ),
            record_undo=False,
        )
    for poly in msp.query("LWPOLYLINE"):
        vertices = [
            (float(p[0]), float(p[1]), float(p[2])) for p in poly.get_points(format="xyzb")
        ]
        drawing.add_entity(
            PolylineEntity(
                drawing.generate_id("PL"),
                poly.dxf.layer,
                color=_aci_to_rgb(poly.dxf.color),
                vertices=vertices,
                is_closed=bool(poly.dxf.flags & 1),
            ),
            record_undo=False,
        )
    for circ in msp.query("CIRCLE"):
        drawing.add_entity(
            CircleEntity(
                drawing.generate_id("CIRC"),
                circ.dxf.layer,
                color=_aci_to_rgb(circ.dxf.color),
                center=tuple(circ.dxf.center),
                radius=circ.dxf.radius,
            ),
            record_undo=False,
        )
    for arc in msp.query("ARC"):
        drawing.add_entity(
            ArcEntity(
                drawing.generate_id("ARC"),
                arc.dxf.layer,
                color=_aci_to_rgb(arc.dxf.color),
                center=tuple(arc.dxf.center),
                radius=arc.dxf.radius,
                start_angle=arc.dxf.start_angle,
                end_angle=arc.dxf.end_angle,
            ),
            record_undo=False,
        )
    for txt in msp.query("TEXT"):
        drawing.add_entity(
            TextEntity(
                drawing.generate_id("TXT"),
                txt.dxf.layer,
                color=_aci_to_rgb(txt.dxf.color),
                text=txt.dxf.text,
                position=tuple(txt.dxf.insert),
                height=txt.dxf.height,
                rotation_deg=txt.dxf.rotation,
            ),
            record_undo=False,
        )
    return drawing


def _entity_to_dict(entity: CadEntity) -> dict:
    data: dict = {
        "_type": type(entity).__name__,
        "entity_id": entity.entity_id,
        "layer": entity.layer,
        "color": list(entity.color) if entity.color is not None else None,
        "visible": entity.visible,
    }
    if isinstance(entity, PointEntity):
        data["x"], data["y"], data["z"] = entity.x, entity.y, entity.z
    elif isinstance(entity, LineEntity):
        data["start"], data["end"] = list(entity.start), list(entity.end)
    elif isinstance(entity, PolylineEntity):
        data["vertices"] = [list(v) for v in entity.vertices]
        data["is_closed"] = entity.is_closed
    elif isinstance(entity, CircleEntity):
        data["center"], data["radius"] = list(entity.center), entity.radius
    elif isinstance(entity, ArcEntity):
        data["center"] = list(entity.center)
        data["radius"] = entity.radius
        data["start_angle"] = entity.start_angle
        data["end_angle"] = entity.end_angle
    elif isinstance(entity, TextEntity):
        data["text"] = entity.text
        data["position"] = list(entity.position)
        data["height"] = entity.height
        data["rotation_deg"] = entity.rotation_deg
    else:
        raise TypeError(f"Tipo de entidade nao suportado: {type(entity).__name__}")
    return data


_ENTITY_CLASSES: dict[str, type] = {
    "PointEntity": PointEntity,
    "LineEntity": LineEntity,
    "PolylineEntity": PolylineEntity,
    "CircleEntity": CircleEntity,
    "ArcEntity": ArcEntity,
    "TextEntity": TextEntity,
}


def _entity_from_dict(data: dict) -> CadEntity:
    entity_type = data.pop("_type")
    cls = _ENTITY_CLASSES.get(entity_type)
    if cls is None:
        raise ValueError(f"Tipo de entidade desconhecido no projeto: {entity_type!r}")
    payload = dict(data)
    for key in ("start", "end", "center", "position"):
        value = payload.get(key)
        if isinstance(value, list):
            payload[key] = tuple(value)
    if isinstance(payload.get("vertices"), list):
        payload["vertices"] = [tuple(v) for v in payload["vertices"]]
    color = payload.get("color")
    if isinstance(color, list):
        payload["color"] = tuple(color)
    return cls(**payload)


def save_project(drawing: Drawing, filepath: str | Path) -> None:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "format": "vitacad-project",
        "version": 1,
        "active_layer": drawing.active_layer,
        "layers": {
            name: {
                "color_rgb": list(lay.color_rgb) if lay.color_rgb is not None else None,
                "line_thickness": lay.line_thickness,
                "visible": lay.visible,
                "locked": lay.locked,
            }
            for name, lay in drawing.layers.items()
        },
        "entities": [_entity_to_dict(entity) for entity in drawing.entities],
    }
    path.write_text(json.dumps(data, indent=4), encoding="utf-8")


def load_project(filepath: str | Path) -> Drawing:
    data = json.loads(Path(filepath).read_text(encoding="utf-8"))
    drawing = Drawing()
    for name, lay_data in (data.get("layers") or {}).items():
        color_rgb = tuple(lay_data.get("color_rgb") or (255, 255, 255))
        lay = drawing.add_layer(
            name,
            color_rgb=color_rgb,
            line_thickness=float(lay_data.get("line_thickness") or 1.0),
        )
        lay.visible = bool(lay_data.get("visible", True))
        lay.locked = bool(lay_data.get("locked", False))
    drawing.active_layer = data.get("active_layer") or "0"
    for edata in data.get("entities") or []:
        drawing.add_entity(_entity_from_dict(edata), record_undo=False)
    return drawing


def export_view_to_png(drawing: Drawing, filepath: str | Path, dpi: int = 150) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Arc as MatplotlibArc
    from matplotlib.patches import Circle as MatplotlibCircle

    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8.0, 6.0), dpi=dpi)
    for ent in drawing.entities:
        if not ent.visible:
            continue
        rgb = ent.color if ent.color is not None else (255, 255, 255)
        color = (float(rgb[0]) / 255.0, float(rgb[1]) / 255.0, float(rgb[2]) / 255.0)
        if isinstance(ent, PointEntity):
            ax.plot([ent.x], [ent.y], marker="o", color=color, markersize=4)
        elif isinstance(ent, LineEntity):
            ax.plot([ent.start[0], ent.end[0]], [ent.start[1], ent.end[1]], color=color, marker="o", markersize=3)
        elif isinstance(ent, PolylineEntity):
            if not ent.vertices:
                continue
            xs = [v[0] for v in ent.vertices]
            ys = [v[1] for v in ent.vertices]
            if ent.is_closed:
                xs.append(xs[0])
                ys.append(ys[0])
            ax.plot(xs, ys, color=color)
        elif isinstance(ent, CircleEntity):
            ax.add_patch(MatplotlibCircle((ent.center[0], ent.center[1]), abs(ent.radius), fill=False, edgecolor=color, facecolor="none"))
        elif isinstance(ent, ArcEntity):
            ax.add_patch(MatplotlibArc((ent.center[0], ent.center[1]), 2 * abs(ent.radius), 2 * abs(ent.radius), theta1=math.radians(ent.start_angle), theta2=math.radians(ent.end_angle), color=color, fill=False, edgecolor=color, facecolor="none"))
        elif isinstance(ent, TextEntity):
            ax.text(ent.position[0], ent.position[1], ent.text, fontsize=max(1.0, float(ent.height) * 2.0), color=color)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(str(path), dpi=dpi)
    plt.close(fig)
