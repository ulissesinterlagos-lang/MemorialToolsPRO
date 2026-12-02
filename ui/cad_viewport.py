"""Módulo da Viewport CAD 2D interativa."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Sequence

from core.cad_engine import CadEngine
from core.cad_model import (
    ArcEntity,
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


def _hide_native_cursor() -> None:
    """Esconde o cursor nativo do SO (sobre o canvas o crosshair proprio e desenhado)."""
    try:
        ctypes.windll.user32.SetCursor(ctypes.c_void_p(0))
    except Exception:
        pass


def _show_native_cursor() -> None:
    """Restaura o cursor padrao do SO quando o cursor nao esta sobre o canvas."""
    try:
        hcur = ctypes.windll.user32.LoadCursorW(ctypes.c_void_p(0), ctypes.c_wchar_p("Arrow"))
        ctypes.windll.user32.SetCursor(hcur)
    except Exception:
        pass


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

    def pan_screen_delta(self, dsx: float, dsy: float) -> None:
        """Move o centro da câmera a partir de um deslocamento em pixels.

        No DearPyGui, Y cresce para baixo na tela; no mundo CAD/topográfico,
        Y cresce para cima. Por isso o sinal de dsy é invertido.
        """
        self.center_x -= float(dsx) / self.scale
        self.center_y += float(dsy) / self.scale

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
        self.polar_step_deg = 45.0
        self.grid_size = 10.0
        self.enabled_snaps = {SnapMode.VERTEX, SnapMode.ENDPOINT, SnapMode.MIDPOINT, SnapMode.CENTER, SnapMode.NODE}
        self.active_ruler_points: list[tuple[float, float]] = []
        self.drawing_points: list = []
        self.current_snap = SnapResult()
        self.cursor_world_pos: tuple[float, float] = (0.0, 0.0)
        self.cursor_drawlist_pos: tuple[float, float] = (0.0, 0.0)
        self.cursor_inside_canvas: bool = False
        self._setup_default_layers()

    @property
    def drawing(self) -> Drawing: return self.engine.drawing
    @property
    def entities(self) -> list[CadEntity]: return self.drawing.entities

    @property
    def layers(self) -> dict: return self.drawing.layers

    @property
    def selected_entity_ids(self) -> set: return self.engine.selected_entity_ids

    def add_layer(self, name, color_rgb=(255, 255, 255), line_thickness=1.0):
        return self.drawing.add_layer(name, color_rgb=color_rgb, line_thickness=line_thickness)

    def get_bounding_box(self):
        return self.drawing.get_bounding_box()

    def apply_ortho(self, base_pt, cursor):
        bx, by = base_pt[0], base_pt[1]
        cx, cy = cursor[0], cursor[1]
        dx, dy = cx - bx, cy - by
        if abs(dx) >= abs(dy): return (float(cx), float(by))
        return (float(bx), float(cy))

    def apply_grid_snap(self, cursor):
        gx, gy = float(cursor[0]), float(cursor[1])
        g = float(self.grid_size) or 10.0
        return (float(round(gx / g) * g), float(round(gy / g) * g))

    def apply_polar(self, base_pt, cursor):
        if not self.polar_enabled: return (float(cursor[0]), float(cursor[1]))
        bx, by = base_pt[0], base_pt[1]
        cx, cy = cursor[0], cursor[1]
        dist = math.hypot(cx - bx, cy - by)
        ang = math.degrees(math.atan2(cx - bx, cy - by)) % 360.0
        step = float(self.polar_step_deg) or 45.0
        snapped = round(ang / step) * step
        rad = math.radians(snapped)
        return (float(bx + dist * math.cos(rad)), float(by + dist * math.sin(rad)))

    def get_ruler_measurement(self, current_world_pos) -> dict:
        mode = self.active_tool.value
        result = {"mode": mode, "has_measurement": False}
        if mode == CadTool.RULER_DISTANCE_AZIMUTH.value:
            pts = list(self.active_ruler_points)
            if pts:
                base = pts[0]
                de = current_world_pos[0] - base[0]
                dn = current_world_pos[1] - base[1]
                dist = math.hypot(de, dn)
                az = math.degrees(math.atan2(de, dn)) % 360.0
                deg = int(az)
                minu = int((az - deg) * 60)
                sec = int(((az - deg) * 60 - minu) * 60)
                result.update({
                    "has_measurement": True,
                    "distance_m": dist,
                    "azimuth_deg": az,
                    "azimuth_str": f"{deg}°{minu:02d}'{sec:02d}",
                    "delta_east_m": de,
                    "delta_north_m": dn,
                })
            return result
        if mode == CadTool.RULER_AREA.value:
            poly = [(float(p[0]), float(p[1])) for p in self.active_ruler_points] + [(float(current_world_pos[0]), float(current_world_pos[1]))]
            if len(poly) >= 3:
                area = abs(self._polygon_area(poly)) / 2.0
                perim = 0.0
                n = len(poly)
                for i in range(n):
                    perim += math.hypot(poly[(i + 1) % n][0] - poly[i][0], poly[(i + 1) % n][1] - poly[i][1])
                result.update({
                    "has_measurement": True,
                    "area_m2": area,
                    "area_ha": area / 10000.0,
                    "perimeter_m": perim,
                })
            return result
        return result

    @staticmethod
    def _polygon_area(poly) -> float:
        n = len(poly)
        s = 0.0
        for i in range(n):
            x1, y1 = poly[i][0], poly[i][1]
            x2, y2 = poly[(i + 1) % n][0], poly[(i + 1) % n][1]
            s += x1 * y2 - x2 * y1
        return s

    def export_png(self, filepath, dpi: int = 150) -> None:
        from core.cad_io import export_view_to_png
        export_view_to_png(self.drawing, filepath, dpi)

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


class DearPyGuiCadViewport:
    def __init__(self, model: CadViewportModel):
        self.model = model
        self.tag_drawlist = "cad_viewport_drawlist"
        self.tag_status_coords = "cad_status_coords"
        self.tag_status_measure = "cad_status_measure"
        self.tag_status_snap = "cad_status_snap"
        self.tag_status_command = "cad_status_command"
        self.tag_cmd_input = "cad_cmd_input"
        self.tag_layers_list = "cad_layers_list"
        self.tag_toolbar = "cad_toolbar"
        self.tag_menu_bar = "cad_menu_bar"
        self.tag_main_window = "cad_main_window"
        self.tag_sidebar = "cad_sidebar"
        self.tag_canvas_window = "cad_canvas_window"

    def _on_key_escape(self, sender, app_data):
        """Cancela o comando ativo quando ESC é pressionado."""
        dpg = _get_dpg()
        if not dpg:
            return
        if self.model.engine.active_command:
            self.model.engine.cancel()
            self.render()
            self._refresh_layers_list()
            # Clear command input
            if dpg.does_item_exist(self.tag_cmd_input):
                dpg.set_value(self.tag_cmd_input, "")
        # Re-focus command input
        try:
            dpg.set_focus(self.tag_cmd_input)
        except Exception:
            pass

    def resize(self, width, height):
        self.model.camera.width, self.model.camera.height = width, height
        dpg = _get_dpg()
        if not dpg:
            return
        # O drawlist usa width=-1 / height=-1 e acompanha automaticamente o
        # child_window pai. Apenas ajustamos a altura do canvas_window para
        # acompanhar a viewport. Nao forçar tamanho fixo no drawlist para nao
        # quebrar o layout responsivo.
        if dpg.does_item_exist(self.tag_canvas_window):
            dpg.configure_item(self.tag_canvas_window, height=int(height))
        self.render()

    def resize(self, width, height):
        dpg = _get_dpg()
        if not dpg:
            return

        vp_w = int(width)
        vp_h = int(height)

        sidebar_w = getattr(self, "_sidebar_w", 260)
        menu_h = getattr(self, "_menu_h", 25)
        toolbar_h = getattr(self, "_toolbar_h", 35)
        status_h = getattr(self, "_status_h", 45)
        cmd_h = getattr(self, "_cmd_h", 30)

        canvas_w = max(100, vp_w - sidebar_w - 10)
        canvas_h = max(
            100,
            vp_h - menu_h - toolbar_h - status_h - cmd_h - 15,
        )

        try:
            if dpg.does_item_exist(self.tag_main_window):
                dpg.configure_item(
                    self.tag_main_window,
                    width=vp_w,
                    height=vp_h,
                )
        except Exception:
            pass

        try:
            if dpg.does_item_exist(self.tag_canvas_window):
                dpg.configure_item(
                    self.tag_canvas_window,
                    width=canvas_w,
                    height=canvas_h,
                )
        except Exception:
            pass

        self._update_camera_from_drawlist(dpg)
        self.render()

    def _update_camera_from_drawlist(self, dpg) -> None:
        """Sincroniza a câmera com o retângulo real do drawlist."""
        if not dpg.does_item_exist(self.tag_drawlist):
            return

        try:
            rect_min = dpg.get_item_rect_min(self.tag_drawlist)
            rect_max = dpg.get_item_rect_max(self.tag_drawlist)
        except Exception:
            return

        if not rect_min or not rect_max:
            return

        width = float(rect_max[0]) - float(rect_min[0])
        height = float(rect_max[1]) - float(rect_min[1])

        if width >= 10.0 and height >= 10.0:
            self.model.camera.width = width
            self.model.camera.height = height

    def _get_canvas_local_mouse_pos(self, dpg) -> tuple[float, float] | None:
        """Retorna a posicao do mouse em coordenadas locais do canvas (drawlist).

        Estrategia:
          1. `get_mouse_pos()` devolve coordenadas absolutas na area do viewport (0,0 = canto
             superior esquerdo da janela da aplicacao).
          2. `get_item_rect_min(tag_canvas_window)` devolve o canto superior esquerdo do
             canvas dentro da viewport. A subtracao resulta na posicao local relativa ao
             canto do canvas.
          3. Fallback: se `get_item_rect_min` falhar ou retornar (0,0) invalido, tentar
             usar a posicao do drawlist diretamente.
        """
        abs_pos = dpg.get_mouse_pos()
        if not abs_pos or len(abs_pos) < 2:
            return None

        ref = None
        # Tentar o child_window do canvas primeiro (posicao mais confiavel dentro da janela)
        if dpg.does_item_exist(self.tag_canvas_window):
            try:
                ref = dpg.get_item_rect_min(self.tag_canvas_window)
            except Exception:
                ref = None
        # Fallback para o drawlist se o child_window nao estiver disponivel
        if (not ref or len(ref) < 2) and dpg.does_item_exist(self.tag_drawlist):
            try:
                ref = dpg.get_item_rect_min(self.tag_drawlist)
            except Exception:
                ref = None
        if not ref or len(ref) < 2:
            return None

        ref_x, ref_y = float(ref[0]), float(ref[1])
        local_x = float(abs_pos[0]) - ref_x
        local_y = float(abs_pos[1]) - ref_y

        # Sanitize: coordenadas locais nao podem ser negativas (fora do canvas)
        # Se forem, o mouse esta fora da area de desenho; retornar None para nao desenhar
        # crosshair em posicao invalida.
        if local_x < 0 or local_y < 0:
            return None

        return local_x, local_y

    def _get_canvas_local_mouse_pos(
        self,
        dpg,
    ) -> tuple[float, float] | None:
        """Retorna a posição do mouse relativa ao canto superior esquerdo do drawlist.

        O crosshair é desenhado no drawlist; portanto, o drawlist é a única
        referência correta para conversão tela <-> mundo.
        """
        if not dpg.does_item_exist(self.tag_drawlist):
            return None

        try:
            rect_min = dpg.get_item_rect_min(self.tag_drawlist)
            rect_max = dpg.get_item_rect_max(self.tag_drawlist)
        except Exception:
            return None

        if not rect_min or not rect_max:
            return None

        if len(rect_min) < 2 or len(rect_max) < 2:
            return None

        mouse_pos = dpg.get_mouse_pos()

        if not mouse_pos or len(mouse_pos) < 2:
            return None

        local_x = float(mouse_pos[0]) - float(rect_min[0])
        local_y = float(mouse_pos[1]) - float(rect_min[1])

        draw_w = float(rect_max[0]) - float(rect_min[0])
        draw_h = float(rect_max[1]) - float(rect_min[1])

        if local_x < 0.0 or local_y < 0.0:
            return None

        if local_x > draw_w or local_y > draw_h:
            return None

        return local_x, local_y

    def _sync_native_cursor(self, dpg) -> None:
        """Esconde o cursor nativo do SO sobre o canvas (crosshair próprio) e o mostra fora dele.

        Menus, barras de ferramentas e linha de comando continuam usando o cursor nativo.
        """
        try:
            focused = None
            try:
                focused = dpg.get_focused_item()
            except Exception:
                focused = None
            in_command_input = focused is not None and str(focused) == str(self.tag_cmd_input)
            over_canvas = dpg.is_item_hovered(self.tag_drawlist)
            if over_canvas and not in_command_input:
                _hide_native_cursor()
            elif not over_canvas and not in_command_input:
                _show_native_cursor()
        except Exception:
            pass

    def _get_mouse_cursor_constants(self, dpg) -> tuple[int, int] | None:
        none_cursor = getattr(dpg, "MOUSE_CURSOR_NONE", None)
        arrow_cursor = getattr(dpg, "MOUSE_CURSOR_ARROW", None)

        if none_cursor is None:
            none_cursor = getattr(dpg, "mvMouseCursor_None", None)

        if arrow_cursor is None:
            arrow_cursor = getattr(dpg, "mvMouseCursor_Arrow", None)

        if none_cursor is None or arrow_cursor is None:
            return None

        return int(none_cursor), int(arrow_cursor)

    def _hide_native_cursor(self, dpg) -> None:
        constants = self._get_mouse_cursor_constants(dpg)
        if constants is None:
            return

        none_cursor, _ = constants

        try:
            dpg.set_mouse_cursor(none_cursor)
        except Exception:
            pass

    def _show_native_cursor(self, dpg) -> None:
        constants = self._get_mouse_cursor_constants(dpg)
        if constants is None:
            return

        _, arrow_cursor = constants

        try:
            dpg.set_mouse_cursor(arrow_cursor)
        except Exception:
            pass

    def _sync_native_cursor(self, dpg) -> None:
        """Oculta o cursor nativo sobre o canvas e o restaura fora dele."""
        try:
            over_canvas = dpg.is_item_hovered(self.tag_drawlist)

            if over_canvas:
                self._hide_native_cursor(dpg)
            else:
                self._show_native_cursor(dpg)
        except Exception:
            pass

    def build_ui(self, parent=None):
        dpg = _get_dpg()
        if not dpg: return

        # Tag constants
        self.tag_main_window = "cad_main_window"
        self.tag_sidebar = "cad_sidebar"
        self.tag_canvas_window = "cad_canvas_window"

        vp_w = dpg.get_viewport_client_width()
        vp_h = dpg.get_viewport_client_height()
        sidebar_w = 260
        menu_h = 25
        toolbar_h = 35
        status_h = 45
        cmd_h = 30

        # Canvas dimensions (initial; will be recalculated on resize)
        canvas_w = max(100, vp_w - sidebar_w - 10)
        canvas_h = max(100, vp_h - menu_h - toolbar_h - status_h - cmd_h - 15)

        # Criar janela principal que ocupa toda a viewport
        # Usar width=-1/height=-1 para que o DearPyGui ajuste a janela a qualquer
        # resolucao, evitando corte de conteudo quando maximizada.
        with dpg.window(
            tag=self.tag_main_window,
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_collapse=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            menubar=True,
            width=int(vp_w),
            height=int(vp_h),
        ):
            # Menu Bar
            with dpg.menu_bar(tag=self.tag_menu_bar):
                with dpg.menu(label="Arquivo"):
                    dpg.add_menu_item(label="Novo Projeto", callback=self._on_new_project)
                    dpg.add_menu_item(label="Abrir DXF...", callback=self._on_open_dxf)
                    dpg.add_menu_item(label="Salvar DXF...", callback=self._on_save_dxf)
                    dpg.add_menu_item(label="Salvar Projeto (.json)...", callback=self._on_save_project)
                    dpg.add_menu_item(label="Abrir Projeto (.json)...", callback=self._on_open_project)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Exportar PNG...", callback=self._on_export_png)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Sair", callback=lambda: dpg.stop_dearpygui())

                with dpg.menu(label="Desenho"):
                    dpg.add_menu_item(label="Linha (L)", callback=lambda: self._start_tool("LINE"))
                    dpg.add_menu_item(label="Polilinha (PL)", callback=lambda: self._start_tool("PLINE"))
                    dpg.add_menu_item(label="Ponto (PO)", callback=lambda: self._start_tool("POINT"))
                    dpg.add_menu_item(label="Círculo (C)", callback=lambda: self._start_tool("CIRCLE"))
                    dpg.add_menu_item(label="Retângulo (REC)", callback=lambda: self._start_tool("RECTANGLE"))
                    dpg.add_menu_item(label="Texto (T)", callback=lambda: self._start_tool("TEXT"))
                    dpg.add_menu_item(label="Arco (A)", callback=lambda: self._start_tool("ARC"))
                    dpg.add_menu_item(label="XLINE", callback=lambda: self._start_tool("XLINE"))
                    dpg.add_menu_item(label="RAY", callback=lambda: self._start_tool("RAY"))
                    dpg.add_menu_item(label="Polígono", callback=lambda: self._start_tool("POLYGON"))
                    dpg.add_menu_item(label="Elipse", callback=lambda: self._start_tool("ELLIPSE"))

                with dpg.menu(label="Editar"):
                    dpg.add_menu_item(label="Mover (M)", callback=lambda: self._start_tool("MOVE"))
                    dpg.add_menu_item(label="Copiar (CO)", callback=lambda: self._start_tool("COPY"))
                    dpg.add_menu_item(label="Girar (RO)", callback=lambda: self._start_tool("ROTATE"))
                    dpg.add_menu_item(label="Escala (SC)", callback=lambda: self._start_tool("SCALE"))
                    dpg.add_menu_item(label="Espelhar (MI)", callback=lambda: self._start_tool("MIRROR"))
                    dpg.add_menu_item(label="Deslocar (O)", callback=lambda: self._start_tool("OFFSET"))
                    dpg.add_menu_item(label="Aparar (TR)", callback=lambda: self._start_tool("TRIM"))
                    dpg.add_menu_item(label="Estender (EX)", callback=lambda: self._start_tool("EXTEND"))
                    dpg.add_menu_item(label="Apagar (E)", callback=lambda: self._start_tool("ERASE"))
                    dpg.add_menu_item(label="Explodir (X)", callback=lambda: self._start_tool("EXPLODE"))
                    dpg.add_separator()
                    dpg.add_menu_item(label="Desfazer (Ctrl+Z)", callback=self._on_undo)
                    dpg.add_menu_item(label="Refazer (Ctrl+Y)", callback=self._on_redo)

                with dpg.menu(label="Topografia"):
                    dpg.add_menu_item(label="Importar Pontos...", callback=self._on_import_points)
                    dpg.add_menu_item(label="Importar DXF/SHP/GPKG...", callback=self._on_import_vector)
                    dpg.add_menu_item(label="Planilha SIGEF (.ods)...", callback=self._on_sigef)
                    dpg.add_menu_item(label="Memorial Descritivo...", callback=self._on_memorial)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Poligonal (ABNT NBR 13133)...", callback=self._on_traverse)
                    dpg.add_menu_item(label="Desmembramento/Parcelamento...", callback=self._on_subdivision)
                    dpg.add_separator()
                    dpg.add_menu_item(label="MDT e Curvas de Nível...", callback=self._on_mdt)
                    dpg.add_menu_item(label="Volumes (Corte/Aterro)...", callback=self._on_earthwork)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Gerar Prancha Técnica ABNT...", callback=self._on_export_sheet)

                with dpg.menu(label="Visualizar"):
                    dpg.add_menu_item(label="Zoom Extents (Z E)", callback=self._on_zoom_extents)
                    dpg.add_menu_item(label="Zoom Janela", callback=lambda: self._start_tool("ZOOM_WINDOW"))
                    dpg.add_menu_item(label="Zoom Anterior", callback=self._on_zoom_previous)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Ortho (F8)", callback=self._toggle_ortho)
                    dpg.add_menu_item(label="Grid Snap (F9)", callback=self._toggle_grid_snap)
                    dpg.add_menu_item(label="Polar (F10)", callback=self._toggle_polar)
                    dpg.add_separator()
                    dpg.add_menu_item(label="Camadas...", callback=self._toggle_layers_panel)

            # Toolbar
            with dpg.group(tag=self.tag_toolbar, horizontal=True):
                dpg.add_button(label="Linha", callback=lambda: self._start_tool("LINE"), width=60)
                dpg.add_button(label="Polilinha", callback=lambda: self._start_tool("PLINE"), width=70)
                dpg.add_button(label="Ponto", callback=lambda: self._start_tool("POINT"), width=60)
                dpg.add_button(label="Círculo", callback=lambda: self._start_tool("CIRCLE"), width=60)
                dpg.add_button(label="Retângulo", callback=lambda: self._start_tool("RECTANGLE"), width=70)
                dpg.add_button(label="Arco", callback=lambda: self._start_tool("ARC"), width=55)
                dpg.add_button(label="Texto", callback=lambda: self._start_tool("TEXT"), width=55)
                dpg.add_separator()
                dpg.add_button(label="Mover", callback=lambda: self._start_tool("MOVE"), width=60)
                dpg.add_button(label="Copiar", callback=lambda: self._start_tool("COPY"), width=60)
                dpg.add_button(label="Apagar", callback=lambda: self._start_tool("ERASE"), width=60)
                dpg.add_button(label="Aparar", callback=lambda: self._start_tool("TRIM"), width=60)
                dpg.add_separator()
                dpg.add_button(label="Desfazer", callback=self._on_undo, width=70)
                dpg.add_button(label="Refazer", callback=self._on_redo, width=70)
                dpg.add_separator()
                dpg.add_checkbox(label="Ortho (F8)", tag="tb_ortho", callback=self._toggle_ortho)
                dpg.add_checkbox(label="Grid (F9)", tag="tb_grid", callback=self._toggle_grid_snap)
                dpg.add_checkbox(label="Polar (F10)", tag="tb_polar", callback=self._toggle_polar)

            # Main content area: Sidebar + Canvas
            # Usar group horizontal com width=-1 para preencher toda a largura da janela.
            with dpg.group(horizontal=True, width=-1):
                # Sidebar (Layers Panel) - largura fixa de 260px
                with dpg.child_window(
                    tag=self.tag_sidebar,
                    width=sidebar_w,
                    border=True,
                    no_scrollbar=False,
                    menubar=False,
                ):
                    dpg.add_text("Camadas", tag="layers_title")
                    dpg.add_separator()
                    dpg.add_listbox(
                        tag=self.tag_layers_list,
                        items=["0", "PERIMETRO", "VERTICES", "COTAS"],
                        num_items=15,
                        callback=self._on_layer_select,
                        width=-1,
                    )
                    dpg.add_spacer(height=5)
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="Nova Camada", callback=self._on_new_layer, width=-1)
                    dpg.add_spacer(height=5)
                    dpg.add_checkbox(label="Visível", tag="layer_visible_cb", callback=self._on_layer_visibility)
                    dpg.add_checkbox(label="Bloqueada", tag="layer_locked_cb", callback=self._on_layer_lock)
                    dpg.add_color_edit(
                        label="Cor", tag="layer_color_ed", no_alpha=True, width=200,
                        callback=self._on_layer_color_change
                    )

                # Canvas Area - drawlist ocupa todo o espaço disponível
                # Largura fixa calculada (viewport - sidebar - margem) para nao
                # depender de comportamento "auto" do DearPyGui com valores -1.
                with dpg.child_window(
                    tag=self.tag_canvas_window,
                    width=canvas_w,
                    height=canvas_h,
                    border=False,
                    no_scrollbar=True,
                    no_scroll_with_mouse=True,
                ):
                    # Drawlist for CAD rendering
                    # Largura/altura explicitas (mesmo valor do child_window pai).
                    with dpg.drawlist(
                        tag=self.tag_drawlist,
                        width=-1,
                        height=-1,
                    ):
                        pass
                    # Mouse handlers for canvas
                    with dpg.item_handler_registry(tag="canvas_handler_reg") as handler:
                        dpg.add_item_clicked_handler(callback=self._on_canvas_click)
                        dpg.add_item_deactivated_handler(callback=self._on_canvas_release)
                        dpg.add_item_hover_handler(callback=self._on_canvas_hover)
                        dpg.add_item_scroll_handler(callback=self._on_canvas_scroll)
                    dpg.bind_item_handler_registry(self.tag_drawlist, "canvas_handler_reg")

                # O arraste do mouse é um evento global no Dear PyGui e deve
                # ser registrado em handler_registry, não em item_handler_registry.
                with dpg.handler_registry(tag="cad_global_mouse_handler"):
                    dpg.add_mouse_drag_handler(
                        button=dpg.mvMouseButton_Middle,
                        threshold=1,
                        callback=self._on_canvas_drag,
                    )

            # Status Bar - sempre visível no rodapé
            with dpg.group(tag="status_bar_group", horizontal=True, width=-1):
                dpg.add_text("X: 0.000  Y: 0.000  Z: 0.000", tag=self.tag_status_coords)
                dpg.add_spacer(width=20)
                dpg.add_text("", tag=self.tag_status_measure)
                dpg.add_spacer(width=20)
                dpg.add_text("Snap: NONE", tag=self.tag_status_snap)
                dpg.add_spacer(width=20)
                dpg.add_text("Comando: ", tag=self.tag_status_command)

            # Command Line - sempre visível na parte inferior
            # width=-1 para ocupar toda a largura disponível.
            with dpg.group(horizontal=True, width=-1):
                dpg.add_text(">", color=(200, 200, 200))
                dpg.add_input_text(
                    tag=self.tag_cmd_input,
                    width=-1,
                    on_enter=True,
                    callback=self._on_command_enter,
                    hint="Digite comando (L, PL, C, PO, M, CO, RO, SC, MI, O, TR, EX, E, U, ZE)...",
                )

        # Store dimensions for resize callback
        self._sidebar_w = sidebar_w
        self._menu_h = menu_h
        self._toolbar_h = toolbar_h
        self._status_h = status_h
        self._cmd_h = cmd_h

        # Initial render
        self.render()

        # Render callback for continuous updates (cursor follow, snap preview)
        try:
            dpg.set_frame_callback(dpg.get_frame_count() + 1, self._on_frame)
        except Exception:
            pass

        # Give focus to command input
        try:
            dpg.set_focus(self.tag_cmd_input)
        except Exception:
            pass

    def _on_frame(self, sender, app_data):
        """Callback executado a cada frame para atualização contínua do cursor e snap."""
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_canvas_window):
            return

        # Re-agendar para o próximo frame (renderização contínua)
        try:
            dpg.set_frame_callback(dpg.get_frame_count() + 1, self._on_frame)
        except Exception:
            pass

        self._update_camera_from_drawlist(dpg)

        # Verificar tecla ESC para cancelar comando ativo
        try:
            if dpg.is_key_pressed(dpg.mvKey_Escape):
                if self.model.engine.active_command:
                    self.model.engine.cancel()
                    self.model.drawing_points = []
                    self.render()
                    self._refresh_layers_list()
                    # Clear command input
                    if dpg.does_item_exist(self.tag_cmd_input):
                        dpg.set_value(self.tag_cmd_input, "")
                # Re-focus command input
                try:
                    dpg.set_focus(self.tag_cmd_input)
                except Exception:
                    pass
        except Exception:
            pass

        # Atualizar prompt do comando ativo
        prompt = self.model.engine.prompt if self.model.engine else "Comando:"
        if dpg.does_item_exist(self.tag_status_command):
            dpg.set_value(self.tag_status_command, f"Comando: {prompt}")

        # Atualizar cursor e snap baseado na posição do mouse sobre o canvas
        if dpg.is_item_hovered(self.tag_drawlist):
            # Coordenadas locais absolutas do mouse no canvas (crosshair sem deslocamento)
            local = self._get_canvas_local_mouse_pos(dpg)
            if local is not None:
                local_x, local_y = local

                # Armazenar posição local do mouse relativa ao canvas (para crosshair sem deslocamento)
                self.model.cursor_drawlist_pos = (local_x, local_y)

                world_x, world_y = self.model.camera.screen_to_world(local_x, local_y)
                self.model.cursor_world_pos = (world_x, world_y)

                if dpg.does_item_exist(self.tag_status_coords):
                    dpg.set_value(self.tag_status_coords, f"X: {world_x:.3f}  Y: {world_y:.3f}  Z: 0.000")

                snap = self.model.compute_snap(local_x, local_y)
                if snap.active:
                    if dpg.does_item_exist(self.tag_status_snap):
                        dpg.set_value(self.tag_status_snap, f"Snap: {snap.snap_type}")
                    self.model.cursor_world_pos = (snap.world_pos[0], snap.world_pos[1])
                else:
                    if dpg.does_item_exist(self.tag_status_snap):
                        dpg.set_value(self.tag_status_snap, "Snap: NONE")

        # Esconder cursor nativo sobre o canvas (crosshair proprio) e sincronizar estado
        self._sync_native_cursor(dpg)

        self.render()

        if dpg.is_item_hovered(self.tag_drawlist):
            local = self._get_canvas_local_mouse_pos(dpg)

            if local is not None:
                local_x, local_y = local
                self._update_cursor_from_drawlist(
                    dpg,
                    local_x,
                    local_y,
                )

                snap = self.model.compute_snap(local_x, local_y)

                if snap.active:
                    self.model.cursor_world_pos = (
                        snap.world_pos[0],
                        snap.world_pos[1],
                    )

                    if dpg.does_item_exist(self.tag_status_snap):
                        dpg.set_value(
                            self.tag_status_snap,
                            f"Snap: {snap.snap_type}",
                        )
                else:
                    if dpg.does_item_exist(self.tag_status_snap):
                        dpg.set_value(
                            self.tag_status_snap,
                            "Snap: NONE",
                        )
        else:
            self.model.cursor_inside_canvas = False

        self._sync_native_cursor(dpg)
        self.render()

    def _update_cursor_from_drawlist(
        self,
        dpg,
        local_x: float | None = None,
        local_y: float | None = None,
    ) -> None:
        if local_x is None or local_y is None:
            local = self._get_canvas_local_mouse_pos(dpg)

            if local is None:
                self.model.cursor_inside_canvas = False
                return

            local_x, local_y = local

        self.model.cursor_drawlist_pos = (
            float(local_x),
            float(local_y),
        )
        self.model.cursor_inside_canvas = True

        world_x, world_y = self.model.camera.screen_to_world(
            local_x,
            local_y,
        )
        self.model.cursor_world_pos = (world_x, world_y)

        if dpg.does_item_exist(self.tag_status_coords):
            dpg.set_value(
                self.tag_status_coords,
                f"X: {world_x:.3f}  Y: {world_y:.3f}  Z: 0.000",
            )

    # --- Callbacks ---
    def _on_new_project(self):
        self.model.engine.drawing.clear(record_undo=True)
        self.model.active_ruler_points.clear()
        self.model.drawing_points = []
        self.model.zoom_extents()
        self.render()
        self._refresh_layers_list()

    def _on_open_dxf(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("open_dxf", "Abrir DXF", [".dxf"], lambda f: self._load_dxf_file(f))

    def _load_dxf_file(self, filepath):
        from core.cad_io import load_dxf
        drawing = load_dxf(filepath)
        self.model.engine.drawing = drawing
        self.model.zoom_extents()
        self.render()
        self._refresh_layers_list()

    def _on_save_dxf(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("save_dxf", "Salvar DXF", [".dxf"], lambda f: self._save_dxf_file(f))

    def _save_dxf_file(self, filepath):
        from core.cad_io import save_dxf
        save_dxf(self.model.engine.drawing, filepath)

    def _on_save_project(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("save_project", "Salvar Projeto", [".json"], lambda f: self._save_project_file(f))

    def _save_project_file(self, filepath):
        from core.cad_io import save_project
        save_project(self.model.engine.drawing, filepath)

    def _on_open_project(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("open_project", "Abrir Projeto", [".json"], lambda f: self._load_project_file(f))

    def _load_project_file(self, filepath):
        from core.cad_io import load_project
        drawing = load_project(filepath)
        self.model.engine.drawing = drawing
        self.model.zoom_extents()
        self.render()
        self._refresh_layers_list()

    def _on_export_png(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("export_png", "Exportar PNG", [".png"], lambda f: self.model.export_png(f))

    def _start_tool(self, tool_name):
        # Send command to engine command line
        # Limpa pontos de preview da rodada anterior antes de iniciar nova rodada
        self.model.drawing_points = []
        self.model.engine.run(tool_name)

    def _on_undo(self):
        self.model.engine.undo()
        self.render()
        self._refresh_layers_list()

    def _on_redo(self):
        self.model.engine.redo()
        self.render()
        self._refresh_layers_list()

    def _on_import_points(self):
        from ui.dialogs import ImportPointsDialog
        ImportPointsDialog(self.model).show()

    def _on_import_vector(self):
        from ui.dialogs import _show_file_dialog
        _show_file_dialog("import_vector", "Importar Vetor", [".dxf", ".shp", ".gpkg", ".geojson", ".kml"], lambda f: self._import_vector_file(f))

    def _import_vector_file(self, filepath):
        from core.vector_io import import_gis_vector, import_cad_dxf
        if filepath.lower().endswith(".dxf"):
            drawing = import_cad_dxf(filepath)
        else:
            drawing = import_gis_vector(filepath)
        self.model.engine.drawing = drawing
        self.model.zoom_extents()
        self.render()
        self._refresh_layers_list()

    def _on_sigef(self):
        from ui.dialogs import SigefDialog
        SigefDialog(self.model).show()

    def _on_memorial(self):
        from ui.dialogs import MemorialDialog
        MemorialDialog(self.model).show()

    def _on_traverse(self):
        from ui.dialogs import TraverseDialog
        TraverseDialog(self.model).show()

    def _on_subdivision(self):
        from ui.dialogs import SubdivisionDialog
        SubdivisionDialog(self.model).show()

    def _on_mdt(self):
        from ui.dialogs import MdtTerrainDialog
        MdtTerrainDialog(self.model).show()

    def _on_earthwork(self):
        from ui.dialogs import EarthworkDialog
        EarthworkDialog(self.model).show()

    def _on_export_sheet(self):
        from ui.dialogs import ExportCadSheetDialog
        ExportCadSheetDialog(self.model).show()

    def _on_zoom_extents(self):
        self.model.zoom_extents()
        self.render()

    def _on_zoom_previous(self):
        # Could implement zoom history
        pass

    def _toggle_ortho(self):
        self.model.ortho_enabled = not self.model.ortho_enabled
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("tb_ortho"):
            dpg.set_value("tb_ortho", self.model.ortho_enabled)

    def _toggle_grid_snap(self):
        self.model.grid_snap_enabled = not self.model.grid_snap_enabled
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("tb_grid"):
            dpg.set_value("tb_grid", self.model.grid_snap_enabled)

    def _toggle_polar(self):
        self.model.polar_enabled = not self.model.polar_enabled
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("tb_polar"):
            dpg.set_value("tb_polar", self.model.polar_enabled)

    def _toggle_layers_panel(self):
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_sidebar):
            visible = not dpg.get_item_configuration(self.tag_sidebar).get("show", True)
            dpg.configure_item(self.tag_sidebar, show=visible)

    def _refresh_layers_list(self):
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_layers_list):
            return
        items = list(self.model.drawing.layers.keys())
        dpg.configure_item(self.tag_layers_list, items=items)
        if self.model.drawing.active_layer in items:
            dpg.set_value(self.tag_layers_list, self.model.drawing.active_layer)

    def _on_layer_select(self, sender, app_data):
        self.model.drawing.active_layer = app_data
        self._refresh_layers_list()

    def _on_layer_visibility(self):
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("layer_visible_cb"):
            val = dpg.get_value("layer_visible_cb")
            layer_name = dpg.get_value(self.tag_layers_list) if dpg.does_item_exist(self.tag_layers_list) else None
            if layer_name and layer_name in self.model.drawing.layers:
                self.model.drawing.layers[layer_name].visible = val
                self.render()

    def _on_layer_lock(self):
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("layer_locked_cb"):
            val = dpg.get_value("layer_locked_cb")
            layer_name = dpg.get_value(self.tag_layers_list) if dpg.does_item_exist(self.tag_layers_list) else None
            if layer_name and layer_name in self.model.drawing.layers:
                self.model.drawing.layers[layer_name].locked = val

    def _on_layer_color_change(self):
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("layer_color_ed"):
            val = dpg.get_value("layer_color_ed")
            layer_name = dpg.get_value(self.tag_layers_list) if dpg.does_item_exist(self.tag_layers_list) else None
            if layer_name and layer_name in self.model.drawing.layers:
                self.model.drawing.layers[layer_name].color_rgb = (int(val[0]), int(val[1]), int(val[2]))
                self.render()

    def _on_new_layer(self):
        dpg = _get_dpg()
        if not dpg:
            return
        if dpg.does_item_exist("dlg_new_layer"):
            dpg.delete_item("dlg_new_layer")
        with dpg.window(label="Nova Camada", tag="dlg_new_layer", width=300, height=150, modal=True):
            dpg.add_input_text(label="Nome", tag="new_layer_name")
            dpg.add_color_edit(label="Cor", tag="new_layer_color", no_alpha=True, default_value=(255, 255, 255))
            dpg.add_input_float(label="Espessura", tag="new_layer_thick", default_value=1.0, min_value=0.1, max_value=10.0)
            dpg.add_spacer(height=10)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Criar", callback=lambda: self._create_new_layer())
                dpg.add_button(label="Cancelar", callback=lambda: dpg.delete_item("dlg_new_layer"))

    def _create_new_layer(self):
        dpg = _get_dpg()
        if not dpg:
            return
        name = dpg.get_value("new_layer_name")
        color = dpg.get_value("new_layer_color")
        thick = dpg.get_value("new_layer_thick")
        if name:
            self.model.add_layer(name, color_rgb=(int(color[0]), int(color[1]), int(color[2])), line_thickness=thick)
            self._refresh_layers_list()
        if dpg.does_item_exist("dlg_new_layer"):
            dpg.delete_item("dlg_new_layer")

    def _on_canvas_click(self, sender, app_data):
        # app_data = (item_id, mouse_button, clicks)
        dpg = _get_dpg()
        if not dpg:
            return
        # Coordenadas locais absolutas do mouse no canvas
        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return
        local_x, local_y = local

        # Armazenar posição local do mouse relativa ao canvas (para crosshair sem deslocamento)
        self.model.cursor_drawlist_pos = (local_x, local_y)

        world_x, world_y = self.model.camera.screen_to_world(local_x, local_y)
        self.model.cursor_world_pos = (world_x, world_y)

        # Update status bar coords
        if dpg.does_item_exist(self.tag_status_coords):
            dpg.set_value(self.tag_status_coords, f"X: {world_x:.3f}  Y: {world_y:.3f}  Z: 0.000")

        # Compute snap
        snap = self.model.compute_snap(local_x, local_y)
        if snap.active:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(self.tag_status_snap, f"Snap: {snap.snap_type}")
            self.model.cursor_world_pos = (snap.world_pos[0], snap.world_pos[1])
        else:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(self.tag_status_snap, "Snap: NONE")

        # Feed point to engine command processor
        self._feed_point_to_engine(self.model.cursor_world_pos[0], self.model.cursor_world_pos[1])

        self.render()

        # Devolver o foco para a linha de comando para que o usuario possa
        # continuar digitando coordenadas/comandos pelo teclado (ex: @x,y, distancia, etc.)
        try:
            dpg.set_focus(self.tag_cmd_input)
        except Exception:
            pass

    def _on_canvas_release(self, sender, app_data):
        pass

    def _on_canvas_click(self, sender, app_data):
        dpg = _get_dpg()
        if not dpg:
            return

        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return

        local_x, local_y = local
        self._update_cursor_from_drawlist(dpg, local_x, local_y)

        mouse_button = (
            app_data[1]
            if isinstance(app_data, (tuple, list)) and len(app_data) > 1
            else None
        )

        if mouse_button == dpg.mvMouseButton_Middle:
            self._pan_active = True
            self._pan_last_mouse = (local_x, local_y)
            return

        snap = self.model.compute_snap(local_x, local_y)

        if snap.active:
            self.model.cursor_world_pos = (
                snap.world_pos[0],
                snap.world_pos[1],
            )

        self._feed_point_to_engine(
            self.model.cursor_world_pos[0],
            self.model.cursor_world_pos[1],
        )

        self.render()

        try:
            dpg.set_focus(self.tag_cmd_input)
        except Exception:
            pass

    def _on_canvas_release(self, sender, app_data):
        self._pan_active = False
        self._pan_last_mouse = None

    def _on_canvas_drag(self, sender, app_data):
        dpg = _get_dpg()

        if not dpg or not self._pan_active:
            return

        if not dpg.is_item_hovered(self.tag_drawlist):
            self._pan_active = False
            self._pan_last_mouse = None
            return

        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return

        local_x, local_y = local

        if self._pan_last_mouse is None:
            self._pan_last_mouse = (local_x, local_y)
            return

        last_x, last_y = self._pan_last_mouse
        delta_x = local_x - last_x
        delta_y = local_y - last_y

        self.model.camera.pan_screen_delta(delta_x, delta_y)

        self._pan_last_mouse = (local_x, local_y)
        self._update_cursor_from_drawlist(dpg, local_x, local_y)

        self.render()

    def _on_canvas_scroll(self, sender, app_data):
        """Roda do mouse sobre o canvas: zoom na posicao do cursor (sem rolar janelas)."""
        dpg = _get_dpg()
        if not dpg or not dpg.is_item_hovered(self.tag_drawlist):
            return
        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return
        local_x, local_y = local
        zoom_factor = 1.25
        if isinstance(app_data, (tuple, list)) and len(app_data) >= 2:
            scroll_y = float(app_data[1])
            if scroll_y < 0:
                zoom_factor = 1.0 / zoom_factor
        self.model.camera.zoom_at_screen_pos(local_x, local_y, zoom_factor)
        self.render()

    def _on_canvas_scroll(self, sender, app_data):
        dpg = _get_dpg()

        if not dpg or not dpg.is_item_hovered(self.tag_drawlist):
            return

        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return

        local_x, local_y = local

        zoom_factor = 1.25

        if isinstance(app_data, (tuple, list)) and len(app_data) >= 2:
            scroll_y = float(app_data[1])

            if scroll_y < 0:
                zoom_factor = 1.0 / zoom_factor

        self.model.camera.zoom_at_screen_pos(
            local_x,
            local_y,
            zoom_factor,
        )

        self._update_cursor_from_drawlist(dpg, local_x, local_y)
        self.render()

    def _on_canvas_hover(self, sender, app_data):
        dpg = _get_dpg()
        if not dpg:
            return
        # Coordenadas locais absolutas do mouse no canvas
        local = self._get_canvas_local_mouse_pos(dpg)
        if local is None:
            return
        local_x, local_y = local

        # Armazenar posição local do mouse relativa ao canvas (para crosshair sem deslocamento)
        self.model.cursor_drawlist_pos = (local_x, local_y)

        world_x, world_y = self.model.camera.screen_to_world(local_x, local_y)
        self.model.cursor_world_pos = (world_x, world_y)

        if dpg.does_item_exist(self.tag_status_coords):
            dpg.set_value(self.tag_status_coords, f"X: {world_x:.3f}  Y: {world_y:.3f}  Z: 0.000")

        # Update snap preview
        snap = self.model.compute_snap(local_x, local_y)
        if snap.active:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(self.tag_status_snap, f"Snap: {snap.snap_type}")
        else:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(self.tag_status_snap, "Snap: NONE")

        self.render()

    def _on_canvas_hover(self, sender, app_data):
        dpg = _get_dpg()
        if not dpg:
            return

        local = self._get_canvas_local_mouse_pos(dpg)

        if local is None:
            self.model.cursor_inside_canvas = False
            return

        local_x, local_y = local
        self._update_cursor_from_drawlist(dpg, local_x, local_y)

        snap = self.model.compute_snap(local_x, local_y)

        if snap.active:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(
                    self.tag_status_snap,
                    f"Snap: {snap.snap_type}",
                )
        else:
            if dpg.does_item_exist(self.tag_status_snap):
                dpg.set_value(self.tag_status_snap, "Snap: NONE")

        self.render()

    def _feed_point_to_engine(self, x, y):
        # Send point to active command in engine
        if not self.model.engine.active_command:
            # Sem comando ativo: garante canvas limpo para a proxima rodada
            self.model.drawing_points = []
            return
        # Usa o dispatcher do engine para que o ciclo de vida do comando
        # (is_finished -> limpeza do prompt/estado) seja respeitado
        self.model.engine.feed(f"{x},{y},0")
        # Acumula o ponto no preview (rubber band) ate a conclusao do comando
        self.model.drawing_points.append((float(x), float(y)))
        if self.model.engine.active_command is None:
            # Comando concluido/cancelado durante o processamento do ponto: limpa o preview
            self.model.drawing_points = []

    def _on_command_enter(self, sender, app_data):
        cmd_text = app_data.strip()
        if cmd_text:
            self.model.engine.run(cmd_text)
            self.render()
            self._refresh_layers_list()
        # Clear input
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist(self.tag_cmd_input):
            dpg.set_value(self.tag_cmd_input, "")

    def render(self):
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist(self.tag_drawlist): return
        dpg.delete_item(self.tag_drawlist, children_only=True)

        # Desenhar grade de referência (malha)
        if self.model.grid_snap_enabled:
            g = float(self.model.grid_size) or 10.0
            scale = self.model.camera.scale
            # Calcular range visível da grade em world coords
            cx, cy = self.model.camera.center_x, self.model.camera.center_y
            w, h = self.model.camera.width, self.model.camera.height
            half_w = w / (2 * scale)
            half_h = h / (2 * scale)
            min_gx = int((cx - half_w) / g) * g
            max_gx = int((cx + half_w) / g) * g + int(g)
            min_gy = int((cy - half_h) / g) * g
            max_gy = int((cy + half_h) / g) * g + int(g)

            grid_color = (60, 60, 60, 120)
            x = min_gx
            while x <= max_gx:
                sx1, sy1 = self.model.camera.world_to_screen(x, min_gy)
                sx2, sy2 = self.model.camera.world_to_screen(x, max_gy)
                dpg.draw_line((sx1, sy1), (sx2, sy2), color=grid_color, thickness=0.5, parent=self.tag_drawlist)
                x += g
            y = min_gy
            while y <= max_gy:
                sx1, sy1 = self.model.camera.world_to_screen(min_gx, y)
                sx2, sy2 = self.model.camera.world_to_screen(max_gx, y)
                dpg.draw_line((sx1, sy1), (sx2, sy2), color=grid_color, thickness=0.5, parent=self.tag_drawlist)
                y += g

        # Desenhar eixos de coordenadas (X vermelho, Y verde) na origem
        ax_color = (255, 80, 80, 200)
        ay_color = (80, 255, 80, 200)
        axis_len = 50.0
        sx0, sy0 = self.model.camera.world_to_screen(0.0, 0.0)
        sx1, sy1 = self.model.camera.world_to_screen(axis_len, 0.0)
        sx2, sy2 = self.model.camera.world_to_screen(0.0, axis_len)
        dpg.draw_line((sx0, sy0), (sx1, sy1), color=ax_color, thickness=1.0, parent=self.tag_drawlist)
        dpg.draw_line((sx0, sy0), (sx2, sy2), color=ay_color, thickness=1.0, parent=self.tag_drawlist)
        dpg.draw_text((sx1 + 5, sy1 - 10), "X", color=ax_color, size=12, parent=self.tag_drawlist)
        dpg.draw_text((sx2 - 15, sy2 + 5), "Y", color=ay_color, size=12, parent=self.tag_drawlist)

        for ent in self.model.drawing.entities:
            if not ent.visible:
                continue
            layer_def = self.model.drawing.layers.get(ent.layer)
            layer_color = layer_def.color_rgb if layer_def else (255, 255, 255)
            ent_color = ent.color if ent.color is not None else layer_color
            color_rgba = (ent_color[0], ent_color[1], ent_color[2], 255)
            line_width = layer_def.line_thickness if layer_def else 1.0

            if isinstance(ent, PointEntity):
                sx, sy = self.model.camera.world_to_screen(ent.x, ent.y)
                dpg.draw_circle((sx, sy), radius=4.0, color=color_rgba, parent=self.tag_drawlist)
            elif isinstance(ent, LineEntity):
                sx1, sy1 = self.model.camera.world_to_screen(ent.start[0], ent.start[1])
                sx2, sy2 = self.model.camera.world_to_screen(ent.end[0], ent.end[1])
                dpg.draw_line((sx1, sy1), (sx2, sy2), color=color_rgba, thickness=line_width, parent=self.tag_drawlist)
            elif isinstance(ent, PolylineEntity):
                if not ent.vertices:
                    continue
                screen_pts = [self.model.camera.world_to_screen(v[0], v[1]) for v in ent.vertices]
                for i in range(len(screen_pts) - 1):
                    dpg.draw_line(screen_pts[i], screen_pts[i + 1], color=color_rgba, thickness=line_width, parent=self.tag_drawlist)
                if ent.is_closed:
                    dpg.draw_line(screen_pts[-1], screen_pts[0], color=color_rgba, thickness=line_width, parent=self.tag_drawlist)
            elif isinstance(ent, CircleEntity):
                cx, cy = self.model.camera.world_to_screen(ent.center[0], ent.center[1])
                r_px = ent.radius * self.model.camera.scale
                dpg.draw_circle((cx, cy), radius=r_px, color=color_rgba, thickness=line_width, parent=self.tag_drawlist)
            elif isinstance(ent, ArcEntity):
                cx, cy = self.model.camera.world_to_screen(ent.center[0], ent.center[1])
                r_px = abs(ent.radius) * self.model.camera.scale
                start_deg = ent.start_angle % 360.0
                end_deg = ent.end_angle % 360.0
                dpg.draw_arc((cx, cy), r_px, start_deg, end_deg, color=color_rgba, thickness=line_width, parent=self.tag_drawlist)
            elif isinstance(ent, TextEntity):
                sx, sy = self.model.camera.world_to_screen(ent.position[0], ent.position[1])
                font_size = max(10, int(ent.height * self.model.camera.scale * 0.5))
                dpg.draw_text((sx, sy), ent.text, color=color_rgba, size=font_size, parent=self.tag_drawlist)

        # Draw active rubber band for current command
        if self.model.drawing_points:
            self._draw_rubber_band(dpg)
        # Draw snap marker
        if self.model.current_snap.active:
            self._draw_snap_marker(dpg)
        # Draw ruler measurement preview
        if self.model.active_tool in (CadTool.RULER_DISTANCE_AZIMUTH, CadTool.RULER_AREA) and self.model.active_ruler_points:
            self._draw_ruler_preview(dpg)

        # Desenha o crosshair somente quando o mouse está dentro do canvas.
        if self.model.cursor_inside_canvas:
            sx, sy = self.model.cursor_drawlist_pos
            cursor_color = (255, 255, 0, 220)
            cs = 8.0
            dpg.draw_line((sx - cs, sy), (sx + cs, sy), color=cursor_color, thickness=1.0, parent=self.tag_drawlist)
            dpg.draw_line((sx, sy - cs), (sx, sy + cs), color=cursor_color, thickness=1.0, parent=self.tag_drawlist)

    def _draw_rubber_band(self, dpg):
        if not self.model.drawing_points:
            return
        layer_color = (255, 255, 0, 200)  # Yellow preview
        points = self.model.drawing_points
        if len(points) >= 2:
            screen_pts = [self.model.camera.world_to_screen(p[0], p[1]) for p in points]
            for i in range(len(screen_pts) - 1):
                dpg.draw_line(screen_pts[i], screen_pts[i + 1], color=layer_color, thickness=1.0, parent=self.tag_drawlist)
        # Draw line from last point to cursor
        if points and len(points) >= 1:
            sx1, sy1 = self.model.camera.world_to_screen(points[-1][0], points[-1][1])
            sx2, sy2 = self.model.camera.world_to_screen(self.model.cursor_world_pos[0], self.model.cursor_world_pos[1])
            dpg.draw_line((sx1, sy1), (sx2, sy2), color=layer_color, thickness=1.0, parent=self.tag_drawlist)

    def _draw_snap_marker(self, dpg):
        snap = self.model.current_snap
        if not snap.active:
            return
        sx, sy = snap.screen_pos
        snap_type = snap.snap_type
        marker_color = (0, 255, 255, 255)
        size = 10
        if snap_type in ("ENDPOINT", "VERTEX", "NODE"):
            dpg.draw_circle((sx, sy), radius=size, color=marker_color, thickness=2.0, parent=self.tag_drawlist)
        elif snap_type == "MIDPOINT":
            dpg.draw_line((sx - size, sy), (sx + size, sy), color=marker_color, thickness=2.0, parent=self.tag_drawlist)
            dpg.draw_line((sx, sy - size), (sx, sy + size), color=marker_color, thickness=2.0, parent=self.tag_drawlist)
        elif snap_type == "CENTER":
            dpg.draw_circle((sx, sy), radius=size, color=marker_color, thickness=2.0, parent=self.tag_drawlist)
            dpg.draw_line((sx - size, sy), (sx + size, sy), color=marker_color, thickness=1.0, parent=self.tag_drawlist)
            dpg.draw_line((sx, sy - size), (sx, sy + size), color=marker_color, thickness=1.0, parent=self.tag_drawlist)

    def _draw_ruler_preview(self, dpg):
        pts = self.model.active_ruler_points
        if not pts:
            return
        if self.model.cursor_world_pos == (0.0, 0.0):
            return
        screen_pts = [self.model.camera.world_to_screen(p[0], p[1]) for p in pts]
        cursor_sx, cursor_sy = self.model.camera.world_to_screen(self.model.cursor_world_pos[0], self.model.cursor_world_pos[1])
        preview_color = (255, 165, 0, 255)  # Orange
        if screen_pts:
            dpg.draw_line(screen_pts[-1], (cursor_sx, cursor_sy), color=preview_color, thickness=1.0, parent=self.tag_drawlist)
        if self.model.active_tool == CadTool.RULER_AREA and len(screen_pts) >= 2:
            dpg.draw_line(screen_pts[0], (cursor_sx, cursor_sy), color=preview_color, thickness=1.0, parent=self.tag_drawlist)
