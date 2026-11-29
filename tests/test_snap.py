"""Testes unitários para o motor de Snap."""

import pytest
from core.cad_model import PointEntity, LineEntity
from core.snap import get_snaps

def test_snap_node():
    # PointEntity no core/cad_model usa x, y, z como atributos, não tupla
    pts = [PointEntity(entity_id="P1", x=10.0, y=10.0, z=0.0)]
    snaps = get_snaps((10.1, 10.1), pts, tolerance=0.5)
    assert len(snaps) == 1
    assert snaps[0].snap_type == "NODE"
    assert snaps[0].entity_id == "P1"

def test_snap_endpoint():
    lines = [LineEntity(entity_id="L1", start=(0.0, 0.0, 0.0), end=(10.0, 0.0, 0.0))]
    snaps = get_snaps((0.1, 0.1), lines, tolerance=0.5)
    assert any(s.snap_type == "ENDPOINT" for s in snaps)
