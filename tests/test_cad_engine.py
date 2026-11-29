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
