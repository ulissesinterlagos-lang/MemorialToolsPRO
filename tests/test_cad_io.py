import pytest
from core.cad_model import Drawing, PointEntity
from core.cad_io import save_dxf, save_project_json
from pathlib import Path

def test_io_roundtrip(tmp_path: Path):
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", 10.0, 20.0, 0.0))
    
    dxf_path = tmp_path / "test.dxf"
    save_dxf(dwg, dxf_path)
    assert dxf_path.exists()
    
    json_path = tmp_path / "test.json"
    save_project_json(dwg, json_path)
    assert json_path.exists()
