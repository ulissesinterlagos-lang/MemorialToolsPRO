"""Modulo da Viewport CAD 2D interativa e ferramentas essenciais de desenho e medicao."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Sequence

from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_dms,
    polygon_area_and_perimeter,
)
from core.importers_points import TopoPoint

def _get_dpg():
    """Importacao lazy segura de DearPyGui."""
    try:
        import dearpygui.dearpygui as dpg
        return dpg
    except (ImportError, Exception):
        return None

class CadTool(str, Enum):
    SELECT = "SELECT"
    PAN = "PAN"
    RULER_DISTANCE_AZIMUTH = "RULER_DISTANCE_AZIMUTH"
    RULER_AREA = "RULER_AREA"
    DRAW_POINT = "DRAW_POINT"
    DRAW_LINE = "DRAW_LINE"
    DRAW_POLYLINE = "DRAW_POLYLINE"

class SnapMode(str, Enum):
    NONE = "NONE"
    VERTEX = "VERTEX"
    ENDPOINT = "ENDPOINT"
    MIDPOINT = "MIDPOINT"
    NEAREST = "NEAREST"

@dataclass
class SnapResult:
    active: bool = False
    snap_type: SnapMode = SnapMode.NONE
    world_pos: tuple[float, float] = (0.0, 0.0)
    screen_pos: tuple[float, float] = (0.0, 0.0)
    distance_px: float = float("inf")
    entity_id: str | None = None

@dataclass
class CadLayer:
    name: str
    color_rgb: tuple[int, int, int] = (255, 255, 255)
    line_thickness: float = 1.5
    visible: bool = True
    locked: bool = False

@dataclass
class CadEntity:
    entity_id: str
    layer_name: str
    geom_type: str
    points: list[tuple[float, float, float]]
    color_rgb: tuple[int, int, int] | None = None
    thickness: float | None = None
    text: str = ""
    font_size: float = 12.0
    attributes: dict[str, Any] = field(default_factory=dict)
    _bbox: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        if self._bbox is None and self.points:
            self._compute_bbox()

    def _compute_bbox(self) -> None:
        if not self.points:
            self._bbox = None
            return
        if len(self.points) == 1:
            p = self.points[0]
            self._bbox = (p[0], p[1], p[0], p[1])
        else:
            xs = [p[0] for p in self.points]
            ys = [p[1] for p in self.points]
            self._bbox = (min(xs), min(ys), max(xs), max(ys))

    def get_bbox(self) -> tuple[float, float, float, float] | None:
        if self._bbox is None and self.points:
            self._compute_bbox()
        return self._bbox

class ViewportCamera:
    def __init__(self, center_world_x=500000.0, center_world_y=8000000.0, pixels_per_meter=2.0, viewport_width=800.0, viewport_height=600.0):
        self.center_x, self.center_y = float(center_world_x), float(center_world_y)
        self.scale = float(pixels_per_meter)
        self.width, self.height = max(10.0, float(viewport_width)), max(10.0, float(viewport_height))
        self.min_scale, self.max_scale = 1e-4, 1e4

    def world_to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        sx = (self.width * 0.5) + (wx - self.center_x) * self.scale
        sy = (self.height * 0.5) - (wy - self.center_y) * self.scale
        return sx, sy

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        wx = self.center_x + (sx - self.width * 0.5) / self.scale
        wy = self.center_y - (sy - self.height * 0.5) / self.scale
        return wx, wy

    def pan_screen_delta(self, dsx: float, dsy: float) -> None:
        self.center_x -= dsx / self.scale
        self.center_y -= -dsy / self.scale

    def zoom_at_screen_pos(self, sx: float, sy: float, zoom_factor: float) -> None:
        fixed_wx, fixed_wy = self.screen_to_world(sx, sy)
        self.scale = max(self.min_scale, min(self.max_scale, self.scale * zoom_factor))
        self.center_x = fixed_wx - (sx - self.width * 0.5) / self.scale
        self.center_y = fixed_wy + (sy - self.height * 0.5) / self.scale

    def zoom_extents(self, min_x, min_y, max_x, max_y, margin_factor=0.90) -> None:
        span_x, span_y = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        self.center_x, self.center_y = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5
        self.scale = max(self.min_scale, min(self.max_scale, min((self.width * margin_factor) / span_x, (self.height * margin_factor) / span_y)))

    def get_visible_world_bounds(self, margin_px=20.0) -> tuple[float, float, float, float]:
        w_min_x, w_max_y = self.screen_to_world(-margin_px, -margin_px)
        w_max_x, w_min_y = self.screen_to_world(self.width + margin_px, self.height + margin_px)
        return min(w_min_x, w_max_x), min(w_min_y, w_max_y), max(w_min_x, w_max_x), max(w_min_y, w_max_y)

class CadViewportModel:
    def __init__(self, width=800.0, height=600.0, snap_tolerance_px=12.0):
        self.camera = ViewportCamera(viewport_width=width, viewport_height=height)
        self.snap_tolerance_px = float(snap_tolerance_px)
        self.active_tool = CadTool.SELECT
        self.enabled_snaps = {SnapMode.VERTEX, SnapMode.ENDPOINT, SnapMode.MIDPOINT}
        self.layers: dict[str, CadLayer] = {}
        self.entities: list[CadEntity] = []
        self._entity_counter = 0
        self.active_ruler_points: list[tuple[float, float]] = []
        self.drawing_points: list[tuple[float, float]] = []
        self.current_snap = SnapResult()
        self._setup_default_layers()

    def _setup_default_layers(self) -> None:
        for name in ["0", "PERIMETRO", "VERTICES", "COTAS", "TEXTOS", "CONFRONTANTES", "MALHA_UTM"]:
            self.layers[name] = CadLayer(name=name)

    def add_layer(self, name, color_rgb=(255, 255, 255), line_thickness=1.0) -> CadLayer:
        layer = CadLayer(name=name, color_rgb=color_rgb, line_thickness=line_thickness)
        self.layers[name] = layer
        return layer

    def add_point_entity(self, x, y, z=0.0, layer_name="VERTICES", name="", color_rgb=None) -> CadEntity:
        self._entity_counter += 1
        ent = CadEntity(f"PT_{self._entity_counter}", layer_name, "POINT", [(float(x), float(y), float(z))], color_rgb, text=name)
        self.entities.append(ent)
        return ent

    def add_line_entity(self, p1, p2, layer_name="0", color_rgb=None, thickness=None) -> CadEntity:
        self._entity_counter += 1
        ent = CadEntity(f"LINE_{self._entity_counter}", layer_name, "LINE", [(float(p1[0]), float(p1[1]), 0.0), (float(p2[0]), float(p2[1]), 0.0)], color_rgb, thickness)
        self.entities.append(ent)
        return ent

    def add_polygon_entity(self, vertices, layer_name="PERIMETRO", color_rgb=None, thickness=None) -> CadEntity:
        self._entity_counter += 1
        pts = [(float(p[0]), float(p[1]), 0.0) for p in vertices]
        if pts[0][:2] != pts[-1][:2]: pts.append(pts[0])
        ent = CadEntity(f"POLY_{self._entity_counter}", layer_name, "POLYGON", pts, color_rgb, thickness)
        self.entities.append(ent)
        return ent

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        min_x, min_y, max_x, max_y = float("inf"), float("inf"), float("-inf"), float("-inf")
        has_any = False
        for e in self.entities:
            lay = self.layers.get(e.layer_name)
            if lay and not lay.visible: continue
            bb = e.get_bbox()
            if bb:
                has_any = True
                min_x, min_y = min(min_x, bb[0]), min(min_y, bb[1])
                max_x, max_y = max(max_x, bb[2]), max(max_y, bb[3])
        return (min_x, min_y, max_x, max_y) if has_any else None

    def zoom_extents(self, margin_factor=0.90) -> bool:
        bbox = self.get_bounding_box()
        if not bbox: return False
        self.camera.zoom_extents(bbox[0], bbox[1], bbox[2], bbox[3], margin_factor)
        return True

    def compute_snap(self, cursor_screen_x, cursor_screen_y) -> SnapResult:
        best_snap = SnapResult(distance_px=self.snap_tolerance_px + 1e-4)
        c_wx, c_wy = self.camera.screen_to_world(cursor_screen_x, cursor_screen_y)
        tol_world = self.snap_tolerance_px / self.camera.scale
        for ent in self.entities:
            lay = self.layers.get(ent.layer_name)
            if lay and (not lay.visible or lay.locked): continue
            bb = ent.get_bbox()
            if bb and (c_wx < bb[0] - tol_world or c_wx > bb[2] + tol_world or c_wy < bb[1] - tol_world or c_wy > bb[3] + tol_world): continue
            for p in ent.points:
                sx, sy = self.camera.world_to_screen(p[0], p[1])
                d = math.hypot(sx - cursor_screen_x, sy - cursor_screen_y)
                if d <= self.snap_tolerance_px and d < best_snap.distance_px:
                    best_snap = SnapResult(True, SnapMode.VERTEX, (p[0], p[1]), (sx, sy), d, ent.entity_id)
        self.current_snap = best_snap
        return best_snap

    def get_ruler_measurement(self, current_world_pos: tuple[float, float]) -> dict[str, Any]:
        res = {"mode": self.active_tool.value, "has_measurement": False}
        if self.active_tool == CadTool.RULER_DISTANCE_AZIMUTH and self.active_ruler_points:
            start_p = self.active_ruler_points[-1]
            dist = calculate_horizontal_distance(start_p[0], start_p[1], current_world_pos[0], current_world_pos[1])
            az = calculate_azimuth(start_p[0], start_p[1], current_world_pos[0], current_world_pos[1])
            res.update({"has_measurement": True, "distance_m": dist, "azimuth_deg": az, "azimuth_str": format_dms(az, 1), "delta_east_m": current_world_pos[0]-start_p[0], "delta_north_m": current_world_pos[1]-start_p[1]})
        elif self.active_tool == CadTool.RULER_AREA and len(self.active_ruler_points) >= 2:
            pts = list(self.active_ruler_points) + [current_world_pos]
            area, perim = polygon_area_and_perimeter(pts)
            res.update({"has_measurement": True, "area_m2": area, "area_ha": area/10000.0, "perimeter_m": perim})
        return res

class DearPyGuiCadViewport:
    def __init__(self, model: CadViewportModel):
        self.model = model
        self.tag_drawlist = "cad_viewport_drawlist"

    def build_ui(self, parent=None) -> None:
        dpg = _get_dpg()
        if dpg:
            dpg.add_drawlist(tag=self.tag_drawlist, width=int(self.model.camera.width), height=int(self.model.camera.height), parent=parent)

    def render(self) -> None:
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_drawlist):
            dpg.delete_item(self.tag_drawlist, children_only=True)
