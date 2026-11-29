import pytest
from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity

def test_vertices_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0,0,0), (10,0,0)]))
    engine.feed("VERTICES M- 01")
    
    texts = [e for e in engine.drawing.entities if e.entity_id.startswith("TXT")]
    assert len(texts) == 2
    assert texts[0].text == "M-01"
