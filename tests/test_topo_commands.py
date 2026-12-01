"""Testes unitários para comandos topográficos avançados."""

import pytest
from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity

def test_vertices_command_numbering():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("VERTICES")
    resp = engine.feed("M-")
    assert "Vértices numerados" in resp

def test_vertices_command_start_number_configurable():
    from core.cad_model import TextEntity
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", layer="PERIMETRO", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("VERTICES")
    engine.active_command.start_number = 5
    resp = engine.feed("M-")
    assert "Vértices numerados" in resp
    texts = [e for e in engine.drawing.entities if isinstance(e, TextEntity)]
    assert texts[0].text == "M-05"
    assert texts[2].text == "M-07"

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


def test_pontuar_command():
    from core.cad_model import TextEntity
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("PONTUAR")
    resp = engine.feed("M-")
    assert "Vértices numerados" in resp
    texts = [e for e in engine.drawing.entities if isinstance(e, TextEntity)]
    assert texts[0].text == "M-01"
    assert texts[2].text == "M-03"


def test_texto_pontos_command():
    from core.cad_model import TextEntity
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("TEXTOPONTOS")
    resp = engine.feed("coord")
    assert "Textos criados" in resp
    texts = [e for e in engine.drawing.entities if isinstance(e, TextEntity)]
    assert texts[0].text == "0.000 , 0.000"


def test_autoline_command():
    from core.cad_model import LineEntity, TextEntity
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", layer="VERTICES", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    for i, v in enumerate([(0, 0, 0), (10, 0, 0), (10, 10, 0)]):
        engine.drawing.add_entity(TextEntity(f"T{i}", "VERTICES", text=f"M-{i + 1:02d}", position=(v[0], v[1], v[2]), height=2.0))
    resp = engine.feed("AUTOLINHA")
    resp = engine.feed("M-")
    assert "Auto-linha criada" in resp
    assert any(isinstance(e, PolylineEntity) for e in engine.drawing.entities)


def test_regiao_command():
    from core.cad_model import LineEntity
    engine = CadEngine()
    engine.drawing.add_entity(LineEntity("L1", "PERIMETRO", start=(0, 0, 0), end=(10, 0, 0)))
    engine.drawing.add_entity(LineEntity("L2", "PERIMETRO", start=(10, 0, 0), end=(10, 10, 0)))
    engine.feed("REGIAO")
    resp = engine.feed("")
    assert "Contorno criado" in resp
    assert any(isinstance(e, PolylineEntity) for e in engine.drawing.entities)


def test_inversor_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("INSVERT")
    resp = engine.feed("")
    assert "Polilinha invertida" in resp
    poly = [e for e in engine.drawing.entities if isinstance(e, PolylineEntity)][0]
    assert poly.vertices[0] == (10, 10, 0)


def test_quebvert_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("QUEBVERT")
    resp = engine.feed("1")
    assert "Polilinha quebrada" in resp
    poly = [e for e in engine.drawing.entities if isinstance(e, PolylineEntity)][0]
    assert len(poly.vertices) == 4


def test_remvert_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("REMVERT")
    resp = engine.feed("0")
    assert "Vertice removido" in resp
    poly = [e for e in engine.drawing.entities if isinstance(e, PolylineEntity)][0]
    assert len(poly.vertices) == 2


def test_remseg_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    resp = engine.feed("REMSEG")
    resp = engine.feed("0")
    assert "Segmento removido" in resp


def test_juntar_command():
    from core.cad_model import LineEntity
    engine = CadEngine()
    engine.drawing.add_entity(LineEntity("L1", "PERIMETRO", start=(0, 0, 0), end=(10, 0, 0)))
    engine.drawing.add_entity(LineEntity("L2", "PERIMETRO", start=(10, 0, 0), end=(10, 10, 0)))
    engine.feed("JUNTAR")
    resp = engine.feed("")
    assert "Linhas juntadas" in resp
    assert any(isinstance(e, PolylineEntity) for e in engine.drawing.entities)


def test_vertdup_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (0, 0, 0), (10, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=False))
    engine.feed("VERTDUP")
    resp = engine.feed("")
    assert "Vértices duplicados removidos" in resp
    poly = [e for e in engine.drawing.entities if isinstance(e, PolylineEntity)][0]
    assert len(poly.vertices) == 3
