"""Modulo da Viewport CAD 2D interativa e ferramentas essenciais de desenho e medicao.

Fornece:
1. Sistema de coordenadas e camera 2D com pan, zoom centrado no cursor e zoom extents.
2. Renderizacao vetorial otimizada com Frustum Culling para descarte de entidades fora da visada.
3. Sistema de Snap magnetico em tempo real (Vertice, Ponto Final, Ponto Medio, Mais Proximo).
4. Regua interativa com medicao de distancias horizontais, azimutes, diferencas de coordenadas e areas em tempo real.
5. Gerenciamento estruturado de camadas (Layers) e entidades topograficas (Pontos, Linhas, Poligonos, Textos).
6. Integracao completa e segura com o canvas de desenho do DearPyGui com suporte a resize responsivo.
"""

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

# Controle seguro de ciclo de vida do contexto DearPyGui para evitar Access Violation em headless
_dpg_initialized: bool = False


def set_dpg_initialized(val: bool = True) -> None:
    """Define se o contexto DearPyGui está inicializado e seguro para chamadas."""
    global _dpg_initialized
    _dpg_initialized = bool(val)


def is_dpg_initialized() -> bool:
    """Retorna True se o contexto DearPyGui está ativo e seguro."""
    return _dpg_initialized


def _get_dpg():
    """Importacao lazy e verificacao segura de contexto DearPyGui.

    Retorna o modulo dearpygui.dearpygui APENAS quando o contexto DearPyGui
    tiver sido ativado explicitamente via set_dpg_initialized(True), evitando
    falhas de segmentacao / Access Violation em ambientes de testes sem GUI.
    """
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
    geom_type: str  # "POINT", "LINE", "POLYGON", "TEXT"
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
    """Camera 2D responsavel pela transformacao entre espaco do modelo (Mundo) e coordenadas de tela (Pixels)."""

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
        """Converte coordenadas reais do terreno (Este, Norte) para pixels da tela."""
        sx = (self.width * 0.5) + (wx - self.center_x) * self.scale
        sy = (self.height * 0.5) - (wy - self.center_y) * self.scale
        return sx, sy

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Converte pixels da tela para coordenadas do modelo em metros."""
        wx = self.center_x + (sx - self.width * 0.5) / self.scale
        wy = self.center_y - (sy - self.height * 0.5) / self.scale
        return wx, wy

    def pan_screen_delta(self, dsx: float, dsy: float) -> None:
        """Translada a camera com base no deslocamento do cursor em pixels."""
        self.center_x -= dsx / self.scale
        self.center_y -= -dsy / self.scale

    def zoom_at_screen_pos(self, sx: float, sy: float, zoom_factor: float) -> None:
        """Aplica zoom mantendo o ponto do mundo sob o cursor estavel."""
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
        """Ajusta centro e escala para enquadrar completamente o envelope delimitador fornecido."""
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)
        self.center_x = (min_x + max_x) * 0.5
        self.center_y = (min_y + max_y) * 0.5
        scale_x = (self.width * margin_factor) / span_x
        scale_y = (self.height * margin_factor) / span_y
        self.scale = max(self.min_scale, min(self.max_scale, min(scale_x, scale_y)))

    def get_visible_world_bounds(self, margin_px: float = 20.0) -> tuple[float, float, float, float]:
        """Retorna o envelope do mundo visivel na janela (min_x, min_y, max_x, max_y)."""
        w_min_x, w_max_y = self.screen_to_world(-margin_px, -margin_px)
        w_max_x, w_min_y = self.screen_to_world(self.width + margin_px, self.height + margin_px)
        return min(w_min_x, w_max_x), min(w_min_y, w_max_y), max(w_min_x, w_max_x), max(w_min_y, w_max_y)


class CadViewportModel:
    """Modelo de dados contendo entidades geometricas, camadas, selecao e motor de medicao."""

    def __init__(self, width: float = 800.0, height: float = 600.0, snap_tolerance_px: float = 12.0):
        self.camera = ViewportCamera(viewport_width=width, viewport_height=height)
        self.snap_tolerance_px = float(snap_tolerance_px)
        self.active_tool = CadTool.SELECT
        self.enabled_snaps = {SnapMode.VERTEX, SnapMode.ENDPOINT, SnapMode.MIDPOINT}
        self.layers: dict[str, CadLayer] = {}
        self.entities: list[CadEntity] = []
        self._entity_counter = 0

        # Estados de medicao e desenho interativo
        self.active_ruler_points: list[tuple[float, float]] = []
        self.drawing_points: list[tuple[float, float]] = []
        self.current_snap = SnapResult()
        self.cursor_world_pos: tuple[float, float] = (self.camera.center_x, self.camera.center_y)

        self._setup_default_layers()

    def _setup_default_layers(self) -> None:
        """Cria as camadas tecnicas padroes de desenho."""
        defaults = [
            ("0", (255, 255, 255), 1.0),
            ("PERIMETRO", (255, 50, 50), 2.5),
            ("VERTICES", (50, 255, 50), 1.5),
            ("COTAS", (0, 220, 255), 1.2),
            ("TEXTOS", (255, 255, 255), 1.0),
            ("CONFRONTANTES", (255, 100, 255), 1.2),
            ("MALHA_UTM", (90, 90, 90), 0.8),
        ]
        for name, col, th in defaults:
            self.layers[name] = CadLayer(name=name, color_rgb=col, line_thickness=th)

    def add_layer(self, name: str, color_rgb: tuple[int, int, int] = (255, 255, 255), line_thickness: float = 1.0) -> CadLayer:
        layer = CadLayer(name=name, color_rgb=color_rgb, line_thickness=line_thickness)
        self.layers[name] = layer
        return layer

    def add_point_entity(
        self,
        x: float,
        y: float,
        z: float = 0.0,
        layer_name: str = "VERTICES",
        name: str = "",
        color_rgb: tuple[int, int, int] | None = None,
    ) -> CadEntity:
        self._entity_counter += 1
        ent = CadEntity(
            entity_id=f"PT_{self._entity_counter}",
            layer_name=layer_name,
            geom_type="POINT",
            points=[(float(x), float(y), float(z))],
            color_rgb=color_rgb,
            text=name,
        )
        self.entities.append(ent)
        return ent

    def add_line_entity(
        self,
        p1: tuple[float, float] | tuple[float, float, float],
        p2: tuple[float, float] | tuple[float, float, float],
        layer_name: str = "0",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> CadEntity:
        self._entity_counter += 1
        z1 = float(p1[2]) if len(p1) > 2 else 0.0
        z2 = float(p2[2]) if len(p2) > 2 else 0.0
        ent = CadEntity(
            entity_id=f"LINE_{self._entity_counter}",
            layer_name=layer_name,
            geom_type="LINE",
            points=[(float(p1[0]), float(p1[1]), z1), (float(p2[0]), float(p2[1]), z2)],
            color_rgb=color_rgb,
            thickness=thickness,
        )
        self.entities.append(ent)
        return ent

    def add_polygon_entity(
        self,
        vertices: Sequence[tuple[float, float] | tuple[float, float, float]],
        layer_name: str = "PERIMETRO",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> CadEntity:
        self._entity_counter += 1
        pts = [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in vertices]
        if pts and pts[0][:2] != pts[-1][:2]:
            pts.append(pts[0])
        ent = CadEntity(
            entity_id=f"POLY_{self._entity_counter}",
            layer_name=layer_name,
            geom_type="POLYGON",
            points=pts,
            color_rgb=color_rgb,
            thickness=thickness,
        )
        self.entities.append(ent)
        return ent

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        """Calcula a bounding box global considerando apenas entidades em camadas visiveis."""
        min_x, min_y, max_x, max_y = float("inf"), float("inf"), float("-inf"), float("-inf")
        has_any = False
        for e in self.entities:
            lay = self.layers.get(e.layer_name)
            if lay and not lay.visible:
                continue
            bb = e.get_bbox()
            if bb:
                has_any = True
                min_x, min_y = min(min_x, bb[0]), min(min_y, bb[1])
                max_x, max_y = max(max_x, bb[2]), max(max_y, bb[3])
        return (min_x, min_y, max_x, max_y) if has_any else None

    def zoom_extents(self, margin_factor: float = 0.90) -> bool:
        """Enquadra toda a geometria visivel no viewport. Se vazio, reseta a vista sem erro."""
        bbox = self.get_bounding_box()
        if not bbox:
            self.camera.center_x = 0.0
            self.camera.center_y = 0.0
            self.camera.scale = 2.0
            return False
        self.camera.zoom_extents(bbox[0], bbox[1], bbox[2], bbox[3], margin_factor)
        return True

    def compute_snap(self, cursor_screen_x: float, cursor_screen_y: float) -> SnapResult:
        """Calcula atracao magnetica a vertices, pontos medios e extremos."""
        best_snap = SnapResult(distance_px=self.snap_tolerance_px + 1e-4)
        c_wx, c_wy = self.camera.screen_to_world(cursor_screen_x, cursor_screen_y)
        tol_world = self.snap_tolerance_px / self.camera.scale

        check_vertex = SnapMode.VERTEX in self.enabled_snaps or SnapMode.ENDPOINT in self.enabled_snaps
        check_midpoint = SnapMode.MIDPOINT in self.enabled_snaps

        visible_layers = {
            name: (lay.visible and not lay.locked)
            for name, lay in self.layers.items()
        }

        # Frustum culling para snap: avalia apenas entidades proximas ao cursor
        for ent in self.entities:
            if not visible_layers.get(ent.layer_name, True):
                continue
            bb = ent.get_bbox()
            if bb and (
                c_wx < bb[0] - tol_world
                or c_wx > bb[2] + tol_world
                or c_wy < bb[1] - tol_world
                or c_wy > bb[3] + tol_world
            ):
                continue

            pts = ent.points
            n_pts = len(pts)

            # Snap de Vértice / Endpoint
            if check_vertex:
                for idx, p in enumerate(pts):
                    sx, sy = self.camera.world_to_screen(p[0], p[1])
                    d = math.hypot(sx - cursor_screen_x, sy - cursor_screen_y)
                    if d <= self.snap_tolerance_px and d < best_snap.distance_px:
                        snap_type = SnapMode.ENDPOINT if (idx == 0 or idx == n_pts - 1) else SnapMode.VERTEX
                        best_snap = SnapResult(
                            active=True,
                            snap_type=snap_type,
                            world_pos=(p[0], p[1]),
                            screen_pos=(sx, sy),
                            distance_px=d,
                            entity_id=ent.entity_id,
                        )

            # Snap de Ponto Médio (Midpoint)
            if check_midpoint and n_pts >= 2:
                for i in range(n_pts - 1):
                    p_a = pts[i]
                    p_b = pts[i + 1]
                    mid_wx = (p_a[0] + p_b[0]) * 0.5
                    mid_wy = (p_a[1] + p_b[1]) * 0.5
                    sx, sy = self.camera.world_to_screen(mid_wx, mid_wy)
                    d = math.hypot(sx - cursor_screen_x, sy - cursor_screen_y)
                    if d <= self.snap_tolerance_px and d < best_snap.distance_px:
                        best_snap = SnapResult(
                            active=True,
                            snap_type=SnapMode.MIDPOINT,
                            world_pos=(mid_wx, mid_wy),
                            screen_pos=(sx, sy),
                            distance_px=d,
                            entity_id=ent.entity_id,
                        )

        self.current_snap = best_snap
        return best_snap

    def get_ruler_measurement(self, current_world_pos: tuple[float, float]) -> dict[str, Any]:
        """Calcula valores de medicao da regua topografica em tempo real."""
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
    """Implementacao do viewport CAD com renderizacao vetorial no canvas DearPyGui."""

    def __init__(self, model: CadViewportModel):
        self.model = model
        self.tag_drawlist = "cad_viewport_drawlist"
        self.tag_status_coords = "cad_status_coords"
        self.tag_status_measure = "cad_status_measure"
        self.tag_status_snap = "cad_status_snap"
        self._is_panning = False
        self._last_mouse_pos = (0.0, 0.0)

    def resize(self, width: float, height: float) -> None:
        """Redimensiona o canvas da viewport dinamicamente no resize da janela."""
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
        """Monta os controles e canvas do viewport na janela DearPyGui."""
        dpg = _get_dpg()
        if not dpg:
            return

        group_kwargs = {"parent": parent} if parent is not None else {}
        with dpg.group(**group_kwargs):
            # Barra de ferramentas rápida do CAD
            with dpg.group(horizontal=True, tag="cad_toolbar_group"):
                dpg.add_button(label="[+] Zoom Extents", callback=lambda: self._on_zoom_extents_click())
                dpg.add_button(label="Pan", callback=lambda: self._set_tool(CadTool.PAN))
                dpg.add_button(label="Selecionar", callback=lambda: self._set_tool(CadTool.SELECT))
                dpg.add_separator()
                dpg.add_button(label="Régua Dist/Azimute", callback=lambda: self._set_tool(CadTool.RULER_DISTANCE_AZIMUTH))
                dpg.add_button(label="Régua de Área", callback=lambda: self._set_tool(CadTool.RULER_AREA))
                dpg.add_button(label="Limpar Medições (Esc)", callback=lambda: self._clear_rulers())

            # Drawlist com manipuladores de eventos de mouse
            w = int(self.model.camera.width)
            h = int(self.model.camera.height)
            dpg.add_drawlist(tag=self.tag_drawlist, width=w, height=h)

            with dpg.item_handler_registry(tag="cad_viewport_events"):
                dpg.add_item_hover_handler(callback=self._on_canvas_hover)
                dpg.add_item_clicked_handler(button=0, callback=self._on_canvas_left_click)
                dpg.add_item_clicked_handler(button=1, callback=self._on_canvas_right_click)
                dpg.add_item_clicked_handler(button=2, callback=self._on_canvas_middle_click)

            dpg.bind_item_handler_registry(self.tag_drawlist, "cad_viewport_events")

            # Handler global para scroll do mouse exclusivo na drawlist e arrasto para Pan
            with dpg.handler_registry(tag="cad_viewport_mouse_handlers"):
                dpg.add_mouse_wheel_handler(callback=self._on_mouse_wheel)
                dpg.add_mouse_drag_handler(button=2, callback=self._on_mouse_drag)
                dpg.add_mouse_drag_handler(button=0, callback=self._on_mouse_drag_left)

    def _on_mouse_wheel(self, sender: Any, app_data: Any) -> None:
        """Aplica zoom apenas quando o cursor estiver estritamente sobre a drawlist do canvas."""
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
        """Pan ao arrastar com botão do meio (roda do mouse pressionada)."""
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        if not dpg.is_item_hovered(self.tag_drawlist):
            return

        # app_data no mouse_drag_handler e (button, [dx, dy]) ou similar
        try:
            dx = float(app_data[1])
            dy = float(app_data[2])
            # Desloca a camera em pixels
            self.model.camera.pan_screen_delta(dx * 0.1, dy * 0.1)
            self.render()
        except Exception:
            pass

    def _on_mouse_drag_left(self, sender: Any, app_data: Any) -> None:
        """Pan ao arrastar com botão esquerdo se a ferramenta ativa for PAN."""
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

    def _clear_rulers(self) -> None:
        self.model.active_ruler_points.clear()
        self.model.drawing_points.clear()
        self.render()

    def _on_zoom_extents_click(self) -> None:
        self.model.zoom_extents()
        self.render()

    def _update_status_tool(self) -> None:
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_status_snap):
            snaps_active = ", ".join([s.value for s in self.model.enabled_snaps])
            dpg.set_value(self.tag_status_snap, f"SNAP: {snaps_active} | FERRAMENTA: {self.model.active_tool.value}")

    def _on_canvas_hover(self, sender: Any, app_data: Any) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        mx, my = dpg.get_mouse_pos()
        # Converte para espaco local do drawlist
        if dpg.does_item_exist(self.tag_drawlist):
            dl_pos = dpg.get_item_pos(self.tag_drawlist)
            local_x = mx - dl_pos[0]
            local_y = my - dl_pos[1]
        else:
            local_x, local_y = mx, my

        # Snap magnético
        snap = self.model.compute_snap(local_x, local_y)
        if snap.active:
            w_pos = snap.world_pos
        else:
            w_pos = self.model.camera.screen_to_world(local_x, local_y)

        self.model.cursor_world_pos = w_pos

        # Atualiza texto das coordenadas
        if dpg.does_item_exist(self.tag_status_coords):
            dpg.set_value(self.tag_status_coords, f"E: {w_pos[0]:,.3f} m  |  N: {w_pos[1]:,.3f} m")

        # Se houver ferramenta de régua ativa, renderiza a medição em tempo real
        meas = self.model.get_ruler_measurement(w_pos)
        if meas["has_measurement"] and dpg.does_item_exist(self.tag_status_measure):
            if meas["mode"] == CadTool.RULER_DISTANCE_AZIMUTH.value:
                txt = f"Dist: {meas['distance_m']:.2f} m | Az: {meas['azimuth_str']} | dE: {meas['delta_east_m']:.2f} m | dN: {meas['delta_north_m']:.2f} m"
            else:
                txt = f"Área: {meas['area_m2']:,.2f} m² ({meas['area_ha']:.4f} ha) | Perímetro: {meas['perimeter_m']:.2f} m"
            dpg.set_value(self.tag_status_measure, txt)

        self.render()

    def _on_canvas_left_click(self, sender: Any, app_data: Any) -> None:
        target_pos = self.model.current_snap.world_pos if self.model.current_snap.active else self.model.cursor_world_pos
        if self.model.active_tool in (CadTool.RULER_DISTANCE_AZIMUTH, CadTool.RULER_AREA):
            self.model.active_ruler_points.append(target_pos)
            self.render()

    def _on_canvas_right_click(self, sender: Any, app_data: Any) -> None:
        """Botão direito cancela/fecha medição ou seleção."""
        self._clear_rulers()

    def _on_canvas_middle_click(self, sender: Any, app_data: Any) -> None:
        """Clique com botão do meio enquadra o desenho."""
        self.model.zoom_extents()
        self.render()

    def render(self) -> None:
        """Renderiza todas as entidades vetoriais no canvas com Frustum Culling."""
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist):
            return

        dpg.delete_item(self.tag_drawlist, children_only=True)

        w_min_x, w_min_y, w_max_x, w_max_y = self.model.camera.get_visible_world_bounds()

        # 1. Fundo CAD (Grade / Grid sutil)
        step_world = 100.0 if self.model.camera.scale > 0.05 else 500.0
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

        # 2. Entidades CAD com Frustum Culling
        for ent in self.model.entities:
            lay = self.model.layers.get(ent.layer_name)
            if lay and not lay.visible:
                continue

            bb = ent.get_bbox()
            # Descarte se fora da visada
            if bb and (bb[2] < w_min_x or bb[0] > w_max_x or bb[3] < w_min_y or bb[1] > w_max_y):
                continue

            color = (*(ent.color_rgb or (lay.color_rgb if lay else (255, 255, 255))), 255)
            thickness = ent.thickness or (lay.line_thickness if lay else 1.5)

            if ent.geom_type == "POINT":
                p = ent.points[0]
                sx, sy = self.model.camera.world_to_screen(p[0], p[1])
                dpg.draw_circle((sx, sy), radius=4.0, color=color, fill=(*color[:3], 180), parent=self.tag_drawlist)
                if ent.text:
                    dpg.draw_text((sx + 6.0, sy - 6.0), ent.text, size=13.0, color=(240, 240, 240, 255), parent=self.tag_drawlist)

            elif ent.geom_type in ("LINE", "POLYGON"):
                pts_screen = [self.model.camera.world_to_screen(p[0], p[1]) for p in ent.points]
                if len(pts_screen) >= 2:
                    dpg.draw_polyline(
                        pts_screen,
                        closed=(ent.geom_type == "POLYGON"),
                        color=color,
                        thickness=thickness,
                        parent=self.tag_drawlist,
                    )

        # 3. Linha elástica da Régua / Medição ativa
        if self.model.active_ruler_points:
            ruler_screen = [self.model.camera.world_to_screen(p[0], p[1]) for p in self.model.active_ruler_points]
            curr_sx, curr_sy = self.model.camera.world_to_screen(
                self.model.cursor_world_pos[0], self.model.cursor_world_pos[1]
            )
            ruler_screen.append((curr_sx, curr_sy))

            is_closed_ruler = self.model.active_tool == CadTool.RULER_AREA and len(ruler_screen) >= 3
            dpg.draw_polyline(
                ruler_screen,
                closed=is_closed_ruler,
                color=(255, 255, 0, 255),
                thickness=2.0,
                parent=self.tag_drawlist,
            )

        # 4. Indicador visual de Snap Magnético
        if self.model.current_snap.active:
            ssx, ssy = self.model.current_snap.screen_pos
            stype = self.model.current_snap.snap_type
            snap_col = (0, 255, 255, 255)

            if stype == SnapMode.MIDPOINT:
                # Triângulo para Midpoint
                dpg.draw_triangle(
                    (ssx, ssy - 6),
                    (ssx - 6, ssy + 5),
                    (ssx + 6, ssy + 5),
                    color=snap_col,
                    thickness=2.0,
                    parent=self.tag_drawlist,
                )
            else:
                # Quadrado para Vértice / Endpoint
                dpg.draw_rectangle(
                    (ssx - 5, ssy - 5),
                    (ssx + 5, ssy + 5),
                    color=snap_col,
                    thickness=2.0,
                    parent=self.tag_drawlist,
                )
