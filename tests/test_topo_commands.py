"""Testes unitários para comandos topográficos avançados."""

import pytest
from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity

def test_vertices_command_numbering():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("VERTICES")
    engine.feed("M-")
    assert "Vértices numerados" in resp

def test_distaz_command():
    engine = CadEngine()
    engine.feed("DISTAZ")
    engine.feed("0,0")
    resp = engine.feed("100,100")
    assert "Dist:" in resp

def test_area_command():
    engine = CadEngine()
    engine.feed("AREA")
    engine.feed("0,0")
    engine.feed("100,0")
    engine.feed("100,100")
    engine.feed("0,100")
    resp = engine.feed("")
    assert "Área:" in resp

def test_poligonal_command():
    engine = CadEngine()
    engine.feed("POLIGONAL")
    engine.feed("500000,8000000")
    engine.feed("500100,8000000")
    engine.feed("500100,8000100")
    engine.feed("500000,8000100")
    resp = engine.feed("")
    assert "Poligonal criada" in resp
