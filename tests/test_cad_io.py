"""Testes unitários rigorosos para persistência CAD (core/cad_io.py): DXF, JSON e PNG."""

from pathlib import Path
import pytest

from core.cad_model import Drawing, PointEntity, LineEntity, CircleEntity, PolylineEntity, TextEntity
from core.cad_io import save_dxf, load_dxf, save_project_json, load_project_json, export_view_to_png


def test_dxf_roundtrip(tmp_path: Path):
    """Testa salvamento e carregamento de arquivo DXF preservando entidades e camadas."""
    dwg = Drawing()
    dwg.add_layer("TOPOGRAFIA", color_rgb=(0, 255, 0))
    dwg.set_active_layer("TOPOGRAFIA")

    dwg.add_entity(PointEntity("P1", 100.0, 200.0, 750.0))
    dwg.add_entity(LineEntity("L1", (0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
    dwg.add_entity(CircleEntity("C1", center=(50.0, 50.0, 0.0), radius=15.0))
    dwg.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    dwg.add_entity(TextEntity("T1", text="MARCO 01", position=(100.0, 205.0, 0.0), height=2.5))

    dxf_path = tmp_path / "projeto_teste.dxf"
    save_dxf(dwg, dxf_path)
    assert dxf_path.exists()
    assert dxf_path.stat().st_size > 0

    dwg_loaded = load_dxf(dxf_path)
    assert len(dwg_loaded.layers) >= 2
    assert len(dwg_loaded.entities) == 5

    pts = [e for e in dwg_loaded.entities if isinstance(e, PointEntity)]
    assert len(pts) == 1
    assert math.isclose(pts[0].x, 100.0) and math.isclose(pts[0].y, 200.0)

    lines = [e for e in dwg_loaded.entities if isinstance(e, LineEntity)]
    assert len(lines) == 1
    assert lines[0].end == (10.0, 10.0, 0.0)

    circles = [e for e in dwg_loaded.entities if isinstance(e, CircleEntity)]
    assert len(circles) == 1
    assert circles[0].radius == 15.0

    texts = [e for e in dwg_loaded.entities if isinstance(e, TextEntity)]
    assert len(texts) == 1
    assert texts[0].text == "MARCO 01"


def test_json_project_roundtrip(tmp_path: Path):
    """Testa salvamento e carregamento de projeto nativo JSON (.json)."""
    dwg = Drawing()
    dwg.add_layer("GLEBA", color_rgb=(255, 0, 0))
    dwg.set_active_layer("GLEBA")
    dwg.add_entity(PointEntity("PT_99", 500000.0, 8000000.0, 100.0))

    json_path = tmp_path / "projeto.json"
    save_project_json(dwg, json_path)
    assert json_path.exists()

    dwg_loaded = load_project_json(json_path)
    assert "GLEBA" in dwg_loaded.layers
    assert dwg_loaded.active_layer == "GLEBA"
    assert len(dwg_loaded.entities) == 1
    pt = dwg_loaded.entities[0]
    assert isinstance(pt, PointEntity)
    assert math.isclose(pt.x, 500000.0) and math.isclose(pt.y, 8000000.0)


def test_export_view_to_png(tmp_path: Path):
    """Testa exportação da vista CAD para PNG com tratamento defensivo de matplotlib."""
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", 0.0, 0.0))
    dwg.add_entity(LineEntity("L1", (0.0, 0.0), (100.0, 100.0)))

    png_path = tmp_path / "vista.png"
    try:
        export_view_to_png(dwg, png_path)
        assert png_path.exists()
        assert png_path.stat().st_size > 0
    except ImportError:
        pytest.skip("Matplotlib não disponível no ambiente para teste de exportação PNG.")
