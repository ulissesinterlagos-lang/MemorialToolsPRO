"""Testes unitários para comandos de fluxo GeoINCRA/SIGEF e divisão de áreas (TASK-22)."""

from pathlib import Path

from core.cad_engine import CadEngine
from core.cad_model import PolylineEntity


def _add_square(engine) -> None:
    engine.drawing.add_entity(
        PolylineEntity(
            "PL_SIGEF",
            layer="PERIMETRO",
            vertices=[
                (500000.0, 8000000.0, 100.0),
                (500100.0, 8000000.0, 100.0),
                (500100.0, 8000100.0, 100.0),
                (500000.0, 8000100.0, 100.0),
            ],
            is_closed=True,
        )
    )


def test_crIarsigef_command_creates_ods(tmp_path: Path):
    engine = CadEngine()
    _add_square(engine)
    ods_path = tmp_path / "sigef.ods"
    resp = engine.feed("CRIARSIGEF")
    resp = engine.feed(str(ods_path))
    assert "SIGEF" in resp
    assert ods_path.exists()
    assert ods_path.stat().st_size > 0


def test_csvsigef_command_creates_csv(tmp_path: Path):
    engine = CadEngine()
    _add_square(engine)
    csv_path = tmp_path / "vertices_sigef.csv"
    resp = engine.feed("CSVSIGEF")
    resp = engine.feed(str(csv_path))
    assert "CSVSIGEF" in resp
    assert csv_path.exists()
    content = csv_path.read_text(encoding="utf-8")
    assert content.startswith("codigo,easting,northing,altitude_m")
    assert "ABC-P-0001" in content


def test_sigmas_command_applies_rms():
    engine = CadEngine()
    _add_square(engine)
    resp = engine.feed("SIGMAS")
    resp = engine.feed("1.5")
    assert "SIGMAS" in resp
    assert "Validacoes" in resp


def test_compcoord_command():
    engine = CadEngine()
    resp = engine.feed("COMPCOORD")
    resp = engine.feed("500000,8000000,0")
    resp = engine.feed("501000,8000000,0")
    assert "Comp:" in resp
    assert "1000.000" in resp


def test_areasgl_command():
    engine = CadEngine()
    _add_square(engine)
    resp = engine.feed("AREASGL")
    resp = engine.feed("")
    assert "Areasgl:" in resp
    assert "m2" in resp


def test_divisao_n_lots_command():
    engine = CadEngine()
    _add_square(engine)
    resp = engine.feed("DIVISAO")
    resp = engine.feed("N 2")
    assert "Divisao" in resp


def test_divisao_area_command():
    engine = CadEngine()
    _add_square(engine)
    resp = engine.feed("DIVISAO")
    resp = engine.feed("AREA 5000")
    assert "Divisao" in resp
    assert "5000.00" in resp


def test_divisao_proporcao_command():
    engine = CadEngine()
    _add_square(engine)
    resp = engine.feed("DIVISAO")
    resp = engine.feed("PRO 0.5")
    assert "Divisao" in resp


def test_converter_command():
    engine = CadEngine()
    resp = engine.feed("CONVERTER")
    resp = engine.feed("535000,8000000 UTM SIRGAS")
    assert "Converter" in resp
    assert "SIRGAS" in resp
    resp = engine.feed("CONVERTER")
    resp = engine.feed("500000,8000000 UTM UTM")
    assert "ja esta em UTM" in resp


def test_lermem_command_rebuilds_polyline():
    engine = CadEngine()
    memorial_text = (
        "MEMORIAL DESCRITIVO\n"
        "INICIO-SE A DESCRICAO ESTE PERIMETRO NO VERTICE ABC-M-0001, DE COORDENADAS "
        "PLANAS UTM N 800,00 m e E 500,00 m com altitude de 10,00 m.\n"
        "DO VERTICE ABC-M-0002, SEGUIR CON FRONTERIA COM O CONFRONTE, COM AZIMUTE DE 90,00 "
        "E DISTANCIA DE 100,00 M, ATE O VERTICE ABC-M-0003, DE COORDENADAS PLANAS UTM N 700,00 m e E 600,00 m.\n"
    )
    resp = engine.feed("LERMEMO")
    resp = engine.feed(memorial_text)
    assert "Memorial" in resp
    assert any(isinstance(e, PolylineEntity) for e in engine.drawing.entities)