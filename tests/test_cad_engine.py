"""Testes unitarios para o motor de comandos CAD e modelo de dados (core/cad_model.py e core/cad_engine.py)."""

import math
import pytest

from core.cad_model import (
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
)
from core.cad_engine import (
    CadEngine,
    parse_coordinate_string,
)


def test_drawing_add_entity_and_bounding_box():
    """Valida armazenamento e calculo do envelope delimitador no Drawing."""
    dwg = Drawing()
    assert len(dwg.entities) == 0

    dwg.add_entity(PointEntity(entity_id="PT_1", x=10.0, y=20.0))
    dwg.add_entity(LineEntity(entity_id="LN_1", start=(50.0, 60.0, 0.0), end=(100.0, 150.0, 0.0)))

    bb = dwg.get_bounding_box()
    assert bb is not None
    assert bb == (10.0, 20.0, 100.0, 150.0)


def test_drawing_undo_redo_stack():
    """Testa a pilha de Undo/Redo do Drawing com copias profundas de estado."""
    dwg = Drawing()

    # Estado 0: vazio
    assert len(dwg.entities) == 0

    # Estado 1: 1 entidade
    dwg.add_entity(PointEntity(entity_id="P1", x=0.0, y=0.0))
    assert len(dwg.entities) == 1

    # Estado 2: 2 entidades
    dwg.add_entity(PointEntity(entity_id="P2", x=10.0, y=10.0))
    assert len(dwg.entities) == 2

    # Desfaz uma vez (volta para 1 entidade)
    assert dwg.undo() is True
    assert len(dwg.entities) == 1
    assert dwg.entities[0].entity_id == "P1"

    # Desfaz mais uma vez (volta para vazio)
    assert dwg.undo() is True
    assert len(dwg.entities) == 0

    # Tentar desfazer sem histórico retorna False
    assert dwg.undo() is False

    # Refaz (volta para 1 entidade)
    assert dwg.redo() is True
    assert len(dwg.entities) == 1

    # Refaz novamente (volta para 2 entidades)
    assert dwg.redo() is True
    assert len(dwg.entities) == 2


def test_coordinate_parser_formats():
    """Valida interpretacao de todos os formatos de coordenadas CAD."""
    # 1. Absoluta simples
    p_abs = parse_coordinate_string("100,200")
    assert p_abs == (100.0, 200.0, 0.0)

    # 2. Absoluta forcada (#x,y)
    p_abs_forced = parse_coordinate_string("#50.5,-30.2,10")
    assert p_abs_forced == (50.5, -30.2, 10.0)

    # 3. Relativa cartesiana (@dx,dy)
    p_rel = parse_coordinate_string("@15,25", last_point=(100.0, 200.0, 0.0))
    assert p_rel == (115.0, 225.0, 0.0)

    # 4. Relativa polar (@dist<angulo)
    # Distancia 50 com angulo 90 graus a partir de (10, 10) -> (10, 60)
    p_polar = parse_coordinate_string("@50<90", last_point=(10.0, 10.0, 0.0))
    assert p_polar is not None
    assert math.isclose(p_polar[0], 10.0, abs_tol=1e-5)
    assert math.isclose(p_polar[1], 60.0, abs_tol=1e-5)

    # 5. Distancia direta (escalar)
    p_dist = parse_coordinate_string("20.0", last_point=(10.0, 10.0, 0.0), current_direction_rad=0.0)
    assert p_dist is not None
    assert math.isclose(p_dist[0], 30.0, abs_tol=1e-5)
    assert math.isclose(p_dist[1], 10.0, abs_tol=1e-5)


def test_command_line_interactive_and_close():
    """Valida o comando LINE com sequencia, coordenadas relativas e fechamento (C)."""
    engine = CadEngine()

    engine.feed("LINE")
    assert "Especifique o primeiro ponto" in engine.prompt

    engine.feed("0,0")
    assert "Próximo ponto" in engine.prompt

    # Ponto 2: @10,0
    engine.feed("@10,0")
    assert len(engine.drawing.entities) == 1
    seg1 = engine.drawing.entities[0]
    assert isinstance(seg1, LineEntity)
    assert seg1.start == (0.0, 0.0, 0.0)
    assert seg1.end == (10.0, 0.0, 0.0)

    # Ponto 3: @0,10
    engine.feed("@0,10")
    assert len(engine.drawing.entities) == 2

    # Fechar (C)
    engine.feed("C")
    assert len(engine.drawing.entities) == 3
    # Ultimo segmento deve fechar de volta em (0,0)
    seg3 = engine.drawing.entities[2]
    assert isinstance(seg3, LineEntity)
    assert seg3.start == (10.0, 10.0, 0.0)
    assert seg3.end == (0.0, 0.0, 0.0)
    assert engine.active_command is None


def test_command_line_undo_segment():
    """Valida opcao de Desfazer (U) no comando LINE durante o desenho."""
    engine = CadEngine()
    engine.feed("LINE")
    engine.feed("0,0")
    engine.feed("10,0")
    engine.feed("10,10")
    assert len(engine.drawing.entities) == 2

    # Desfaz o ultimo segmento criado
    resp = engine.feed("U")
    assert "Segmento desfeito" in resp
    assert len(engine.drawing.entities) == 1

    # Finaliza com Enter
    engine.feed("")
    assert engine.active_command is None
    assert len(engine.drawing.entities) == 1


def test_command_point():
    """Valida comando POINT."""
    engine = CadEngine()
    engine.feed("POINT")
    engine.feed("123.45,678.90")

    assert len(engine.drawing.entities) == 1
    pt = engine.drawing.entities[0]
    assert isinstance(pt, PointEntity)
    assert math.isclose(pt.x, 123.45)
    assert math.isclose(pt.y, 678.90)


def test_command_polyline_with_close():
    """Valida comando POLYLINE / PLINE criando uma unica entidade com vertices encadeados."""
    engine = CadEngine()
    engine.feed("PL")
    assert "ponto inicial" in engine.prompt

    engine.feed("0,0")
    engine.feed("50,0")
    engine.feed("50,50")
    engine.feed("0,50")
    engine.feed("C")  # Fechar polilinha

    assert len(engine.drawing.entities) == 1
    poly = engine.drawing.entities[0]
    assert isinstance(poly, PolylineEntity)
    assert poly.num_vertices == 4
    assert poly.is_closed is True
    assert math.isclose(poly.length_2d, 200.0)


def test_command_circle_center_radius():
    """Valida CIRCLE com centro e raio."""
    engine = CadEngine()
    engine.feed("C")
    engine.feed("100,100")
    engine.feed("25")

    assert len(engine.drawing.entities) == 1
    circ = engine.drawing.entities[0]
    assert isinstance(circ, CircleEntity)
    assert circ.center == (100.0, 100.0, 0.0)
    assert math.isclose(circ.radius, 25.0)


def test_command_circle_diameter():
    """Valida CIRCLE com opcao Diâmetro (D)."""
    engine = CadEngine()
    engine.feed("CIRCLE")
    engine.feed("0,0")
    engine.feed("D")
    engine.feed("50")

    assert len(engine.drawing.entities) == 1
    circ = engine.drawing.entities[0]
    assert isinstance(circ, CircleEntity)
    assert math.isclose(circ.radius, 25.0)
    assert math.isclose(circ.diameter, 50.0)


def test_command_circle_2p():
    """Valida CIRCLE pelo modo 2P (2 pontos nas extremidades do diametro)."""
    engine = CadEngine()
    engine.feed("C")
    engine.feed("2P")
    engine.feed("0,0")
    engine.feed("100,0")

    assert len(engine.drawing.entities) == 1
    circ = engine.drawing.entities[0]
    assert isinstance(circ, CircleEntity)
    assert math.isclose(circ.center[0], 50.0)
    assert math.isclose(circ.center[1], 0.0)
    assert math.isclose(circ.radius, 50.0)


def test_command_circle_3p():
    """Valida CIRCLE pelo modo 3P (3 pontos na circunferencia)."""
    engine = CadEngine()
    engine.feed("C")
    engine.feed("3P")
    engine.feed("10,0")
    engine.feed("0,10")
    engine.feed("-10,0")

    assert len(engine.drawing.entities) == 1
    circ = engine.drawing.entities[0]
    assert isinstance(circ, CircleEntity)
    # O circulo por (10,0), (0,10) e (-10,0) tem centro em (0,0) e raio 10
    assert math.isclose(circ.center[0], 0.0, abs_tol=1e-4)
    assert math.isclose(circ.center[1], 0.0, abs_tol=1e-4)
    assert math.isclose(circ.radius, 10.0, abs_tol=1e-4)


def test_command_erase_and_undo():
    """Valida comando ERASE e restauracao de entidades apagadas via UNDO."""
    engine = CadEngine()
    engine.feed("POINT")
    engine.feed("10,10")
    engine.feed("POINT")
    engine.feed("20,20")
    assert len(engine.drawing.entities) == 2

    # Apaga a ultima entidade
    engine.feed("ERASE")
    engine.feed("LAST")
    assert len(engine.drawing.entities) == 1

    # Desfaz (UNDO)
    engine.feed("U")
    assert len(engine.drawing.entities) == 2

    # Apaga tudo (ALL)
    engine.feed("ERASE")
    engine.feed("ALL")
    assert len(engine.drawing.entities) == 0

    # Desfaz novamente
    engine.feed("UNDO")
    assert len(engine.drawing.entities) == 2


def test_engine_run_script_automation():
    """Valida metodo engine.run(script) com comandos encadeados por texto."""
    engine = CadEngine()

    # Executa linha com comando LINE completo
    engine.run("LINE 0,0 @100,0 @0,50 C")
    assert len(engine.drawing.entities) == 3

    # Executa CIRCLE
    engine.run("CIRCLE 50,25 15")
    assert len(engine.drawing.entities) == 4

    # Executa POINT
    engine.run("POINT 50,25")
    assert len(engine.drawing.entities) == 5


def test_escape_cancels_active_command():
    """Valida que o comando cancela com ESC sem afetar o desenho."""
    engine = CadEngine()
    engine.feed("LINE")
    assert engine.active_command is not None

    engine.feed("0,0")
    assert engine.active_command is not None

    resp = engine.cancel()
    assert "cancelado" in resp.lower()
    assert engine.active_command is None
    # Nenhum segmento foi finalizado
    assert len(engine.drawing.entities) == 0
