"""Módulo da Viewport CAD 2D interativa, renderização vetorial e motor de precisão.

Fornece:
1. Sistema de coordenadas e câmera 2D com pan, zoom centrado no cursor e zoom extents.
2. Renderização vetorial otimizada com Frustum Culling para descarte de entidades fora da visada.
3. Suporte integral a Ortho (F8), Grid Snap (F9) e Polar Tracking (F10).
4. Marcadores visuais diferenciados por tipo de Snap (Endpoint, Midpoint, Center, Node, Vertex, Nearest).
5. Preview elástico (rubber band) para comandos em andamento.
6. Gerenciamento estruturado do modelo de dados CAD e sincronização com o CadEngine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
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
from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_dms,
    polygon_area_and_perimeter,
)
from core.snap import SnapPoint, get_snaps


_dpg_initialized: bool = False


def set_dpg_initialized(val: bool = True) -> None:
    """Define se o contexto DearPyGui está inicializado e seguro para chamadas."""
    global _dpg_initialized
    _dpg_initialized = bool(val)


def is_dpg_initialized() -> bool:
    """Retorna True se o contexto DearPyGui está ativo e seguro."""
    return _dpg_initialized


def _get_dpg():
    """Importação lazy e verificação segura do contexto DearPyGui."""
    if not _dpg_initialized:
        return None
    try:
        import dearpygui.dearpygui as dpg
        return dpg
    except Exception:
        return None


class CadTool(str, Enum):
    SELECT = "SELECT"
    PAN = "PAN"
    RULER_DISTANCE_AZIMUTH = "RULER_DISTANCE_AZIMUTH"
    RULER_AREA = "RULER_AREA"
    DRAW_POINT = "DRAW_POINT"
    DRAW_LINE = "DRAW_LINE"
    DRAW_POLYLINE = "DRAW_POLYLINE"
    DRAW_CIRCLE = "DRAW_CIRCLE"
    DRAW_RECTANGLE = "DRAW_RECTANGLE"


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
    """Câmera 2D para transformação entre espaço do mundo (Easting/Northing) e tela (Pixels)."""

    def __init__(
        self,
        center_world_x: float = 0.0,
        center_world_y: float = 0.0,
        pixels_per_meter: float = 2.0,
        viewport_width: float = 800.0,
        viewport_height: float = 600.0,
    ):
        self.center_x = float(center_world_x)
        self.center_y = float(center_world_y)
        self.scale = float(pixels_per_meter)
        self.width = max(10.0, float(viewport_width))
        self.height = max(10.0, float(viewport_height))
        self.min_scale = 1e-5
        self.max_scale = 1e5

    def world_to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        """Converte coordenadas reais do terreno para pixels da tela."""
        sx = (self.width * 0.5) + (wx - self.center_x) * self.scale
        sy = (self.height * 0.5) - (wy - self.center_y) * self.scale
        return sx, sy

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Converte pixels da tela para coordenadas em metros no terreno."""
        wx = self.center_x + (sx - self.width * 0.5) / self.scale
        wy = self.center_y - (sy - self.height * 0.5) / self.scale
        return wx, wy

    def pan_screen_delta(self, dsx: float, dsy: float) -> None:
        """Translada a câmera com base no deslocamento em pixels."""
        self.center_x -= dsx / self.scale
        self.center_y -= -dsy / self.scale

    def zoom_at_screen_pos(self, sx: float, sy: float, zoom_factor: float) -> None:
        """Aplica zoom mantendo o ponto do mundo sob o cursor estável."""
        fixed_wx, fixed_wy = self.screen_to_world(sx, sy)
        self.scale = max(self.min_scale, min(self.max_scale, self.scale * zoom_factor))
        self.center_x = fixed_wx - (sx - self.width * 0.5) / self.scale
        self.center_y = fixed_wy + (sy - self.height * 0.5) / self.scale

    def zoom_extents(
        self,
        min_x: float,
        min_y: float,
        max_x: float,
        max_y: float,
        margin_factor: float = 0.90,
    ) -> None:
        """Ajusta centro e escala para enquadrar o envelope delimitador."""
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)
        self.center_x = (min_x + max_x) * 0.5
        self.center_y = (min_y + max_y) * 0.5
        scale_x = (self.width * margin_factor) / span_x
        scale_y = (self.height * margin_factor) / span_y
        self.scale = max(self.min_scale, min(self.max_scale, min(scale_x, scale_y)))

    def get_visible_world_bounds(self, margin_px: float = 20.0) -> tuple[float, float, float, float]:
        """Retorna o envelope do mundo visível na janela (min_x, min_y, max_x, max_y)."""
        w_min_x, w_max_y = self.screen_to_world(-margin_px, -margin_px)
        w_max_x, w_min_y = self.screen_to_world(self.width + margin_px, self.height + margin_px)
        return min(w_min_x, w_max_x), min(w_min_y, w_max_y), max(w_min_x, w_max_x), max(w_min_y, w_max_y)


class CadViewportModel:
    """Modelo de dados contendo motor CadEngine, precisão (Ortho/Grid/Polar) e controle de estado."""

    def __init__(
        self,
        engine: CadEngine | None = None,
        width: float = 800.0,
        height: float = 600.0,
        snap_tolerance_px: float = 12.0,
    ):
        self.engine = engine or CadEngine()
        self.camera = ViewportCamera(viewport_width=width, viewport_height=height)
        self.snap_tolerance_px = float(snap_tolerance_px)
        self.active_tool = CadTool.SELECT

        # Modos de precisao
        self.ortho_enabled = False
        self.grid_snap_enabled = False
        self.grid_size = 10.0
        self.polar_enabled = False
        self.polar_step_deg = 15.0

        self.enabled_snaps = {
            SnapMode.VERTEX,
            SnapMode.ENDPOINT,
            SnapMode.MIDPOINT,
            SnapMode.CENTER,
            SnapMode.NODE,
        }

        # Medicao e snap
        self.active_ruler_points: list[tuple[float, float]] = []
        self.drawing_points: list[tuple[float, float]] = []
        self.current_snap = SnapResult()
        self.cursor_world_pos: tuple[float, float] = (0.0, 0.0)

        # Selecao
        self.selected_entity_ids: set[str] = self.engine.selected_entity_ids

        self._setup_default_layers()

    @property
    def drawing(self) -> Drawing:
        return self.engine.drawing

    @property
    def layers(self) -> dict[str, CadLayerDef]:
        return self.drawing.layers

    @property
    def entities(self) -> list[CadEntity]:
        return self.drawing.entities

    def _setup_default_layers(self) -> None:
        defaults = [
            ("PERIMETRO", (255, 50, 50), 2.5),
            ("VERTICES", (50, 255, 50), 1.5),
            ("COTAS", (0, 220, 255), 1.2),
            ("TEXTOS", (255, 255, 255), 1.0),
            ("CONFRONTANTES", (255, 100, 255), 1.2),
            ("MALHA_UTM", (90, 90, 90), 0.8),
        ]
        for name, col, th in defaults:
            if name not in self.drawing.layers:
                self.drawing.add_layer(name, color_rgb=col, line_thickness=th)

    def add_layer(self, name: str, color_rgb: tuple[int, int, int] = (255, 255, 255), line_thickness: float = 1.0) -> CadLayerDef:
        return self.drawing.add_layer(name, color_rgb=color_rgb, line_thickness=line_thickness)

    def add_point_entity(
        self,
        x: float,
        y: float,
        z: float = 0.0,
        layer_name: str = "VERTICES",
        name: str = "",
        color_rgb: tuple[int, int, int] | None = None,
    ) -> PointEntity:
        pt = PointEntity(
            entity_id=self.drawing.generate_id("PT"),
            layer=layer_name,
            color=color_rgb,
            x=x,
            y=y,
            z=z,
        )
        self.drawing.add_entity(pt, record_undo=False)
        return pt

    def add_line_entity(
        self,
        p1: tuple[float, float] | tuple[float, float, float],
        p2: tuple[float, float] | tuple[float, float, float],
        layer_name: str = "0",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> LineEntity:
        z1 = float(p1[2]) if len(p1) > 2 else 0.0
        z2 = float(p2[2]) if len(p2) > 2 else 0.0
        line = LineEntity(
            entity_id=self.drawing.generate_id("LINE"),
            layer=layer_name,
            color=color_rgb,
            start=(float(p1[0]), float(p1[1]), z1),
            end=(float(p2[0]), float(p2[1]), z2),
        )
        self.drawing.add_entity(line, record_undo=False)
        return line

    def add_polygon_entity(
        self,
        vertices: Sequence[tuple[float, float] | tuple[float, float, float]],
        layer_name: str = "PERIMETRO",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> PolylineEntity:
        pts = [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in vertices]
        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("POLY"),
            layer=layer_name,
            color=color_rgb,
            vertices=pts,
            is_closed=True,
        )
        self.drawing.add_entity(poly, record_undo=False)
        return poly

    def apply_ortho(self, base_pt: tuple[float, float], cursor_pt: tuple[float, float]) -> tuple[float, float]:
        """Aplica a restrição ortogonal (F8 - Ortho)."""
        if not self.ortho_enabled:
            return cursor_pt

        dx = cursor_pt[0] - base_pt[0]
        dy = cursor_pt[1] - base_pt[1]

        if abs(dx) >= abs(dy):
            return (cursor_pt[0], base_pt[1])
        else:
            return (base_pt[0], cursor_pt[1])

    def apply_grid_snap(self, cursor_pt: tuple[float, float]) -> tuple[float, float]:
        """Aplica o alinhamento à grade de desenho (F9 - Grid Snap)."""
        if not self.grid_snap_enabled or self.grid_size <= 0:
            return cursor_pt

        gx = round(cursor_pt[0] / self.grid_size) * self.grid_size
        gy = round(cursor_pt[1] / self.grid_size) * self.grid_size
        return (gx, gy)

    def apply_polar(self, base_pt: tuple[float, float], cursor_pt: tuple[float, float]) -> tuple[float, float]:
        """Aplica rastreamento polar (F10 - Polar Tracking)."""
        if not self.polar_enabled or self.polar_step_deg <= 0:
            return cursor_pt

        dx = cursor_pt[0] - base_pt[0]
        dy = cursor_pt[1] - base_pt[1]
        dist = math.hypot(dx, dy)
        if dist < 1e-6:
            return cursor_pt

        ang_deg = math.degrees(math.atan2(dy, dx)) % 360.0
        snapped_step = round(ang_deg / self.polar_step_deg) * self.polar_step_deg

        if abs(ang_deg - snapped_step) <= 5.0:
            ang_rad = math.radians(snapped_step)
            return (base_pt[0] + dist * math.cos(ang_rad), base_pt[1] + dist * math.sin(ang_rad))

        return cursor_pt

    def get_effective_point(self, raw_world_pos: tuple[float, float]) -> tuple[float, float]:
        """Combina Snap, Ortho, Polar e Grid Snap para determinar o ponto final."""
        if self.current_snap.active:
            return (self.current_snap.world_pos[0], self.current_snap.world_pos[1])

        pt = raw_world_pos
        base_pt = None

        if self.engine.active_command and self.engine.active_command.preview_base_point:
            bp = self.engine.active_command.preview_base_point
            base_pt = (bp[0], bp[1])

        if base_pt and self.ortho_enabled:
            pt = self.apply_ortho(base_pt, pt)
        elif base_pt and self.polar_enabled:
            pt = self.apply_polar(base_pt, pt)

        if self.grid_snap_enabled:
            pt = self.apply_grid_snap(pt)

        return pt

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        """Calcula o envelope global de entidades visíveis."""
        return self.drawing.get_bounding_box()

    def zoom_extents(self, margin_factor: float = 0.90) -> bool:
        bbox = self.get_bounding_box()
        if not bbox:
            self.camera.center_x = 0.0
            self.camera.center_y = 0.0
            self.camera.scale = 2.0
            return False
        self.camera.zoom_extents(bbox[0], bbox[1], bbox[2], bbox[3], margin_factor)
        return True

    def compute_snap(self, cursor_screen_x: float, cursor_screen_y: float) -> SnapResult:
        c_wx, c_wy = self.camera.screen_to_world(cursor_screen_x, cursor_screen_y)
        tol_world = self.snap_tolerance_px / self.camera.scale

        # Coleta snapping do core/snap.py
        candidates = get_snaps((c_wx, c_wy), self.drawing.entities, tolerance=tol_world)

        for cand in candidates:
            # Converte tolerancia para pixels
            sx, sy = self.camera.world_to_screen(cand.x, cand.y)
            d_px = math.hypot(sx - cursor_screen_x, sy - cursor_screen_y)
            if d_px <= self.snap_tolerance_px:
                res = SnapResult(
                    active=True,
                    snap_type=cand.snap_type,
                    world_pos=(cand.x, cand.y, cand.z),
                    screen_pos=(sx, sy),
                    distance_px=d_px,
                    entity_id=cand.entity_id,
                )
                self.current_snap = res
                return res

        self.current_snap = SnapResult()
        return self.current_snap

    def select_entity_at(self, world_x: float, world_y: float, tolerance_px: float = 10.0) -> CadEntity | None:
        """Seleciona a entidade mais próxima ao clique."""
        tol_world = tolerance_px / self.camera.scale
        closest = None
        closest_d = float("inf")

        for e in self.drawing.entities:
            bb = e.get_bounding_box()
            if bb:
                cx = (bb[0] + bb[2]) * 0.5
                cy = (bb[1] + bb[3]) * 0.5
                d = math.hypot(cx - world_x, cy - world_y)
                if d <= tol_world and d < closest_d:
                    closest_d = d
                    closest = e

        if closest:
            self.selected_entity_ids.clear()
            self.selected_entity_ids.add(closest.entity_id)
        return closest

    def get_ruler_measurement(self, current_world_pos: tuple[float, float]) -> dict[str, Any]:
        res = {"mode": self.active_tool.value, "has_measurement": False}

        if self.active_tool == CadTool.RULER_DISTANCE_AZIMUTH and self.active_ruler_points:
            start_p = self.active_ruler_points[-1]
            dist = calculate_horizontal_distance(start_p[0], start_p[1], current_world_pos[0], current_world_pos[1])
            az = calculate_azimuth(start_p[0], start_p[1], current_world_pos[0], current_world_pos[1])
            res.update({
                "has_measurement": True,
                "distance_m": dist,
                "azimuth_deg": az,
                "azimuth_str": format_dms(az, 1),
                "delta_east_m": current_world_pos[0] - start_p[0],
                "delta_north_m": current_world_pos[1] - start_p[1],
            })

        elif self.active_tool == CadTool.RULER_AREA and len(self.active_ruler_points) >= 2:
            pts = list(self.active_ruler_points) + [current_world_pos]
            area, perim = polygon_area_and_perimeter(pts)
            res.update({
                "has_measurement": True,
                "area_m2": area,
                "area_ha": area / 10000.0,
                "perimeter_m": perim,
            })

        return res


class DearPyGuiCadViewport:
    """Implementação do viewport CAD com renderização vetorial no canvas DearPyGui."""

    def __init__(self, model: CadViewportModel):
        self.model = model
        self.tag_drawlist = "cad_viewport_drawlist"
        self.tag_status_coords = "cad_status_coords"
        self.tag_status_measure = "cad_status_measure"
        self.tag_status_snap = "cad_status_snap"

    def resize(self, width: float, height: float) -> None:
        w = max(50.0, float(width))
        h = max(50.0, float(height))
        self.model.camera.width = w
        self.model.camera.height = h

        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_drawlist):
            dpg.set_item_width(self.tag_drawlist, int(w))
            dpg.set_item_height(self.tag_drawlist, int(h))

        self.render()

    def build_ui(self, parent: Any = None) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        group_kwargs = {"parent": parent} if parent is not None else {}
        with dpg.group(**group_kwargs):
            # Barra de ferramentas rapida do CAD
            with dpg.group(horizontal=True, tag="cad_toolbar_group"):
                dpg.add_button(label="[+] Zoom Extents", callback=lambda: self._on_zoom_extents_click())
                dpg.add_button(label="Pan", callback=lambda: self._set_tool(CadTool.PAN))
                dpg.add_button(label="Selecionar", callback=lambda: self._set_tool(CadTool.SELECT))
                dpg.add_separator()
                dpg.add_button(label="Linha", callback=lambda: self._start_engine_cmd("LINE"))
                dpg.add_button(label="Polilinha", callback=lambda: self._start_engine_cmd("PLINE"))
                dpg.add_button(label="Retângulo", callback=lambda: self._start_engine_cmd("RECTANGLE"))
                dpg.add_button(label="Círculo", callback=lambda: self._start_engine_cmd("CIRCLE"))
                dpg.add_button(label="Ponto", callback=lambda: self._start_engine_cmd("POINT"))
                dpg.add_separator()
                dpg.add_button(label="Régua Dist/Az", callback=lambda: self._set_tool(CadTool.RULER_DISTANCE_AZIMUTH))
                dpg.add_button(label="Régua Área", callback=lambda: self._set_tool(CadTool.RULER_AREA))
                dpg.add_button(label="Limpar (Esc)", callback=lambda: self._clear_all_active())

            w = int(self.model.camera.width)
            h = int(self.model.camera.height)
            dpg.add_drawlist(tag=self.tag_drawlist, width=w, height=h)

            with dpg.item_handler_registry(tag="cad_viewport_events"):
                dpg.add_item_hover_handler(callback=self._on_canvas_hover)
                dpg.add_item_clicked_handler(button=0, callback=self._on_canvas_left_click)
                dpg.add_item_clicked_handler(button=1, callback=self._on_canvas_right_click)
                dpg.add_item_clicked_handler(button=2, callback=self._on_canvas_middle_click)

            dpg.bind_item_handler_registry(self.tag_drawlist, "cad_viewport_events")

            with dpg.handler_registry(tag="cad_viewport_mouse_handlers"):
                dpg.add_mouse_wheel_handler(callback=self._on_mouse_wheel)
                dpg.add_mouse_drag_handler(button=2, callback=self._on_mouse_drag)
                dpg.add_mouse_drag_handler(button=0, callback=self._on_mouse_drag_left)

    def _start_engine_cmd(self, cmd_name: str) -> None:
        self.model.engine.feed(cmd_name)
        self.model.active_tool = CadTool.SELECT
        self.render()

    def _clear_all_active(self) -> None:
        self.model.engine.cancel()
        self.model.active_ruler_points.clear()
        self.model.drawing_points.clear()
        self.render()

    def _on_mouse_wheel(self, sender: Any, app_data: Any) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        if not dpg.is_item_hovered(self.tag_drawlist):
            return

        wheel_delta = float(app_data)
        if abs(wheel_delta) < 1e-4:
            return

        zoom_factor = 1.15 if wheel_delta > 0 else (1.0 / 1.15)
        mx, my = dpg.get_mouse_pos()
        dl_pos = dpg.get_item_pos(self.tag_drawlist) if dpg.does_item_exist(self.tag_drawlist) else (0, 0)
        local_x = mx - dl_pos[0]
        local_y = my - dl_pos[1]

        self.model.camera.zoom_at_screen_pos(local_x, local_y, zoom_factor)
        self.render()

    def _on_mouse_drag(self, sender: Any, app_data: Any) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        if not dpg.is_item_hovered(self.tag_drawlist):
            return

        try:
            dx = float(app_data[1])
            dy = float(app_data[2])
            self.model.camera.pan_screen_delta(dx * 0.1, dy * 0.1)
            self.render()
        except Exception:
            pass

    def _on_mouse_drag_left(self, sender: Any, app_data: Any) -> None:
        if self.model.active_tool != CadTool.PAN:
            return

        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        if not dpg.is_item_hovered(self.tag_drawlist):
            return

        try:
            dx = float(app_data[1])
            dy = float(app_data[2])
            self.model.camera.pan_screen_delta(dx * 0.1, dy * 0.1)
            self.render()
        except Exception:
            pass

    def _set_tool(self, tool: CadTool) -> None:
        self.model.active_tool = tool
        self._update_status_tool()
        self.render()

    def _on_zoom_extents_click(self) -> None:
        self.model.zoom_extents()
        self.render()

    def _update_status_tool(self) -> None:
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_status_snap):
            snaps_active = ", ".join([s.value for s in self.model.enabled_snaps])
            ortho_str = " [ORTHO]" if self.model.ortho_enabled else ""
            grid_str = " [GRID]" if self.model.grid_snap_enabled else ""
            polar_str = " [POLAR]" if self.model.polar_enabled else ""
            dpg.set_value(self.tag_status_snap, f"SNAP: {snaps_active}{ortho_str}{grid_str}{polar_str}")

    def _on_canvas_hover(self, sender: Any, app_data: Any) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        mx, my = dpg.get_mouse_pos()
        if dpg.does_item_exist(self.tag_drawlist):
            dl_pos = dpg.get_item_pos(self.tag_drawlist)
            local_x = mx - dl_pos[0]
            local_y = my - dl_pos[1]
        else:
            local_x, local_y = mx, my

        # Snap
        self.model.compute_snap(local_x, local_y)

        raw_w_pos = self.model.camera.screen_to_world(local_x, local_y)
        eff_w_pos = self.model.get_effective_point(raw_w_pos)
        self.model.cursor_world_pos = eff_w_pos

        if dpg.does_item_exist(self.tag_status_coords):
            dpg.set_value(self.tag_status_coords, f"E: {eff_w_pos[0]:,.3f} m  |  N: {eff_w_pos[1]:,.3f} m")

        meas = self.model.get_ruler_measurement(eff_w_pos)
        if meas["has_measurement"] and dpg.does_item_exist(self.tag_status_measure):
            if meas["mode"] == CadTool.RULER_DISTANCE_AZIMUTH.value:
                txt = f"Dist: {meas['distance_m']:.2f} m | Az: {meas['azimuth_str']} | dE: {meas['delta_east_m']:.2f} m | dN: {meas['delta_north_m']:.2f} m"
            else:
                txt = f"Área: {meas['area_m2']:,.2f} m² ({meas['area_ha']:.4f} ha) | Perímetro: {meas['perimeter_m']:.2f} m"
            dpg.set_value(self.tag_status_measure, txt)

        self.render()

    def _on_canvas_left_click(self, sender: Any, app_data: Any) -> None:
        eff_pt = self.model.cursor_world_pos

        if self.model.engine.active_command:
            # Envia o ponto para o comando do motor
            cmd_str = f"{eff_pt[0]:.4f},{eff_pt[1]:.4f}"
            self.model.engine.feed(cmd_str)
            self.render()
            return

        if self.model.active_tool in (CadTool.RULER_DISTANCE_AZIMUTH, CadTool.RULER_AREA):
            self.model.active_ruler_points.append(eff_pt)
            self.render()
            return

        # Selecao de entidade por clique
        self.model.select_entity_at(eff_pt[0], eff_pt[1])
        self.render()

    def _on_canvas_right_click(self, sender: Any, app_data: Any) -> None:
        """Botao direito finaliza ou repete comando."""
        if self.model.engine.active_command:
            self.model.engine.feed("")
        else:
            self._clear_all_active()
        self.render()

    def _on_canvas_middle_click(self, sender: Any, app_data: Any) -> None:
        self.model.zoom_extents()
        self.render()

    def render(self) -> None:
        """Renderiza todas as entidades vetoriais do motor e elementos de assistencia."""
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        dpg.delete_item(self.tag_drawlist, children_only=True)

        w_min_x, w_min_y, w_max_x, w_max_y = self.model.camera.get_visible_world_bounds()

        # 1. Grade de fundo
        step_world = self.model.grid_size if self.model.grid_snap_enabled else (100.0 if self.model.camera.scale > 0.05 else 500.0)
        start_x = math.floor(w_min_x / step_world) * step_world
        end_x = math.ceil(w_max_x / step_world) * step_world
        start_y = math.floor(w_min_y / step_world) * step_world
        end_y = math.ceil(w_max_y / step_world) * step_world

        cx = start_x
        while cx <= end_x:
            sx1, sy1 = self.model.camera.world_to_screen(cx, w_min_y)
            sx2, sy2 = self.model.camera.world_to_screen(cx, w_max_y)
            dpg.draw_line((sx1, sy1), (sx2, sy2), color=(40, 40, 45, 120), thickness=1.0, parent=self.tag_drawlist)
            cx += step_world

        cy = start_y
        while cy <= end_y:
            sx1, sy1 = self.model.camera.world_to_screen(w_min_x, cy)
            sx2, sy2 = self.model.camera.world_to_screen(w_max_x, cy)
            dpg.draw_line((sx1, sy1), (sx2, sy2), color=(40, 40, 45, 120), thickness=1.0, parent=self.tag_drawlist)
            cy += step_world

        # 2. Entidades CAD do motor
        for ent in self.model.drawing.entities:
            lay = self.model.drawing.layers.get(ent.layer)
            if lay and not lay.visible:
                continue

            bb = ent.get_bounding_box()
            if bb and (bb[2] < w_min_x or bb[0] > w_max_x or bb[3] < w_min_y or bb[1] > w_max_y):
                continue

            is_selected = ent.entity_id in self.model.selected_entity_ids
            color = (0, 255, 255, 255) if is_selected else (*(ent.color or (lay.color_rgb if lay else (255, 255, 255))), 255)
            thickness = (lay.line_thickness if lay else 1.5) + (1.0 if is_selected else 0.0)

            if isinstance(ent, PointEntity):
                sx, sy = self.model.camera.world_to_screen(ent.x, ent.y)
                dpg.draw_circle((sx, sy), radius=4.0, color=color, fill=(*color[:3], 180), parent=self.tag_drawlist)

            elif isinstance(ent, LineEntity):
                sx1, sy1 = self.model.camera.world_to_screen(ent.start[0], ent.start[1])
                sx2, sy2 = self.model.camera.world_to_screen(ent.end[0], ent.end[1])
                dpg.draw_line((sx1, sy1), (sx2, sy2), color=color, thickness=thickness, parent=self.tag_drawlist)

            elif isinstance(ent, PolylineEntity):
                pts_screen = [self.model.camera.world_to_screen(p[0], p[1]) for p in ent.vertices]
                if len(pts_screen) >= 2:
                    dpg.draw_polyline(
                        pts_screen,
                        closed=ent.is_closed,
                        color=color,
                        thickness=thickness,
                        parent=self.tag_drawlist,
                    )

            elif isinstance(ent, CircleEntity):
                scx, scy = self.model.camera.world_to_screen(ent.center[0], ent.center[1])
                r_px = ent.radius * self.model.camera.scale
                if r_px > 0.5:
                    dpg.draw_circle((scx, scy), radius=r_px, color=color, thickness=thickness, parent=self.tag_drawlist)

            elif isinstance(ent, TextEntity):
                stx, sty = self.model.camera.world_to_screen(ent.position[0], ent.position[1])
                dpg.draw_text((stx, sty), ent.text, size=14.0, color=color, parent=self.tag_drawlist)

        # 3. Rubber band preview (Elástico de comandos em andamento)
        cmd = self.model.engine.active_command
        if cmd and cmd.preview_base_point:
            bp = cmd.preview_base_point
            curr_w = self.model.cursor_world_pos
            bsx, bsy = self.model.camera.world_to_screen(bp[0], bp[1])
            csx, csy = self.model.camera.world_to_screen(curr_w[0], curr_w[1])

            if cmd.preview_type == "LINE":
                dpg.draw_line((bsx, bsy), (csx, csy), color=(255, 255, 0, 255), thickness=1.5, parent=self.tag_drawlist)

            elif cmd.preview_type == "CIRCLE":
                r_px = math.hypot(csx - bsx, csy - bsy)
                if r_px > 0.5:
                    dpg.draw_circle((bsx, bsy), radius=r_px, color=(255, 255, 0, 255), thickness=1.5, parent=self.tag_drawlist)

            elif cmd.preview_type == "RECTANGLE":
                dpg.draw_rectangle((bsx, bsy), (csx, csy), color=(255, 255, 0, 255), thickness=1.5, parent=self.tag_drawlist)

        # 4. Régua / Medição ativa
        if self.model.active_ruler_points:
            ruler_screen = [self.model.camera.world_to_screen(p[0], p[1]) for p in self.model.active_ruler_points]
            curr_sx, curr_sy = self.model.camera.world_to_screen(self.model.cursor_world_pos[0], self.model.cursor_world_pos[1])
            ruler_screen.append((curr_sx, curr_sy))

            is_closed_ruler = self.model.active_tool == CadTool.RULER_AREA and len(ruler_screen) >= 3
            dpg.draw_polyline(
                ruler_screen,
                closed=is_closed_ruler,
                color=(255, 255, 0, 255),
                thickness=2.0,
                parent=self.tag_drawlist,
            )

        # 5. Marcador visual por tipo de Snap
        if self.model.current_snap.active:
            ssx, ssy = self.model.current_snap.screen_pos
            stype = self.model.current_snap.snap_type
            snap_col = (0, 255, 255, 255)

            if stype == "MIDPOINT":
                # Triangulo
                dpg.draw_triangle((ssx, ssy - 6), (ssx - 6, ssy + 5), (ssx + 6, ssy + 5), color=snap_col, thickness=2.0, parent=self.tag_drawlist)
            elif stype == "CENTER":
                # Circulo com cruz
                dpg.draw_circle((ssx, ssy), radius=6.0, color=snap_col, thickness=2.0, parent=self.tag_drawlist)
                dpg.draw_line((ssx - 8, ssy), (ssx + 8, ssy), color=snap_col, parent=self.tag_drawlist)
                dpg.draw_line((ssx, ssy - 8), (ssx, ssy + 8), color=snap_col, parent=self.tag_drawlist)
            elif stype in ("NODE", "VERTEX"):
                # Losango / Diamond
                dpg.draw_polygon([(ssx, ssy - 6), (ssx + 6, ssy), (ssx, ssy + 6), (ssx - 6, ssy)], color=snap_col, thickness=2.0, parent=self.tag_drawlist)
            elif stype == "NEAREST":
                # X / Ampulheta
                dpg.draw_line((ssx - 5, ssy - 5), (ssx + 5, ssy + 5), color=snap_col, thickness=2.0, parent=self.tag_drawlist)
                dpg.draw_line((ssx - 5, ssy + 5), (ssx + 5, ssy - 5), color=snap_col, thickness=2.0, parent=self.tag_drawlist)
            else:
                # Quadrado (ENDPOINT)
                dpg.draw_rectangle((ssx - 5, ssy - 5), (ssx + 5, ssy + 5), color=snap_col, thickness=2.0, parent=self.tag_drawlist)
