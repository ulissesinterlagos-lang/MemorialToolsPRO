"""Módulo da Viewport CAD 2D interativa."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from core.cad_engine import CadEngine
from core.cad_model import (
    CadEntity,
    CadLayerDef,
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
    TextEntity,
)
from core.snap import get_snaps

_dpg_initialized: bool = False

def set_dpg_initialized(val: bool = True) -> None:
    global _dpg_initialized
    _dpg_initialized = bool(val)

def is_dpg_initialized() -> bool:
    return _dpg_initialized

def _get_dpg():
    if not _dpg_initialized: return None
    try:
        import dearpygui.dearpygui as dpg
        return dpg
    except Exception: return None

class CadTool(str, Enum):
    SELECT = "SELECT"
    PAN = "PAN"
    RULER_DISTANCE_AZIMUTH = "RULER_DISTANCE_AZIMUTH"
    RULER_AREA = "RULER_AREA"

class SnapMode(str, Enum):
    NONE = "NONE"
    VERTEX = "VERTEX"
    ENDPOINT = "ENDPOINT"
    MIDPOINT = "MIDPOINT"
    CENTER = "CENTER"
    NODE = "NODE"
    NEAREST = "NEAREST"

@dataclass
class SnapResult:
    active: bool = False
    snap_type: str = "NONE"
    world_pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    screen_pos: tuple[float, float] = (0.0, 0.0)
    distance_px: float = float("inf")
    entity_id: str | None = None

class ViewportCamera:
    def __init__(self, center_world_x=0.0, center_world_y=0.0, pixels_per_meter=2.0, viewport_width=800.0, viewport_height=600.0):
        self.center_x, self.center_y = float(center_world_x), float(center_world_y)
        self.scale = float(pixels_per_meter)
        self.width, self.height = max(10.0, float(viewport_width)), max(10.0, float(viewport_height))
        self.min_scale, self.max_scale = 1e-5, 1e5

    def world_to_screen(self, wx, wy):
        sx = (self.width * 0.5) + (wx - self.center_x) * self.scale
        sy = (self.height * 0.5) - (wy - self.center_y) * self.scale
        return sx, sy

    def screen_to_world(self, sx, sy):
        wx = self.center_x + (sx - self.width * 0.5) / self.scale
        wy = self.center_y - (sy - self.height * 0.5) / self.scale
        return wx, wy

    def pan_screen_delta(self, dsx, dsy):
        self.center_x -= dsx / self.scale
        self.center_y -= -dsy / self.scale

    def zoom_at_screen_pos(self, sx, sy, zoom_factor):
        fixed_wx, fixed_wy = self.screen_to_world(sx, sy)
        self.scale = max(self.min_scale, min(self.max_scale, self.scale * zoom_factor))
        self.center_x = fixed_wx - (sx - self.width * 0.5) / self.scale
        self.center_y = fixed_wy + (sy - self.height * 0.5) / self.scale

    def zoom_extents(self, min_x, min_y, max_x, max_y, margin_factor=0.90):
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        self.center_x, self.center_y = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5
        self.scale = max(self.min_scale, min(self.max_scale, min((self.width * margin_factor) / span_x, (self.height * margin_factor) / span_y)))

    def get_visible_world_bounds(self, margin_px=20.0):
        w_min_x, w_max_y = self.screen_to_world(-margin_px, -margin_px)
        w_max_x, w_min_y = self.screen_to_world(self.width + margin_px, self.height + margin_px)
        return min(w_min_x, w_max_x), min(w_min_y, w_max_y), max(w_min_x, w_max_x), max(w_min_y, w_max_y)

class CadViewportModel:
    def __init__(self, engine: CadEngine | None = None, width=800.0, height=600.0, snap_tolerance_px=12.0):
        self.engine = engine or CadEngine()
        self.camera = ViewportCamera(viewport_width=width, viewport_height=height)
        self.snap_tolerance_px = float(snap_tolerance_px)
        self.active_tool = CadTool.SELECT
        self.ortho_enabled = self.grid_snap_enabled = self.polar_enabled = False
        self.grid_size = 10.0
        self.enabled_snaps = {SnapMode.VERTEX, SnapMode.ENDPOINT, SnapMode.MIDPOINT, SnapMode.CENTER, SnapMode.NODE}
        self.active_ruler_points: list[tuple[float, float]] = []
        self.current_snap = SnapResult()
        self.cursor_world_pos: tuple[float, float] = (0.0, 0.0)
        self._setup_default_layers()

    @property
    def drawing(self) -> Drawing: return self.engine.drawing
    @property
    def entities(self) -> list[CadEntity]: return self.drawing.entities

    def _setup_default_layers(self):
        for name, col in [("PERIMETRO", (255, 50, 50)), ("VERTICES", (50, 255, 50)), ("COTAS", (0, 220, 255))]:
            self.drawing.add_layer(name, color_rgb=col)

    def add_point_entity(self, x, y, z=0.0, layer_name="VERTICES", name=""):
        pt = PointEntity(self.drawing.generate_id("PT"), layer=layer_name, x=x, y=y, z=z)
        self.drawing.add_entity(pt, record_undo=False)
        return pt

    def add_line_entity(self, p1, p2, layer_name="0"):
        line = LineEntity(self.drawing.generate_id("LINE"), layer=layer_name, start=(p1[0], p1[1], 0), end=(p2[0], p2[1], 0))
        self.drawing.add_entity(line, record_undo=False)
        return line

    def add_polygon_entity(self, vertices, layer_name="PERIMETRO"):
        poly = PolylineEntity(self.drawing.generate_id("POLY"), layer=layer_name, vertices=[(p[0], p[1], 0) for p in vertices], is_closed=True)
        self.drawing.add_entity(poly, record_undo=False)
        return poly

    def zoom_extents(self, margin_factor=0.90) -> bool:
        bbox = self.drawing.get_bounding_box()
        if not bbox:
            self.camera.center_x = self.camera.center_y = 0.0
            self.camera.scale = 2.0
            return False
        self.camera.zoom_extents(bbox[0], bbox[1], bbox[2], bbox[3], margin_factor)
        return True

    def compute_snap(self, cursor_screen_x, cursor_screen_y) -> SnapResult:
        c_wx, c_wy = self.camera.screen_to_world(cursor_screen_x, cursor_screen_y)
        tol_world = self.snap_tolerance_px / self.camera.scale
        candidates = get_snaps((c_wx, c_wy), self.drawing.entities, tolerance=tol_world, layers_dict=self.drawing.layers)
        for cand in candidates:
            sx, sy = self.camera.world_to_screen(cand.x, cand.y)
            if math.hypot(sx - cursor_screen_x, sy - cursor_screen_y) <= self.snap_tolerance_px:
                self.current_snap = SnapResult(True, cand.snap_type, (cand.x, cand.y, cand.z), (sx, sy), 0.0, cand.entity_id)
                return self.current_snap
        self.current_snap = SnapResult()
        return self.current_snap

    def select_entity_at(self, world_x, world_y, tolerance_px=10.0) -> CadEntity | None:
        tol_world = tolerance_px / self.camera.scale
        for e in self.drawing.entities:
            bb = e.get_bounding_box()
            if bb and math.hypot((bb[0]+bb[2])*0.5 - world_x, (bb[1]+bb[3])*0.5 - world_y) <= tol_world:
                self.engine.selected_entity_ids = {e.entity_id}
                return e
        return None

    def get_ruler_measurement(self, current_world_pos) -> dict:
        return {"mode": self.active_tool.value, "has_measurement": False}

class DearPyGuiCadViewport:
    def __init__(self, model: CadViewportModel):
        self.model = model
        self.tag_drawlist = "cad_viewport_drawlist"
        self.tag_status_coords = "cad_status_coords"
        self.tag_status_measure = "cad_status_measure"
        self.tag_status_snap = "cad_status_snap"

    def resize(self, width, height):
        self.model.camera.width, self.model.camera.height = width, height
        self.render()

    def build_ui(self, parent=None):
        dpg = _get_dpg()
        if not dpg: return
        dpg.add_drawlist(tag=self.tag_drawlist, width=int(self.model.camera.width), height=int(self.model.camera.height))

    def render(self):
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist): return
        dpg.delete_item(self.tag_drawlist, children_only=True)
        for ent in self.model.drawing.entities:
            if isinstance(ent, PointEntity):
                sx, sy = self.model.camera.world_to_screen(ent.x, ent.y)
                dpg.draw_circle((sx, sy), radius=4.0, color=(255, 255, 255, 255), parent=self.tag_drawlist)
