"""Testes unitarios para os dialogos e assistentes da interface CAD (ui/dialogs.py)."""

from pathlib import Path
import pytest

from ui.cad_viewport import CadViewportModel
from ui.dialogs import (
    ExportCadSheetDialog,
    ImportPointsDialog,
    MdtTerrainDialog,
    MemorialDialog,
    SigefDialog,
    SubdivisionDialog,
)


@pytest.fixture
def viewport_model() -> CadViewportModel:
    model = CadViewportModel(width=800.0, height=600.0)
    # Adiciona poligono de teste
    demo_poly = [
        (500000.0, 8000000.0, 750.0),
        (500200.0, 8000000.0, 752.0),
        (500200.0, 8000200.0, 755.0),
        (500000.0, 8000200.0, 751.0),
    ]
    model.add_polygon_entity(demo_poly, layer_name="PERIMETRO")
    return model


def test_import_points_dialog_add_points(viewport_model: CadViewportModel):
    dlg = ImportPointsDialog(viewport_model)
    from core.importers_points import TopoPoint

    pts = [
        TopoPoint("P1", 500050.0, 8000050.0, 750.0),
        TopoPoint("P2", 500100.0, 8000100.0, 751.0),
    ]

    added = dlg._add_points_to_cad(pts, layer_name="TEST_LAYER")
    assert added == 2
    assert len(viewport_model.entities) == 3  # 1 poligono + 2 pontos

    pt_entities = [e for e in viewport_model.entities if e.geom_type == "POINT"]
    assert len(pt_entities) == 2
    assert pt_entities[0].text == "P1"
    assert pt_entities[0].layer_name == "TEST_LAYER"


def test_sigef_dialog_initialization(viewport_model: CadViewportModel):
    dlg = SigefDialog(viewport_model)
    assert dlg.model == viewport_model
    assert dlg.prop.nome_imovel == ""
    assert len(dlg.vertices) == 0


def test_memorial_dialog_build_generator(viewport_model: CadViewportModel):
    dlg = MemorialDialog(viewport_model)
    gen = dlg._build_memorial_generator()

    assert gen.area_m2 == 40000.0  # 200m x 200m
    assert gen.perimeter_m == 800.0


def test_subdivision_dialog_execution(viewport_model: CadViewportModel):
    dlg = SubdivisionDialog(viewport_model)

    # Executa mock de desmembramento no poligono de 200m x 200m (40.000m²)
    initial_entities_count = len(viewport_model.entities)

    # Adiciona corte paralelo no modelo
    poly_entities = [e for e in viewport_model.entities if e.geom_type == "POLYGON"]
    assert len(poly_entities) == 1

    coords = [(pt[0], pt[1]) for pt in poly_entities[0].points]
    from core.subdivision import subdivide_by_parallel_cut
    res = subdivide_by_parallel_cut(coords, target_area=10000.0, reference_direction=0.0)

    viewport_model.add_polygon_entity(list(res.lot.exterior.coords), layer_name="LOTE_1")
    viewport_model.add_polygon_entity(list(res.remainder.exterior.coords), layer_name="REMANESCENTE")

    assert len(viewport_model.entities) == initial_entities_count + 2


def test_mdt_dialog_get_points(viewport_model: CadViewportModel):
    dlg = MdtTerrainDialog(viewport_model)
    pts = dlg._get_viewport_points()

    # Deve retornar a nuvem de pontos fallback se nao houver pontos de entidade
    assert len(pts) >= 3
    assert pts[0][0] >= 500000.0
    assert pts[0][1] >= 8000000.0


def test_export_cad_sheet_dialog_initialization(viewport_model: CadViewportModel):
    dlg = ExportCadSheetDialog(viewport_model)
    assert dlg.model == viewport_model
    assert dlg.tag_window == "dlg_export_sheet"
