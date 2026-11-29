"""Testes unitários para persistência CAD."""

from pathlib import Path
from core.cad_model import Drawing, PointEntity, LineEntity
from core.cad_io import save_dxf, load_dxf, save_project_json, load_project_json

def test_dxf_roundtrip(tmp_path: Path):
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", "0", 100.0, 200.0, 0.0))
    dwg.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    dxf_path = tmp_path / "test.dxf"
    save_dxf(dwg, dxf_path)
    dwg_loaded = load_dxf(dxf_path)
    assert len(dwg_loaded.entities) == 2

def test_json_roundtrip(tmp_path: Path):
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", "0", 50.0, 50.0, 0.0))
    json_path = tmp_path / "test.json"
    save_project_json(dwg, json_path)
    dwg_loaded = load_project_json(json_path)
    assert len(dwg_loaded.entities) == 1
    assert dwg_loaded.entities[0].x == 50.0
