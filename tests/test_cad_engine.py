"""Testes unitarios para o motor de comandos CAD."""

import math
import pytest
from core.cad_model import Drawing, LineEntity, PointEntity, PolylineEntity, CircleEntity
from core.cad_engine import CadEngine

def test_command_circle_2p():
    engine = CadEngine()
    engine.feed("CIRCLE")
    engine.feed("2P")
    engine.feed("0,0")
    engine.feed("100,0")
    assert len(engine.drawing.entities) == 1

def test_command_circle_3p():
    engine = CadEngine()
    engine.feed("CIRCLE")
    engine.feed("3P")
    engine.feed("10,0")
    engine.feed("0,10")
    engine.feed("-10,0")
    assert len(engine.drawing.entities) == 1

def test_command_erase_and_undo():
    engine = CadEngine()
    engine.feed("POINT")
    engine.feed("10,10")
    engine.feed("ERASE")
    engine.feed("LAST")
    assert len(engine.drawing.entities) == 0

def test_circle_radius_from_click_coordinate_no_error():
    """TASK-24: clique no canvas (coordenada 'x,y,z') para definir raio de circulo nao deve gerar ValueError."""
    engine = CadEngine()
    engine.feed("CIRCLE")
    engine.feed("0,0")       # centro
    engine.feed("30,86,0")   # ponto/clique -> raio derivado
    assert len(engine.drawing.entities) == 1
    circ = engine.drawing.entities[0]
    assert math.isclose(circ.radius, math.hypot(30.0, 86.0), abs_tol=1e-5)

def test_arc_radius_from_click_coordinate_no_error():
    """TASK-24: clique no canvas (coordenada) para raio de arco nao deve gerar ValueError."""
    engine = CadEngine()
    engine.feed("ARC")
    engine.feed("C")         # modo CENTER
    engine.feed("0,0")       # centro
    cmd = engine.active_command
    cmd.feed("30,86,0")     # raio via clique/coordenada
    assert math.isclose(cmd.radius, math.hypot(30.0, 86.0), abs_tol=1e-5)

def test_polygon_radius_from_click_coordinate_no_error():
    """TASK-24: clique no canvas (coordenada) para raio de poligono nao deve gerar ValueError."""
    engine = CadEngine()
    engine.feed("POLYGON")
    engine.feed("4")         # numero de lados
    engine.feed("0,0")       # centro
    engine.feed("30,86,0")   # raio via clique/coordenada
    assert len(engine.drawing.entities) == 1

def test_ellipse_radius_from_click_coordinate_no_error():
    """TASK-24: cliques no canvas (coordenadas) para elipse nao devem gerar ValueError nem travar."""
    engine = CadEngine()
    engine.feed("ELLIPSE")
    engine.feed("0,0")       # centro
    engine.feed("30,86,0")   # raio X via clique/coordenada
    engine.feed("20,40,0")   # raio Y via clique/coordenada
    assert len(engine.drawing.entities) == 1
