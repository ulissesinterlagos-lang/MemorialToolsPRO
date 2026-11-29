"""Testes unitários para os diálogos e assistentes da interface CAD."""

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
    # Apenas os 2 pontos adicionados
    pt_entities = [e for e in viewport_model.entities if e.geom_type == "POINT"]
    assert len(pt_entities) == 2
