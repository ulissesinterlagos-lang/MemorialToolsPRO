"""Testes unitários para o motor de edição CAD."""

import pytest
from core.cad_model import Drawing, PointEntity, LineEntity
from core.cad_edit import move_entities, copy_entities

def test_move_entities():
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", 0.0, 0.0, 0.0))
    move_entities(dwg, ["P1"], 10.0, 5.0)
    p = dwg.get_entity_by_id("P1")
    assert p.x == 10.0 and p.y == 5.0

def test_copy_entities():
    dwg = Drawing()
    dwg.add_entity(PointEntity("P1", 0.0, 0.0, 0.0))
    new_ids = copy_entities(dwg, ["P1"], 5.0, 5.0)
    assert len(dwg.entities) == 2
    p_copy = dwg.get_entity_by_id(new_ids[0])
    assert p_copy.x == 5.0 and p_copy.y == 5.0
