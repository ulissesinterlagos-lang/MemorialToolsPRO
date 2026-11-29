"""Motor de persistência e exportação CAD (DXF, JSON, PNG)."""

from __future__ import annotations

import json
import ezdxf
from pathlib import Path
from typing import Any
from core.cad_model import (
    Drawing, CadEntity, PointEntity, LineEntity, 
    PolylineEntity, CircleEntity, TextEntity, CadLayerDef
)

def save_dxf(drawing: Drawing, filepath: str | Path) -> None:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    
    for layer_name, lay in drawing.layers.items():
        if layer_name not in doc.layers:
            doc.layers.add(name=layer_name, color=lay.color_rgb[0] // 255 * 7) # Simplificação de cor
            
    for ent in drawing.entities:
        if isinstance(ent, PointEntity):
            msp.add_point((ent.x, ent.y, ent.z), dxfattribs={"layer": ent.layer})
        elif isinstance(ent, LineEntity):
            msp.add_line(ent.start, ent.end, dxfattribs={"layer": ent.layer})
        elif isinstance(ent, PolylineEntity):
            msp.add_lwpolyline(ent.vertices, close=ent.is_closed, dxfattribs={"layer": ent.layer})
        elif isinstance(ent, CircleEntity):
            msp.add_circle(ent.center, radius=ent.radius, dxfattribs={"layer": ent.layer})
        elif isinstance(ent, TextEntity):
            msp.add_text(ent.text, dxfattribs={"layer": ent.layer}).set_placement(ent.position)
            
    doc.saveas(str(filepath))

def save_project_json(drawing: Drawing, filepath: str | Path) -> None:
    data = {
        "layers": {name: {"color": lay.color_rgb, "thickness": lay.line_thickness} for name, lay in drawing.layers.items()},
        "entities": []
    }
    for ent in drawing.entities:
        ent_dict = ent.__dict__.copy()
        ent_dict["type"] = type(ent).__name__
        data["entities"].append(ent_dict)
    
    with open(filepath, 'w') as f:
        json.dump(data, f, indent=4)

def export_view_to_png(drawing: Drawing, filepath: str | Path) -> None:
    """Exporta a vista para PNG usando matplotlib."""
    try:
        import matplotlib.pyplot as plt
        import numpy as np
        fig, ax = plt.subplots()
        for ent in drawing.entities:
            if isinstance(ent, LineEntity):
                ax.plot([ent.start[0], ent.end[0]], [ent.start[1], ent.end[1]])
            elif isinstance(ent, PolylineEntity):
                pts = np.array(ent.vertices)
                ax.plot(pts[:, 0], pts[:, 1])
        ax.set_aspect('equal')
        plt.savefig(filepath)
        plt.close()
    except ImportError:
        pass
