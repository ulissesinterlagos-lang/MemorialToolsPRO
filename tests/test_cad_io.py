"""Testes unitários para persistência de arquivos CAD (DXF, JSON)."""
import json
from pathlib import Path
import tempfile
import pytest

from core.cad_model import Drawing, PointEntity, LineEntity
from core.cad_io import save_dxf, load_dxf, save_project, load_project


@pytest.fixture
def sample_drawing():
    drawing = Drawing()
    drawing.add_entity(PointEntity("P1", "0", 100.0, 200.0, 50.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 10.0, 0.0)))
    return drawing


def test_save_dxf_and_load_dxf(tmp_path):
    drawing = sample_drawing()
    dxf_file = tmp_path / "test.dxf"
    save_dxf(drawing, dxf_file)
    loaded = load_dxf(dxf_file)
    assert len(loaded.entities) == 2
    ids = [e.entity_id for e in loaded.entities]
    assert "PT" in ids
    assert "LINE" in ids


def test_save_project_and_load_project(tmp_path):
    drawing = sample_drawing()
    proj_file = tmp_path / "proj.json"
    save_project(drawing, proj_file)
    loaded_drawing = load_project(proj_file)
    assert len(loaded_drawing.entities) == 2
    for orig, new in zip(drawing.entities, loaded_drawing.entities):
        assert orig.__dict__ == new.__dict__


def test_save_dxf_roundtrip(tmp_path):
    drawing = Drawing()
    drawing.add_entity(PointEntity("P1", "0", 0.0, 0.0, 0.0))
    drawing.add_entity(LineEntity("L1", "0", start=(0.0, 0.0, 0.0), end=(10.0, 0.0, 0.0)))
    dxf_file = tmp_path / "roundtrip.dxf"
    save_dxf(drawing, dxf_file)
    loaded = load_dxf(dxf_file)
    assert len(loaded.entities) >= 2


if __name__ == "__main__":
    pass
