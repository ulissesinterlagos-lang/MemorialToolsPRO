"""Testes unitários para comandos topográficos avançados (VERTICES, DISTAZ, AREA, POLIGONAL)."""

import pytest
from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity


def test_vertices_command_numbering():
    """Valida o comando VERTICES na numeração de vértices de polilinha."""
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    
    resp = engine.feed("VERTICES M- 01")
    assert "vertices numerados" in resp.lower() or "vert" in resp.lower()

    texts = [e for e in engine.drawing.entities if e.entity_id.startswith("TXT")]
    assert len(texts) == 3
    assert texts[0].text == "M-01"
    assert texts[1].text == "M-02"
    assert texts[2].text == "M-03"
    assert texts[0].layer == "VERTICES"


def test_distaz_command():
    """Valida o comando DISTAZ entre dois pontos."""
    engine = CadEngine()
    engine.feed("DISTAZ")
    engine.feed("0,0")
    resp = engine.feed("100,100")

    assert "Distância:" in resp
    assert "Azimute:" in resp
    assert "Rumo:" in resp
    assert "141.421" in resp or "141.42" in resp


def test_area_command():
    """Valida o comando AREA por pontos e por polilinha."""
    engine = CadEngine()
    engine.feed("AREA")
    engine.feed("0,0")
    engine.feed("100,0")
    engine.feed("100,100")
    engine.feed("0,100")
    resp = engine.feed("")

    assert "10,000.00 m²" in resp or "10000" in resp
    assert "400.00 m" in resp or "400" in resp


def test_poligonal_command():
    """Valida o comando POLIGONAL na criação automática de polígonos."""
    engine = CadEngine()
    engine.feed("POLIGONAL")
    engine.feed("500000,8000000")
    engine.feed("500100,8000000")
    engine.feed("500100,8000100")
    engine.feed("500000,8000100")
    resp = engine.feed("")

    assert "Poligonal fechada criada" in resp
    polys = [e for e in engine.drawing.entities if isinstance(e, PolylineEntity)]
    assert len(polys) == 1
    assert polys[0].is_closed is True
    assert polys[0].layer == "PERIMETRO"
