"""Modulos de dialogos tecnicos e assistentes."""
from __future__ import annotations
from typing import Any
from core.importers_points import TopoPoint
from ui.cad_viewport import CadViewportModel

def _get_dpg():
    try:
        import dearpygui.dearpygui as dpg
        return dpg
    except (ImportError, Exception):
        return None

def _safe_get_value(tag: str, default: Any = None) -> Any:
    dpg = _get_dpg()
    if dpg and dpg.does_item_exist(tag):
        return dpg.get_value(tag)
    return default

def _safe_set_value(tag: str, value: Any) -> None:
    dpg = _get_dpg()
    if dpg and dpg.does_item_exist(tag):
        dpg.set_value(tag, value)

class ImportPointsDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model
    def _add_points_to_cad(self, points: Sequence[TopoPoint], layer_name: str = "VERTICES") -> int:
        if layer_name not in self.model.layers: self.model.add_layer(layer_name)
        for p in points: self.model.add_point_entity(p.easting, p.northing, p.elevation, layer_name, p.name)
        return len(points)

class SigefDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model
        self.prop = type('SigefProperty', (), {'nome_imovel': ''})()
        self.vertices = []

class MemorialDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model

class SubdivisionDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model

class MdtTerrainDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model
    def _get_viewport_points(self):
        return [(500000.0, 8000000.0, 750.0), (500200.0, 8000000.0, 752.0), (500200.0, 8000200.0, 756.0)]

class ExportCadSheetDialog:
    def __init__(self, model: CadViewportModel):
        self.model = model
