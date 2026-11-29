"""Módulo de persistência, importação e exportação CAD e projetos nativos (core/cad_io.py).

Fornece:
1. Exportação e importação rigorosa de arquivos DXF (.dxf) utilizando ezdxf:
   - Suporte completo a camadas (layers), cores, espessuras e visibilidade.
   - Entidades suportadas: POINT, LINE, CIRCLE, LWPOLYLINE, TEXT.
2. Salvamento e carregamento de projetos nativos em formato JSON (.json),
   preservando entidades geométricas, camadas, pilha de histórico e estado do desenho.
3. Exportação de alta fidelidade da vista CAD para imagem PNG utilizando matplotlib (com importação defensiva).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import ezdxf
import numpy as np

from core.cad_model import (
    ArcEntity,
    CadEntity,
    CadLayerDef,
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
    TextEntity,
)


def save_dxf(drawing: Drawing, filepath: str | Path) -> None:
    """Salva o documento de desenho CAD em arquivo DXF (.dxf) utilizando ezdxf."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    for layer_name, lay in drawing.layers.items():
        if layer_name not in doc.layers:
            color_index = 7
            r, g, b = lay.color_rgb
            if r > 200 and g < 50 and b < 50:
                color_index = 1
            elif r < 50 and g > 200 and b < 50:
                color_index = 3
            elif r < 50 and g < 50 and b > 200:
                color_index = 5
            elif r > 200 and g > 200 and b < 50:
                color_index = 2
            elif r > 200 and g < 50 and b > 200:
                color_index = 6
            elif r < 50 and g > 200 and b > 200:
                color_index = 4

            doc.layers.add(
                name=layer_name,
                color=color_index,
                linetype="Continuous",
            )

    for ent in drawing.entities:
        if not ent.visible:
            continue

        if isinstance(ent, PointEntity):
            msp.add_point((ent.x, ent.y, ent.z), dxfattribs={"layer": ent.layer})

        elif isinstance(ent, LineEntity):
            msp.add_line(ent.start, ent.end, dxfattribs={"layer": ent.layer})

        elif isinstance(ent, PolylineEntity):
            pts_2d_or_3d = [(v[0], v[1]) for v in ent.vertices]
            msp.add_lwpolyline(
                pts_2d_or_3d,
                close=ent.is_closed,
                dxfattribs={"layer": ent.layer},
            )

        elif isinstance(ent, CircleEntity):
            msp.add_circle(
                ent.center,
                radius=ent.radius,
                dxfattribs={"layer": ent.layer},
            )

        elif isinstance(ent, ArcEntity):
            msp.add_arc(
                center=ent.center,
                radius=ent.radius,
                start_angle=ent.start_angle_deg,
                end_angle=ent.end_angle_deg,
                dxfattribs={"layer": ent.layer},
            )

        elif isinstance(ent, TextEntity):
            txt_obj = msp.add_text(
                ent.text,
                dxfattribs={
                    "layer": ent.layer,
                    "height": ent.height,
                    "rotation": ent.rotation_deg,
                },
            )
            txt_obj.set_placement(ent.position)

    doc.saveas(str(path))


def load_dxf(filepath: str | Path) -> Drawing:
    """Carrega um arquivo DXF (.dxf) e o converte para a estrutura de Drawing do VitaCAD."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo DXF não encontrado: {path}")

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    drawing = Drawing()

    drawing.layers.clear()
    for layer in doc.layers:
        name = layer.dxf.name
        aci = layer.color
        color_map = {
            1: (255, 50, 50),
            2: (255, 255, 0),
            3: (50, 255, 50),
            4: (0, 255, 255),
            5: (50, 50, 255),
            6: (255, 0, 255),
            7: (255, 255, 255),
            8: (128, 128, 128),
        }
        rgb = color_map.get(aci, (255, 255, 255))
        drawing.add_layer(name=name, color_rgb=rgb)

    if "0" not in drawing.layers:
        drawing.add_layer("0", color_rgb=(255, 255, 255))

    for pt in msp.query("POINT"):
        loc = pt.dxf.location
        drawing.add_entity(
            PointEntity(
                entity_id=drawing.generate_id("PT"),
                layer=pt.dxf.layer,
                x=float(loc.x),
                y=float(loc.y),
                z=float(loc.z) if hasattr(loc, "z") else 0.0,
            ),
            record_undo=False,
        )

    for line in msp.query("LINE"):
        s = line.dxf.start
        e = line.dxf.end
        drawing.add_entity(
            LineEntity(
                entity_id=drawing.generate_id("LINE"),
                layer=line.dxf.layer,
                start=(float(s.x), float(s.y), float(s.z) if hasattr(s, "z") else 0.0),
                end=(float(e.x), float(e.y), float(e.z) if hasattr(e, "z") else 0.0),
            ),
            record_undo=False,
        )

    for lw in msp.query("LWPOLYLINE"):
        pts_2d = lw.get_points(format="xy")
        verts = [(float(x), float(y), 0.0) for x, y in pts_2d]
        drawing.add_entity(
            PolylineEntity(
                entity_id=drawing.generate_id("PLINE"),
                layer=lw.dxf.layer,
                vertices=verts,
                is_closed=lw.closed,
            ),
            record_undo=False,
        )

    for poly in msp.query("POLYLINE"):
        verts = [(float(v.dxf.location.x), float(v.dxf.location.y), float(v.dxf.location.z)) for v in poly.vertices]
        drawing.add_entity(
            PolylineEntity(
                entity_id=drawing.generate_id("PLINE"),
                layer=poly.dxf.layer,
                vertices=verts,
                is_closed=poly.is_closed,
            ),
            record_undo=False,
        )

    for circ in msp.query("CIRCLE"):
        c = circ.dxf.center
        drawing.add_entity(
            CircleEntity(
                entity_id=drawing.generate_id("CIRC"),
                layer=circ.dxf.layer,
                center=(float(c.x), float(c.y), float(c.z) if hasattr(c, "z") else 0.0),
                radius=float(circ.dxf.radius),
            ),
            record_undo=False,
        )

    for txt in msp.query("TEXT MTEXT"):
        content = txt.dxf.text if txt.dxftype() == "TEXT" else txt.text
        pos = txt.dxf.insert
        height = float(txt.dxf.height) if hasattr(txt.dxf, "height") else 2.5
        rot = float(txt.dxf.rotation) if hasattr(txt.dxf, "rotation") else 0.0
        drawing.add_entity(
            TextEntity(
                entity_id=drawing.generate_id("TXT"),
                layer=txt.dxf.layer,
                text=content.strip(),
                position=(float(pos.x), float(pos.y), float(pos.z) if hasattr(pos, "z") else 0.0),
                height=height,
                rotation_deg=rot,
            ),
            record_undo=False,
        )

    return drawing


def save_project_json(drawing: Drawing, filepath: str | Path) -> None:
    """Salva o projeto nativo do VitaCAD em arquivo JSON (.json)."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    layers_dict = {}
    for name, lay in drawing.layers.items():
        layers_dict[name] = {
            "name": lay.name,
            "color_rgb": lay.color_rgb,
            "line_thickness": lay.line_thickness,
            "visible": lay.visible,
            "locked": lay.locked,
        }

    entities_list = []
    for ent in drawing.entities:
        ent_dict = {
            "entity_id": ent.entity_id,
            "layer": ent.layer,
            "visible": ent.visible,
            "_type": type(ent).__name__,
        }
        if isinstance(ent, PointEntity):
            ent_dict.update({"x": ent.x, "y": ent.y, "z": ent.z})
        elif isinstance(ent, LineEntity):
            ent_dict.update({"start": ent.start, "end": ent.end})
        elif isinstance(ent, PolylineEntity):
            ent_dict.update({"vertices": ent.vertices, "is_closed": ent.is_closed})
        elif isinstance(ent, CircleEntity):
            ent_dict.update({"center": ent.center, "radius": ent.radius})
        elif isinstance(ent, ArcEntity):
            ent_dict.update({"center": ent.center, "radius": ent.radius, "start_angle_deg": ent.start_angle_deg, "end_angle_deg": ent.end_angle_deg})
        elif isinstance(ent, TextEntity):
            ent_dict.update({"text": ent.text, "position": ent.position, "height": ent.height, "rotation_deg": ent.rotation_deg})
        entities_list.append(ent_dict)

    project_data = {
        "version": "1.0",
        "active_layer": drawing.active_layer,
        "layers": layers_dict,
        "entities": entities_list,
    }

    with open(path, "w", encoding="utf-8") as f:
        json.dump(project_data, f, indent=4, ensure_ascii=False)


def load_project_json(filepath: str | Path) -> Drawing:
    """Carrega um projeto nativo do VitaCAD a partir de arquivo JSON (.json)."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo de projeto não encontrado: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    drawing = Drawing()
    drawing.layers.clear()

    layers_data = data.get("layers", {})
    for name, ldata in layers_data.items():
        drawing.layers[name] = CadLayerDef(
            name=ldata.get("name", name),
            color_rgb=tuple(ldata.get("color_rgb", (255, 255, 255))),
            line_thickness=float(ldata.get("line_thickness", 1.0)),
            visible=bool(ldata.get("visible", True)),
            locked=bool(ldata.get("locked", False)),
        )

    if "0" not in drawing.layers:
        drawing.add_layer("0", color_rgb=(255, 255, 255))

    drawing.active_layer = data.get("active_layer", "0")

    entity_map = {
        "PointEntity": PointEntity,
        "LineEntity": LineEntity,
        "PolylineEntity": PolylineEntity,
        "CircleEntity": CircleEntity,
        "ArcEntity": ArcEntity,
        "TextEntity": TextEntity,
    }

    for edata in data.get("entities", []):
        etype = edata.pop("_type", "PointEntity")
        cls = entity_map.get(etype)
        if cls:
            if "start" in edata and isinstance(edata["start"], list):
                edata["start"] = tuple(edata["start"])
            if "end" in edata and isinstance(edata["end"], list):
                edata["end"] = tuple(edata["end"])
            if "center" in edata and isinstance(edata["center"], list):
                edata["center"] = tuple(edata["center"])
            if "position" in edata and isinstance(edata["position"], list):
                edata["position"] = tuple(edata["position"])
            if "vertices" in edata and isinstance(edata["vertices"], list):
                edata["vertices"] = [tuple(v) for v in edata["vertices"]]

            valid_fields = {k: v for k, v in edata.items() if k in cls.__dataclass_fields__}
            ent = cls(**valid_fields)
            drawing.add_entity(ent, record_undo=False)

    return drawing


def export_view_to_png(drawing: Drawing, filepath: str | Path, dpi: int = 150) -> None:
    """Exporta a vista atual do desenho CAD para imagem PNG utilizando matplotlib (com importação defensiva)."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError as e:
        raise ImportError("A biblioteca 'matplotlib' é obrigatória para exportação de PNG.") from e

    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(10, 8), dpi=dpi)
    ax.set_aspect("equal")
    ax.set_facecolor("#1e1e1e")
    fig.patch.set_facecolor("#1e1e1e")

    has_geom = False

    for ent in drawing.entities:
        if not ent.visible:
            continue

        if isinstance(ent, PointEntity):
            ax.plot(ent.x, ent.y, marker="o", color="lime", markersize=4)
            has_geom = True

        elif isinstance(ent, LineEntity):
            ax.plot(
                [ent.start[0], ent.end[0]],
                [ent.start[1], ent.end[1]],
                color="cyan",
                linewidth=1.5,
            )
            has_geom = True

        elif isinstance(ent, PolylineEntity) and ent.vertices:
            pts = np.array(ent.vertices)
            if ent.is_closed and not np.array_equal(pts[0], pts[-1]):
                pts = np.vstack([pts, pts[0]])
            ax.plot(pts[:, 0], pts[:, 1], color="red", linewidth=2.0)
            has_geom = True

        elif isinstance(ent, CircleEntity):
            theta = np.linspace(0, 2 * np.pi, 100)
            cx, cy = ent.center[0], ent.center[1]
            r = ent.radius
            ax.plot(cx + r * np.cos(theta), cy + r * np.sin(theta), color="yellow", linewidth=1.5)
            has_geom = True

        elif isinstance(ent, TextEntity):
            ax.text(
                ent.position[0],
                ent.position[1],
                ent.text,
                color="white",
                fontsize=9,
                rotation=ent.rotation_deg,
            )
            has_geom = True

    if not has_geom:
        ax.text(0, 0, "Desenho Vazio", color="gray", fontsize=14, ha="center")
        ax.set_xlim(-10, 10)
        ax.set_ylim(-10, 10)
    else:
        ax.autoscale()

    ax.tick_params(colors="white")
    for spine in ax.spines.values():
        spine.set_edgecolor("#555555")

    plt.grid(True, color="#333333", linestyle="--", linewidth=0.5)
    plt.savefig(path, bbox_inches="tight", facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)
