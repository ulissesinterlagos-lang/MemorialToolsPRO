"""Modulo da Viewport CAD 2D interativa e ferramentas essenciais de desenho e medicao.

Implementa:
1. Transformacao rigorosa Mundo (Topografia UTM/PTL, Y para cima) <-> Tela (Pixels, Y para baixo).
2. Panorâmica (Pan) e Zoom contínuo centralizado na posição do cursor do mouse.
3. Zoom Extents / Ajuste automático para o enquadramento de todas as entidades.
4. Snap magnético em tempo real (Vértice, Ponto Final / Extremidade, Ponto Médio e Mais Próximo).
5. Régua técnica interativa:
   - Medição de distância e azimute topográfico em tempo real com visualização dinâmica.
   - Medição de área e perímetro de poligonais temporárias.
6. Gerenciamento de Camadas (Layers) com cores CAD, visibilidade e bloqueio.
7. Integração completa com o motor gráfico DearPyGui (canvas via drawlist, callbacks e barra de status).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Sequence

from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_dms,
    polygon_area_and_perimeter,
)
from core.importers_points import TopoPoint


class CadTool(str, Enum):
    """Ferramenta ativa na Viewport CAD."""
    SELECT = "SELECT"
    PAN = "PAN"
    RULER_DISTANCE_AZIMUTH = "RULER_DISTANCE_AZIMUTH"
    RULER_AREA = "RULER_AREA"
    DRAW_POINT = "DRAW_POINT"
    DRAW_LINE = "DRAW_LINE"
    DRAW_POLYLINE = "DRAW_POLYLINE"


class SnapMode(str, Enum):
    """Tipos de atracao magnetica (Snap) disponiveis."""
    NONE = "NONE"
    VERTEX = "VERTEX"          # Vertices de poligonos e pontos isolados
    ENDPOINT = "ENDPOINT"      # Extremidades de segmentos de reta
    MIDPOINT = "MIDPOINT"      # Ponto medio de arestas
    NEAREST = "NEAREST"        # Ponto mais proximo ao longo de uma aresta


@dataclass
class SnapResult:
    """Resultado da verificacao de snap magnetico."""
    active: bool = False
    snap_type: SnapMode = SnapMode.NONE
    world_pos: tuple[float, float] = (0.0, 0.0)
    screen_pos: tuple[float, float] = (0.0, 0.0)
    distance_px: float = float("inf")
    entity_id: str | None = None


@dataclass
class CadLayer:
    """Definicao de camada de desenho CAD."""
    name: str
    color_rgb: tuple[int, int, int] = (255, 255, 255)
    line_thickness: float = 1.5
    visible: bool = True
    locked: bool = False


@dataclass
class CadEntity:
    """Entidade geometrica para renderizacao na Viewport CAD."""
    entity_id: str
    layer_name: str
    geom_type: str  # "POINT", "LINE", "POLYLINE", "POLYGON", "TEXT"
    points: list[tuple[float, float, float]]  # Coordenadas do mundo (X/Este, Y/Norte, Z)
    color_rgb: tuple[int, int, int] | None = None
    thickness: float | None = None
    text: str = ""
    font_size: float = 12.0
    attributes: dict[str, Any] = field(default_factory=dict)


class ViewportCamera:
    """Controlador matematico de transformacao entre o Mundo Topografico e a Tela."""

    def __init__(
        self,
        center_world_x: float = 500000.0,
        center_world_y: float = 8000000.0,
        pixels_per_meter: float = 2.0,
        viewport_width: float = 800.0,
        viewport_height: float = 600.0,
    ):
        self.center_x = float(center_world_x)
        self.center_y = float(center_world_y)
        self.scale = float(pixels_per_meter)  # Pixels de tela por metro no mundo
        self.width = max(10.0, float(viewport_width))
        self.height = max(10.0, float(viewport_height))

        self.min_scale = 1e-4
        self.max_scale = 1e4

    def resize(self, width: float, height: float) -> None:
        """Atualiza a resolucao da area de desenho em pixels."""
        self.width = max(10.0, float(width))
        self.height = max(10.0, float(height))

    def world_to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        """Converte coordenadas do Mundo (X=Este, Y=Norte) para Pixels de Tela (X=direita, Y=baixo).

        Em topografia o Norte (+Y) aponta para CIMA. Na tela o Y cresce para BAIXO.
        """
        sx = (self.width * 0.5) + (wx - self.center_x) * self.scale
        sy = (self.height * 0.5) - (wy - self.center_y) * self.scale
        return sx, sy

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Converte coordenadas de Pixels de Tela para coordenadas do Mundo Topografico."""
        wx = self.center_x + (sx - self.width * 0.5) / self.scale
        wy = self.center_y - (sy - self.height * 0.5) / self.scale
        return wx, wy

    def pan_screen_delta(self, dsx: float, dsy: float) -> None:
        """Desloca a visada com base em arrasto em pixels de tela."""
        dwx = dsx / self.scale
        dwy = -dsy / self.scale
        self.center_x -= dwx
        self.center_y -= dwy

    def zoom_at_screen_pos(self, sx: float, sy: float, zoom_factor: float) -> None:
        """Aplica zoom continuo mantendo a coordenada do mundo sob o cursor estavel."""
        if zoom_factor <= 0.0:
            return

        # Ponto do mundo sob o cursor antes do zoom
        fixed_wx, fixed_wy = self.screen_to_world(sx, sy)

        # Atualiza a escala respeitando limites operacionais
        new_scale = max(self.min_scale, min(self.max_scale, self.scale * zoom_factor))
        self.scale = new_scale

        # Reposiciona o centro da camera para manter fixed_w na mesma posicao de tela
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
        """Ajusta o zoom e a centralizacao para enquadrar completamente o envelope delimitador."""
        span_x = max(1.0, max_x - min_x)
        span_y = max(1.0, max_y - min_y)

        self.center_x = (min_x + max_x) * 0.5
        self.center_y = (min_y + max_y) * 0.5

        scale_x = (self.width * margin_factor) / span_x
        scale_y = (self.height * margin_factor) / span_y

        self.scale = max(self.min_scale, min(self.max_scale, min(scale_x, scale_y)))


class CadViewportModel:
    """Modelo de dados e lógica operacional da Viewport CAD independente da GUI."""

    def __init__(
        self,
        width: float = 800.0,
        height: float = 600.0,
        snap_tolerance_px: float = 12.0,
    ):
        self.camera = ViewportCamera(viewport_width=width, viewport_height=height)
        self.snap_tolerance_px = float(snap_tolerance_px)
        self.active_tool: CadTool = CadTool.SELECT
        self.enabled_snaps: set[SnapMode] = {
            SnapMode.VERTEX,
            SnapMode.ENDPOINT,
            SnapMode.MIDPOINT,
        }

        self.layers: dict[str, CadLayer] = {}
        self.entities: list[CadEntity] = []
        self._entity_counter = 0

        # Estados de ferramentas interativas
        self.active_ruler_points: list[tuple[float, float]] = []
        self.drawing_points: list[tuple[float, float]] = []
        self.selected_entity_ids: set[str] = set()

        # Ultimo snap computado
        self.current_snap = SnapResult()

        self._setup_default_layers()

    def _setup_default_layers(self) -> None:
        """Configura camadas padrao de desenho topografico."""
        default_layers = [
            CadLayer("0", color_rgb=(200, 200, 200), line_thickness=1.0),
            CadLayer("PERIMETRO", color_rgb=(255, 50, 50), line_thickness=2.0),
            CadLayer("VERTICES", color_rgb=(50, 255, 50), line_thickness=1.5),
            CadLayer("COTAS", color_rgb=(0, 220, 255), line_thickness=1.0),
            CadLayer("TEXTOS", color_rgb=(255, 255, 255), line_thickness=1.0),
            CadLayer("CONFRONTANTES", color_rgb=(255, 120, 0), line_thickness=1.2),
            CadLayer("MALHA_UTM", color_rgb=(100, 100, 100), line_thickness=0.8),
        ]
        for lay in default_layers:
            self.layers[lay.name] = lay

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
        """Insere entidade de ponto na base do CAD."""
        self._entity_counter += 1
        e_id = f"PT_{self._entity_counter}"
        entity = CadEntity(
            entity_id=e_id,
            layer_name=layer_name,
            geom_type="POINT",
            points=[(float(x), float(y), float(z))],
            color_rgb=color_rgb,
            text=name,
        )
        self.entities.append(entity)
        return entity

    def add_line_entity(
        self,
        p1: tuple[float, float] | tuple[float, float, float],
        p2: tuple[float, float] | tuple[float, float, float],
        layer_name: str = "0",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> CadEntity:
        """Insere segmento de reta (linha) no CAD."""
        self._entity_counter += 1
        e_id = f"LINE_{self._entity_counter}"
        pt1 = (float(p1[0]), float(p1[1]), float(p1[2]) if len(p1) > 2 else 0.0)
        pt2 = (float(p2[0]), float(p2[1]), float(p2[2]) if len(p2) > 2 else 0.0)
        entity = CadEntity(
            entity_id=e_id,
            layer_name=layer_name,
            geom_type="LINE",
            points=[pt1, pt2],
            color_rgb=color_rgb,
            thickness=thickness,
        )
        self.entities.append(entity)
        return entity

    def add_polygon_entity(
        self,
        vertices: Sequence[tuple[float, float] | tuple[float, float, float]],
        layer_name: str = "PERIMETRO",
        color_rgb: tuple[int, int, int] | None = None,
        thickness: float | None = None,
    ) -> CadEntity:
        """Insere poligono perimetral fechado."""
        if len(vertices) < 3:
            raise ValueError("Poligono CAD requer no minimo 3 vertices.")
        self._entity_counter += 1
        e_id = f"POLY_{self._entity_counter}"
        pts = [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in vertices]
        if pts[0][:2] != pts[-1][:2]:
            pts.append(pts[0])
        entity = CadEntity(
            entity_id=e_id,
            layer_name=layer_name,
            geom_type="POLYGON",
            points=pts,
            color_rgb=color_rgb,
            thickness=thickness,
        )
        self.entities.append(entity)
        return entity

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        """Obtem envelope delimitador (min_x, min_y, max_x, max_y) de todas as entidades visiveis."""
        xs: list[float] = []
        ys: list[float] = []

        for e in self.entities:
            lay = self.layers.get(e.layer_name)
            if lay and not lay.visible:
                continue
            for pt in e.points:
                xs.append(pt[0])
                ys.append(pt[1])

        if not xs or not ys:
            return None
        return min(xs), min(ys), max(xs), max(ys)

    def zoom_extents(self, margin_factor: float = 0.90) -> bool:
        """Executa Zoom Extents enquadrando todas as geometrias do desenho."""
        bbox = self.get_bounding_box()
        if bbox is None:
            return False
        self.camera.zoom_extents(bbox[0], bbox[1], bbox[2], bbox[3], margin_factor=margin_factor)
        return True

    # -------------------------------------------------------------------------
    # SNAP MAGNETICO
    # -------------------------------------------------------------------------
    def compute_snap(self, cursor_screen_x: float, cursor_screen_y: float) -> SnapResult:
        """Calcula o ponto de atracao magnetica mais proximo ao cursor em pixels de tela."""
        best_snap = SnapResult(distance_px=self.snap_tolerance_px + 1e-4)
        tol = self.snap_tolerance_px

        for ent in self.entities:
            lay = self.layers.get(ent.layer_name)
            if lay and (not lay.visible or lay.locked):
                continue

            n_pts = len(ent.points)
            if n_pts == 0:
                continue

            # 1. Snap de Vertices e Endpoints
            if (SnapMode.VERTEX in self.enabled_snaps) or (SnapMode.ENDPOINT in self.enabled_snaps):
                for p_idx, p in enumerate(ent.points):
                    sx, sy = self.camera.world_to_screen(p[0], p[1])
                    d_px = math.hypot(sx - cursor_screen_x, sy - cursor_screen_y)

                    if d_px <= tol and d_px < best_snap.distance_px:
                        is_end = (p_idx == 0 or p_idx == n_pts - 1) and ent.geom_type in ("LINE", "POLYLINE")
                        snap_mode = SnapMode.ENDPOINT if is_end else SnapMode.VERTEX
                        best_snap = SnapResult(
                            active=True,
                            snap_type=snap_mode,
                            world_pos=(p[0], p[1]),
                            screen_pos=(sx, sy),
                            distance_px=d_px,
                            entity_id=ent.entity_id,
                        )

            # 2. Snap de Midpoints e Nearest ao longo de segmentos
            if ent.geom_type in ("LINE", "POLYLINE", "POLYGON") and n_pts >= 2:
                for i in range(n_pts - 1):
                    p_a = ent.points[i]
                    p_b = ent.points[i + 1]

                    # Midpoint
                    if SnapMode.MIDPOINT in self.enabled_snaps:
                        mx = (p_a[0] + p_b[0]) * 0.5
                        my = (p_a[1] + p_b[1]) * 0.5
                        msx, msy = self.camera.world_to_screen(mx, my)
                        d_mid_px = math.hypot(msx - cursor_screen_x, msy - cursor_screen_y)

                        if d_mid_px <= tol and d_mid_px < best_snap.distance_px:
                            best_snap = SnapResult(
                                active=True,
                                snap_type=SnapMode.MIDPOINT,
                                world_pos=(mx, my),
                                screen_pos=(msx, msy),
                                distance_px=d_mid_px,
                                entity_id=ent.entity_id,
                            )

                    # Nearest na aresta (se Vertex e Midpoint nao tiverem pegado nada tao proximo)
                    if SnapMode.NEAREST in self.enabled_snaps and not best_snap.active:
                        sax, say = self.camera.world_to_screen(p_a[0], p_a[1])
                        sbx, sby = self.camera.world_to_screen(p_b[0], p_b[1])

                        # Projecao do ponto do cursor no segmento de tela
                        dx = sbx - sax
                        dy = sby - say
                        len_sq = dx * dx + dy * dy
                        if len_sq > 1e-6:
                            t = max(0.0, min(1.0, ((cursor_screen_x - sax) * dx + (cursor_screen_y - say) * dy) / len_sq))
                            proj_sx = sax + t * dx
                            proj_sy = say + t * dy
                            d_near_px = math.hypot(proj_sx - cursor_screen_x, proj_sy - cursor_screen_y)

                            if d_near_px <= tol and d_near_px < best_snap.distance_px:
                                nwx, nwy = self.camera.screen_to_world(proj_sx, proj_sy)
                                best_snap = SnapResult(
                                    active=True,
                                    snap_type=SnapMode.NEAREST,
                                    world_pos=(nwx, nwy),
                                    screen_pos=(proj_sx, proj_sy),
                                    distance_px=d_near_px,
                                    entity_id=ent.entity_id,
                                )

        self.current_snap = best_snap
        return best_snap

    # -------------------------------------------------------------------------
    # MEDIÇÕES DA RÉGUA EM TEMPO REAL
    # -------------------------------------------------------------------------
    def get_ruler_measurement(self, current_world_pos: tuple[float, float]) -> dict[str, Any]:
        """Calcula medições em tempo real para as ferramentas de régua (Distância/Azimute e Área)."""
        res: dict[str, Any] = {
            "mode": self.active_tool.value,
            "has_measurement": False,
        }

        if self.active_tool == CadTool.RULER_DISTANCE_AZIMUTH:
            if len(self.active_ruler_points) >= 1:
                start_p = self.active_ruler_points[-1]
                end_p = current_world_pos
                dist = calculate_horizontal_distance(start_p[0], start_p[1], end_p[0], end_p[1])
                az = calculate_azimuth(start_p[0], start_p[1], end_p[0], end_p[1])
                delta_x = end_p[0] - start_p[0]
                delta_y = end_p[1] - start_p[1]

                res.update({
                    "has_measurement": True,
                    "distance_m": dist,
                    "azimuth_deg": az,
                    "azimuth_str": format_dms(az, 1),
                    "delta_east_m": delta_x,
                    "delta_north_m": delta_y,
                    "from_point": start_p,
                    "to_point": end_p,
                })

        elif self.active_tool == CadTool.RULER_AREA:
            pts = list(self.active_ruler_points)
            if current_world_pos not in pts:
                pts.append(current_world_pos)

            if len(pts) >= 3:
                area_m2, perim_m = polygon_area_and_perimeter(pts)
                res.update({
                    "has_measurement": True,
                    "area_m2": area_m2,
                    "area_ha": area_m2 / 10000.0,
                    "perimeter_m": perim_m,
                    "num_vertices": len(pts),
                    "polygon_points": pts,
                })

        return res


# =============================================================================
# COMPONENTE DE VIEWPORT DEARPYGUI
# =============================================================================

class DearPyGuiCadViewport:
    """Implementa o painel de desenho e controle da Viewport CAD usando DearPyGui."""

    def __init__(self, model: CadViewportModel | None = None):
        self.model = model or CadViewportModel()
        self.is_panning = False
        self.last_mouse_pos = (0.0, 0.0)
        self.cursor_world_x = 0.0
        self.cursor_world_y = 0.0

        # Identificadores de widgets DearPyGui
        self.tag_drawlist = "cad_viewport_drawlist"
        self.tag_status_coords = "cad_status_coords"
        self.tag_status_measure = "cad_status_measure"
        self.tag_status_snap = "cad_status_snap"
        self.tag_status_tool = "cad_status_tool"
        self.tag_layer_table = "cad_layer_table"

    def build_ui(self, parent: str | int | None = None) -> None:
        """Cria e organiza os widgets DearPyGui para a Viewport e controles."""
        import dearpygui.dearpygui as dpg

        with dpg.group(horizontal=True, parent=parent):
            # Barra de Ferramentas Vertical Lateral
            with dpg.child_window(width=48, autosize_y=True):
                dpg.add_button(label="[Sel]", width=36, height=36, callback=lambda: self.set_tool(CadTool.SELECT))
                dpg.add_button(label="[Pan]", width=36, height=36, callback=lambda: self.set_tool(CadTool.PAN))
                dpg.add_separator()
                dpg.add_button(label="[ZE]", width=36, height=36, callback=lambda: self.zoom_extents_callback())
                dpg.add_separator()
                dpg.add_button(label="[Dst]", width=36, height=36, callback=lambda: self.set_tool(CadTool.RULER_DISTANCE_AZIMUTH))
                dpg.add_button(label="[Area]", width=36, height=36, callback=lambda: self.set_tool(CadTool.RULER_AREA))
                dpg.add_separator()
                dpg.add_button(label="[Pto]", width=36, height=36, callback=lambda: self.set_tool(CadTool.DRAW_POINT))
                dpg.add_button(label="[Lin]", width=36, height=36, callback=lambda: self.set_tool(CadTool.DRAW_LINE))

            # Viewport Central (Canvas)
            with dpg.child_window(tag="cad_viewport_container", autosize_x=True, autosize_y=True):
                dpg.add_drawlist(
                    tag=self.tag_drawlist,
                    width=int(self.model.camera.width),
                    height=int(self.model.camera.height),
                )

        # Registra handlers de mouse da viewport
        with dpg.handler_registry():
            dpg.add_mouse_wheel_handler(callback=self._on_mouse_wheel)
            dpg.add_mouse_move_handler(callback=self._on_mouse_move)
            dpg.add_mouse_drag_handler(button=dpg.mvMouseButton_Middle, callback=self._on_mouse_drag)
            dpg.add_mouse_click_handler(button=dpg.mvMouseButton_Left, callback=self._on_mouse_click_left)
            dpg.add_mouse_click_handler(button=dpg.mvMouseButton_Right, callback=self._on_mouse_click_right)

    def set_tool(self, tool: CadTool) -> None:
        """Altera a ferramenta operacional ativa."""
        self.model.active_tool = tool
        self.model.active_ruler_points.clear()
        self.model.drawing_points.clear()
        self.render()
        self._update_status_bar()

    def zoom_extents_callback(self) -> None:
        """Enquadra todo o desenho e redesenha."""
        if self.model.zoom_extents():
            self.render()
            self._update_status_bar()

    def _on_mouse_wheel(self, sender: Any, app_data: float) -> None:
        """Trata o zoom com a roda do mouse centralizado no cursor."""
        import dearpygui.dearpygui as dpg
        if not dpg.is_item_hovered("cad_viewport_container"):
            return

        mouse_x, mouse_y = dpg.get_mouse_pos(local=False)
        viewport_pos = dpg.get_item_pos("cad_viewport_container")
        local_sx = mouse_x - viewport_pos[0]
        local_sy = mouse_y - viewport_pos[1]

        zoom_factor = 1.15 if app_data > 0 else (1.0 / 1.15)
        self.model.camera.zoom_at_screen_pos(local_sx, local_sy, zoom_factor)
        self.render()
        self._update_status_bar()

    def _on_mouse_drag(self, sender: Any, app_data: Sequence[float]) -> None:
        """Panorâmica via botão do meio ou modo PAN."""
        import dearpygui.dearpygui as dpg
        if not dpg.is_item_hovered("cad_viewport_container"):
            return

        dsx = app_data[1]  # delta X
        dsy = app_data[2]  # delta Y
        self.model.camera.pan_screen_delta(dsx, dsy)
        self.render()
        self._update_status_bar()

    def _on_mouse_move(self, sender: Any, app_data: Sequence[float]) -> None:
        """Movimento do mouse: snap magnético, barra de status e preview de medições."""
        import dearpygui.dearpygui as dpg
        if not dpg.is_item_hovered("cad_viewport_container"):
            return

        viewport_pos = dpg.get_item_pos("cad_viewport_container")
        local_sx = app_data[0] - viewport_pos[0]
        local_sy = app_data[1] - viewport_pos[1]

        # Snap magnético
        snap = self.model.compute_snap(local_sx, local_sy)
        if snap.active:
            self.cursor_world_x = snap.world_pos[0]
            self.cursor_world_y = snap.world_pos[1]
        else:
            wx, wy = self.model.camera.screen_to_world(local_sx, local_sy)
            self.cursor_world_x = wx
            self.cursor_world_y = wy

        self._update_status_bar()
        self.render()

    def _on_mouse_click_left(self, sender: Any, app_data: Any) -> None:
        """Clique esquerdo: inserção de pontos da régua, vértices de desenho ou seleção."""
        import dearpygui.dearpygui as dpg
        if not dpg.is_item_hovered("cad_viewport_container"):
            return

        current_pt = (self.cursor_world_x, self.cursor_world_y)

        if self.model.active_tool == CadTool.RULER_DISTANCE_AZIMUTH:
            if len(self.model.active_ruler_points) == 0:
                self.model.active_ruler_points.append(current_pt)
            else:
                self.model.active_ruler_points.append(current_pt)
                # Mantem o ultimo como base para medicao continua em cadeia
                if len(self.model.active_ruler_points) > 2:
                    self.model.active_ruler_points.pop(0)

        elif self.model.active_tool == CadTool.RULER_AREA:
            self.model.active_ruler_points.append(current_pt)

        elif self.model.active_tool == CadTool.DRAW_POINT:
            self.model.add_point_entity(current_pt[0], current_pt[1], layer_name="VERTICES")

        elif self.model.active_tool == CadTool.DRAW_LINE:
            if len(self.model.drawing_points) == 0:
                self.model.drawing_points.append(current_pt)
            else:
                p_start = self.model.drawing_points.pop(0)
                self.model.add_line_entity(p_start, current_pt, layer_name="0")

        self.render()
        self._update_status_bar()

    def _on_mouse_click_right(self, sender: Any, app_data: Any) -> None:
        """Clique direito: cancela ou encerra medição ativa / ferramenta."""
        self.model.active_ruler_points.clear()
        self.model.drawing_points.clear()
        self.render()
        self._update_status_bar()

    def _update_status_bar(self) -> None:
        """Atualiza a barra de status inferior com coordenadas UTM e medidas em tempo real."""
        import dearpygui.dearpygui as dpg

        if not dpg.does_item_exist(self.tag_status_coords):
            return

        coord_str = f"E: {self.cursor_world_x:,.3f} m  |  N: {self.cursor_world_y:,.3f} m"
        dpg.set_value(self.tag_status_coords, coord_str)

        # Informacoes da ferramenta de medicao
        measure_info = self.model.get_ruler_measurement((self.cursor_world_x, self.cursor_world_y))
        if measure_info.get("has_measurement"):
            if self.model.active_tool == CadTool.RULER_DISTANCE_AZIMUTH:
                m_str = f"Dist: {measure_info['distance_m']:.3f} m | Az: {measure_info['azimuth_str']} | dE: {measure_info['delta_east_m']:+.3f} | dN: {measure_info['delta_north_m']:+.3f}"
            elif self.model.active_tool == CadTool.RULER_AREA:
                m_str = f"Área: {measure_info['area_m2']:,.2f} m² ({measure_info['area_ha']:.4f} ha) | Perímetro: {measure_info['perimeter_m']:.2f} m"
            else:
                m_str = ""
        else:
            m_str = "Pronto."

        if dpg.does_item_exist(self.tag_status_measure):
            dpg.set_value(self.tag_status_measure, m_str)

        # Snap ativo
        if dpg.does_item_exist(self.tag_status_snap):
            snap_str = f"SNAP: {self.model.current_snap.snap_type.value}" if self.model.current_snap.active else "SNAP: LIVRE"
            dpg.set_value(self.tag_status_snap, snap_str)

    # -------------------------------------------------------------------------
    # RENDERIZAÇÃO NO DRAWLIST DO DEARPYGUI
    # -------------------------------------------------------------------------
    def render(self) -> None:
        """Desenha todas as geometrias CAD, régua interativa e marcador de snap."""
        import dearpygui.dearpygui as dpg

        if not dpg.does_item_exist(self.tag_drawlist):
            return

        dpg.delete_item(self.tag_drawlist, children_only=True)

        # 1. Desenha entidades CAD
        for ent in self.model.entities:
            lay = self.model.layers.get(ent.layer_name)
            if lay and not lay.visible:
                continue

            color = ent.color_rgb or (lay.color_rgb if lay else (255, 255, 255))
            thickness = ent.thickness or (lay.line_thickness if lay else 1.0)

            if ent.geom_type == "POINT" and ent.points:
                pt = ent.points[0]
                sx, sy = self.model.camera.world_to_screen(pt[0], pt[1])
                # Circulo do vertice
                dpg.draw_circle((sx, sy), radius=4.0, color=(*color, 255), fill=(*color, 80), thickness=1.5, parent=self.tag_drawlist)
                if ent.text:
                    dpg.draw_text((sx + 6, sy - 8), ent.text, size=13.0, color=(255, 255, 255, 220), parent=self.tag_drawlist)

            elif ent.geom_type in ("LINE", "POLYLINE") and len(ent.points) >= 2:
                for i in range(len(ent.points) - 1):
                    p1 = ent.points[i]
                    p2 = ent.points[i + 1]
                    s1 = self.model.camera.world_to_screen(p1[0], p1[1])
                    s2 = self.model.camera.world_to_screen(p2[0], p2[1])
                    dpg.draw_line(s1, s2, color=(*color, 255), thickness=thickness, parent=self.tag_drawlist)

            elif ent.geom_type == "POLYGON" and len(ent.points) >= 3:
                screen_pts = [self.model.camera.world_to_screen(p[0], p[1]) for p in ent.points]
                # Preenchimento suave semi-transparente
                dpg.draw_polygon(screen_pts, color=(*color, 255), fill=(*color, 35), thickness=thickness, parent=self.tag_drawlist)

        # 2. Desenha régua de medição ativa em tempo real
        if self.model.active_tool == CadTool.RULER_DISTANCE_AZIMUTH and len(self.model.active_ruler_points) >= 1:
            p_start = self.model.active_ruler_points[-1]
            p_end = (self.cursor_world_x, self.cursor_world_y)
            s_start = self.model.camera.world_to_screen(p_start[0], p_start[1])
            s_end = self.model.camera.world_to_screen(p_end[0], p_end[1])

            # Linha amarela tracejada de medicao
            dpg.draw_line(s_start, s_end, color=(255, 255, 0, 255), thickness=2.0, parent=self.tag_drawlist)
            dist = calculate_horizontal_distance(p_start[0], p_start[1], p_end[0], p_end[1])
            az = calculate_azimuth(p_start[0], p_start[1], p_end[0], p_end[1])
            mid_s = ((s_start[0] + s_end[0]) * 0.5, (s_start[1] + s_end[1]) * 0.5)
            dpg.draw_text(
                (mid_s[0] + 8, mid_s[1] - 8),
                f"{dist:.2f}m | {format_dms(az, 0)}",
                size=14.0,
                color=(255, 255, 0, 255),
                parent=self.tag_drawlist,
            )

        elif self.model.active_tool == CadTool.RULER_AREA and len(self.model.active_ruler_points) >= 1:
            pts = list(self.model.active_ruler_points) + [(self.cursor_world_x, self.cursor_world_y)]
            screen_pts = [self.model.camera.world_to_screen(p[0], p[1]) for p in pts]

            if len(screen_pts) >= 3:
                dpg.draw_polygon(screen_pts, color=(0, 255, 255, 255), fill=(0, 255, 255, 45), thickness=1.5, parent=self.tag_drawlist)
            elif len(screen_pts) == 2:
                dpg.draw_line(screen_pts[0], screen_pts[1], color=(0, 255, 255, 255), thickness=1.5, parent=self.tag_drawlist)

        # 3. Desenho de segmentos em construcao (DRAW_LINE)
        if self.model.active_tool == CadTool.DRAW_LINE and len(self.model.drawing_points) >= 1:
            p_start = self.model.drawing_points[0]
            s1 = self.model.camera.world_to_screen(p_start[0], p_start[1])
            s2 = self.model.camera.world_to_screen(self.cursor_world_x, self.cursor_world_y)
            dpg.draw_line(s1, s2, color=(255, 100, 100, 200), thickness=1.5, parent=self.tag_drawlist)

        # 4. Indicador visual de Snap Magnético no cursor
        if self.model.current_snap.active:
            sx, sy = self.model.current_snap.screen_pos
            stype = self.model.current_snap.snap_type

            if stype in (SnapMode.VERTEX, SnapMode.ENDPOINT):
                # Quadrado magnetico verde
                box_sz = 6.0
                dpg.draw_rectangle(
                    (sx - box_sz, sy - box_sz),
                    (sx + box_sz, sy + box_sz),
                    color=(0, 255, 0, 255),
                    thickness=2.0,
                    parent=self.tag_drawlist,
                )
            elif stype == SnapMode.MIDPOINT:
                # Triangulo magnetico ciano
                tri_pts = [(sx, sy - 7.0), (sx - 6.0, sy + 5.0), (sx + 6.0, sy + 5.0)]
                dpg.draw_polygon(tri_pts, color=(0, 255, 255, 255), thickness=2.0, parent=self.tag_drawlist)
            elif stype == SnapMode.NEAREST:
                # Ampulheta / ampulheta deitada
                h_sz = 5.0
                dpg.draw_line((sx - h_sz, sy - h_sz), (sx + h_sz, sy + h_sz), color=(255, 180, 0, 255), thickness=2.0, parent=self.tag_drawlist)
                dpg.draw_line((sx - h_sz, sy + h_sz), (sx + h_sz, sy - h_sz), color=(255, 180, 0, 255), thickness=2.0, parent=self.tag_drawlist)
