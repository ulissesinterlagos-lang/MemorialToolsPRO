"""Testes unitários para persistência de arquivos CAD (DXF, JSON)."""
import json
from pathlib import Path

import pytest

from core.cad_io import export_view_to_png, load_dxf, load_project, save_dxf, save_project
from core.cad_model import (
    ArcEntity,
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
    TextEntity,
)


@pytest.fixture
def sample_drawing():
    drawing = Drawing()
    drawing.add_entity(PointEntity("P1", "0", x=100.0, y=200.0, z=50.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    return drawing


def test_save_dxf_and_load_dxf(tmp_path, sample_drawing):
    drawing = sample_drawing
    dxf_file = tmp_path / "test.dxf"
    save_dxf(drawing, dxf_file)
    loaded = load_dxf(dxf_file)
    assert len(loaded.entities) == 2
    ids = [e.entity_id for e in loaded.entities]
    assert "PT_1" in ids
    assert any(i.startswith("LINE_") for i in ids)


def test_save_project_and_load_project(tmp_path, sample_drawing):
    drawing = sample_drawing
    proj_file = tmp_path / "proj.json"
    save_project(drawing, proj_file)
    loaded_drawing = load_project(proj_file)
    assert len(loaded_drawing.entities) == 2
    for orig, new in zip(drawing.entities, loaded_drawing.entities):
        assert orig.__dict__ == new.__dict__


def test_save_dxf_roundtrip(tmp_path):
    drawing = Drawing()
    drawing.add_entity(PointEntity("P1", "0", x=0.0, y=0.0, z=0.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 0.0, 0.0)))
    dxf_file = tmp_path / "roundtrip.dxf"
    save_dxf(drawing, dxf_file)
    loaded = load_dxf(dxf_file)
    assert len(loaded.entities) >= 2


def test_dxf_roundtrip_all_entity_types(tmp_path):
    drawing = Drawing()
    drawing.add_layer("PERIMETRO", color_rgb=(255, 0, 0))
    drawing.add_entity(CircleEntity("C1", "PERIMETRO", color=(255, 0, 0), center=(0.0, 0.0, 0.0), radius=5.0))
    drawing.add_entity(LineEntity("L1", "PERIMETRO", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    drawing.add_entity(
        PolylineEntity(
            "PL1",
            "PERIMETRO",
            vertices=[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0)],
            is_closed=True,
        )
    )
    drawing.add_entity(PointEntity("P1", "PERIMETRO", x=1.0, y=2.0, z=3.0))
    drawing.add_entity(ArcEntity("A1", "PERIMETRO", center=(0.0, 0.0, 0.0), radius=5.0, start_angle=0.0, end_angle=90.0))
    drawing.add_entity(TextEntity("T1", "PERIMETRO", text="A-1", position=(5.0, 5.0, 0.0), height=2.5, rotation_deg=0.0))
    dxf_file = tmp_path / "all.dxf"
    save_dxf(drawing, dxf_file)
    loaded = load_dxf(dxf_file)
    assert len(loaded.entities) == 6
    by_type = {}
    for ent in loaded.entities:
        by_type.setdefault(ent.geom_type, []).append(ent)
    assert set(by_type) == {"POINT", "LINE", "POLYLINE", "CIRCLE", "ARC", "TEXT"}
    circle = by_type["CIRCLE"][0]
    assert circle.layer == "PERIMETRO"
    assert circle.color == (255, 0, 0)
    assert circle.center == (0.0, 0.0, 0.0)
    assert circle.radius == 5.0
    line = by_type["LINE"][0]
    assert line.layer == "PERIMETRO"
    assert line.start == (0.0, 0.0, 0.0)
    assert line.end == (10.0, 10.0, 0.0)
    polyline = by_type["POLYLINE"][0]
    assert polyline.layer == "PERIMETRO"
    assert polyline.is_closed is True
    assert len(polyline.vertices) == 3
    assert polyline.vertices[0] == (0.0, 0.0, 0.0)
    assert polyline.vertices[2] == (10.0, 10.0, 0.0)
    arc = by_type["ARC"][0]
    assert arc.layer == "PERIMETRO"
    assert arc.radius == 5.0
    assert arc.start_angle == 0.0
    assert arc.end_angle == 90.0
    text = by_type["TEXT"][0]
    assert text.layer == "PERIMETRO"
    assert text.text == "A-1"
    assert text.position == (5.0, 5.0, 0.0)
    assert text.height == 2.5
    assert text.rotation_deg == 0.0


def test_json_roundtrip_all_entity_types(tmp_path):
    drawing = Drawing()
    drawing.add_entity(PointEntity("P1", "0", x=1.0, y=2.0, z=3.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    drawing.add_entity(CircleEntity("C1", "0", color=(255, 0, 0), center=(0.0, 0.0, 0.0), radius=4.0))
    drawing.add_entity(PolylineEntity("PL1", "0", vertices=[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)], is_closed=False))
    drawing.add_entity(ArcEntity("A1", "0", center=(0.0, 0.0, 0.0), radius=4.0, start_angle=0.0, end_angle=30.0))
    drawing.add_entity(TextEntity("T1", "0", text="VTX-7", position=(2.0, 3.0, 0.0), height=2.0, rotation_deg=30.0))
    proj_file = tmp_path / "proj.json"
    save_project(drawing, proj_file)
    loaded_drawing = load_project(proj_file)
    assert len(loaded_drawing.entities) == 6
    for orig, new in zip(drawing.entities, loaded_drawing.entities):
        assert orig.__dict__ == new.__dict__


def test_load_project_rejects_unknown_entity_type(tmp_path):
    proj_file = tmp_path / "bad.json"
    proj_file.write_text(json.dumps({"entities": [{"_type": "UnknownEntity", "entity_id": "X", "layer": "0", "color": None, "visible": True}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_project(proj_file)


def test_export_view_to_png(tmp_path):
    drawing = Drawing()
    drawing.add_entity(CircleEntity("C1", "0", center=(0.0, 0.0, 0.0), radius=5.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    png_file = tmp_path / "view.png"
    export_view_to_png(drawing, png_file)
    assert png_file.exists()
    assert png_file.stat().st_size > 0
    assert png_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
