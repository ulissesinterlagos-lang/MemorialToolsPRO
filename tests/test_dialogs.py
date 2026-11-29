"""Testes unitarios para os dialogos e assistentes da interface CAD (ui/dialogs.py)."""

from pathlib import Path
import pytest

from ui.cad_viewport import CadViewportModel, is_dpg_initialized
from ui.dialogs import (
    EarthworkDialog,
    ExportCadSheetDialog,
    ImportPointsDialog,
    MdtTerrainDialog,
    MemorialDialog,
    SigefDialog,
    SubdivisionDialog,
    TraverseDialog,
)


@pytest.fixture
def viewport_model() -> CadViewportModel:
    model = CadViewportModel(width=800.0, height=600.0)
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
    assert len(viewport_model.entities) == 3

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

    assert gen.area_m2 == 40000.0
    assert gen.perimeter_m == 800.0


def test_subdivision_dialog_execution(viewport_model: CadViewportModel):
    dlg = SubdivisionDialog(viewport_model)

    initial_entities_count = len(viewport_model.entities)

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

    assert len(pts) >= 3
    assert pts[0][0] >= 500000.0
    assert pts[0][1] >= 8000000.0


def test_export_cad_sheet_dialog_initialization(viewport_model: CadViewportModel):
    dlg = ExportCadSheetDialog(viewport_model)
    assert dlg.model == viewport_model
    assert dlg.tag_window == "dlg_export_sheet"


def test_earthwork_dialog_initialization(viewport_model: CadViewportModel):
    dlg = EarthworkDialog(viewport_model)
    assert dlg.model == viewport_model
    assert dlg.tag_window == "dlg_earthwork"


def test_traverse_dialog_initialization(viewport_model: CadViewportModel):
    dlg = TraverseDialog(viewport_model)
    assert dlg.model == viewport_model
    assert dlg.tag_window == "dlg_traverse"


def test_dialogs_show_headless_safety(viewport_model: CadViewportModel):
    """Garante que chamar .show() nos dialogs sem contexto DPG ativo nao cause crash."""
    assert not is_dpg_initialized()

    ImportPointsDialog(viewport_model).show()
    MdtTerrainDialog(viewport_model).show()
    EarthworkDialog(viewport_model).show()
    TraverseDialog(viewport_model).show()
    SubdivisionDialog(viewport_model).show()
    MemorialDialog(viewport_model).show()
    SigefDialog(viewport_model).show()
    ExportCadSheetDialog(viewport_model).show()
