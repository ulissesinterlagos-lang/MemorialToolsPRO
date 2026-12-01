"""Testes unitários para comandos de medicao, cotacao, roteiro e memorial (TASK-21)."""

import pytest

from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity


def test_compr_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=False))
    engine.feed("COMPR")
    resp = engine.feed("")
    assert "Compr:" in resp


def test_dist_command():
    engine = CadEngine()
    engine.feed("DIST")
    engine.feed("0,0")
    resp = engine.feed("100,0")
    assert "Dist:" in resp


def test_coord_command():
    engine = CadEngine()
    engine.feed("COORD")
    resp = engine.feed("5,7")
    assert "Coord:" in resp


def test_ang_command():
    engine = CadEngine()
    engine.feed("ANG")
    engine.feed("0,0")
    engine.feed("100,0")
    engine.feed("100,100")
    resp = engine.feed("200,100")
    assert "Ang:" in resp


def test_cotar_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("COTAR")
    resp = engine.feed("0")
    assert "Cot:" in resp


def test_roteiro_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("ROTEIRO")
    resp = engine.feed("")
    assert "Roteiro:" in resp


def test_memorial_command():
    engine = CadEngine()
    engine.drawing.add_entity(PolylineEntity("PL1", vertices=[(0, 0, 0), (10, 0, 0), (10, 10, 0)], is_closed=True))
    engine.feed("MEMORIAL")
    resp = engine.feed("")
    assert "Memorial gerado" in resp
