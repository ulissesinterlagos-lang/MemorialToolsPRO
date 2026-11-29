"""Ponto de entrada oficial do Software Topográfico CAD (VitaCAD).

Construído com Python 3.11+, DearPyGui e módulos independentes em core/.
Suporta persistência completa (abrir/salvar DXF e projeto nativo .json, exportação PNG)
e comandos topográficos integrados.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ativação de DPI Awareness no Windows antes de qualquer inicialização de GUI
try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from core.cad_engine import CadEngine
from core.cad_io import save_dxf, load_dxf, save_project_json, load_project_json, export_view_to_png
from core.drawing_layout import DrawingLayoutOptions, PaperSize, StampData, generate_cad_sheet
from core.geodesy import format_dms, polygon_area_and_perimeter
from core.importers_points import TopoPoint
from core.memorial import MemorialStandard, MemorialVertex
from ui.cad_viewport import (
    CadTool,
    CadViewportModel,
    DearPyGuiCadViewport,
    SnapMode,
    _get_dpg,
    is_dpg_initialized,
    set_dpg_initialized,
)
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


class TopoCadApp:
    """Gerenciador principal da aplicação Desktop Topográfica CAD (VitaCAD)."""

    def __init__(self):
        self.engine = CadEngine()
        self.viewport_model = CadViewportModel(engine=self.engine, width=980.0, height=680.0)
        self.cad_view = DearPyGuiCadViewport(self.viewport_model)
        self.current_project_path: Path | None = None

        # Diálogos
        self.dlg_import_points = ImportPointsDialog(self.viewport_model)
        self.dlg_sigef = SigefDialog(self.viewport_model)
        self.dlg_memorial = MemorialDialog(self.viewport_model)
        self.dlg_subdivision = SubdivisionDialog(self.viewport_model)
        self.dlg_mdt = MdtTerrainDialog(self.viewport_model)
        self.dlg_export_sheet = ExportCadSheetDialog(self.viewport_model)

    def on_viewport_resize(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        vw = dpg.get_viewport_client_width()
        vh = dpg.get_viewport_client_height()

        if vw <= 0 or vh <= 0:
            return

        if dpg.does_item_exist("main_window"):
            dpg.set_item_width("main_window", vw)
            dpg.set_item_height("main_window", vh)

        sidebar_width = 280
        cmd_height = 65
        status_height = 28
        menu_height = 24
        toolbar_height = 36
        padding_h = 16
        padding_w = 20

        main_content_height = max(100, vh - menu_height - cmd_height - status_height - padding_h)

        if dpg.does_item_exist("left_sidebar"):
            dpg.set_item_width("left_sidebar", sidebar_width)
            dpg.set_item_height("left_sidebar", main_content_height)

        if dpg.does_item_exist("layers_scroll_child"):
            dpg.set_item_height("layers_scroll_child", 150)

        if dpg.does_item_exist("properties_scroll_child"):
            dpg.set_item_height("properties_scroll_child", 150)

        canvas_w = max(100, vw - sidebar_width - padding_w)
        canvas_h = max(100, main_content_height - toolbar_height - 4)

        if dpg.does_item_exist("canvas_content_group"):
            dpg.set_item_width("canvas_content_group", canvas_w)
            dpg.set_item_height("canvas_content_group", main_content_height)

        self.cad_view.resize(canvas_w, canvas_h)

    def setup_gui(self) -> None:
        try:
            import dearpygui.dearpygui as dpg
        except ImportError:
            return

        dpg.create_context()
        set_dpg_initialized(True)

        dpg.create_viewport(
            title="VitaCAD - Sistema Topográfico CAD Profissional",
            width=1280,
            height=800,
            min_width=900,
            min_height=600,
        )

        with dpg.window(
            tag="main_window",
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            no_collapse=True,
        ):
            # 1. Barra de Menus
            with dpg.menu_bar():
                with dpg.menu(label="Arquivo"):
                    dpg.add_menu_item(label="Novo Projeto", callback=lambda: self._on_new_project())
                    dpg.add_menu_item(label="Abrir Projeto (.json / .dxf)...", callback=lambda: self._on_open_project())
                    dpg.add_menu_item(label="Salvar Projeto (.json)...", callback=lambda: self._on_save_project())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Importar Coordenadas (ASCII/CSV)...", callback=lambda: ImportPointsDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Exportar DXF...", callback=lambda: self._on_export_dxf())
                    dpg.add_menu_item(label="Exportar Vista para PNG...", callback=lambda: self._on_export_png())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Exportar Prancha CAD (.DXF)...", callback=lambda: ExportCadSheetDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Exportar Planilha SIGEF (.ODS)...", callback=lambda: SigefDialog(self.viewport_model).show())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Sair", callback=lambda: dpg.destroy_context())

                with dpg.menu(label="Desenho"):
                    dpg.add_menu_item(label="Linha (LINE)", callback=lambda: self._run_command("LINE"))
                    dpg.add_menu_item(label="Polilinha (PLINE)", callback=lambda: self._run_command("PLINE"))
                    dpg.add_menu_item(label="Retângulo (RECTANGLE)", callback=lambda: self._run_command("RECTANGLE"))
                    dpg.add_menu_item(label="Círculo (CIRCLE)", callback=lambda: self._run_command("CIRCLE"))
                    dpg.add_menu_item(label="Ponto (POINT)", callback=lambda: self._run_command("POINT"))

                with dpg.menu(label="Editar"):
                    dpg.add_menu_item(label="Mover (MOVE)", callback=lambda: self._run_command("MOVE"))
                    dpg.add_menu_item(label="Copiar (COPY)", callback=lambda: self._run_command("COPY"))
                    dpg.add_menu_item(label="Apagar (ERASE)", callback=lambda: self._run_command("ERASE"))
                    dpg.add_separator()
                    dpg.add_menu_item(label="Desfazer (Ctrl+Z)", callback=lambda: self._run_command("UNDO"))
                    dpg.add_menu_item(label="Refazer (Ctrl+Y)", callback=lambda: self._run_command("REDO"))

                with dpg.menu(label="Topografia & Poligonais"):
                    dpg.add_menu_item(label="Poligonal Automática (POLIGONAL)", callback=lambda: self._run_command("POLIGONAL"))
                    dpg.add_menu_item(label="Numerar Vértices (VERTICES)", callback=lambda: self._run_command("VERTICES M-01"))
                    dpg.add_menu_item(label="Distância e Azimute (DISTAZ)", callback=lambda: self._run_command("DISTAZ"))
                    dpg.add_menu_item(label="Calcular Área (AREA)", callback=lambda: self._run_command("AREA"))
                    dpg.add_separator()
                    dpg.add_menu_item(label="Calcular e Compensar Poligonal (NBR 13133)...", callback=lambda: TraverseDialog(self.viewport_model).show())

                with dpg.menu(label="MDT & Terraplenagem"):
                    dpg.add_menu_item(label="Gerar Malha Triangular & Curvas de Nível...", callback=lambda: MdtTerrainDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Cálculo de Volumes (Corte e Aterro)...", callback=lambda: EarthworkDialog(self.viewport_model).show())

                with dpg.menu(label="Parcelamento"):
                    dpg.add_menu_item(label="Desmembramento Paralelo...", callback=lambda: SubdivisionDialog(self.viewport_model).show())

                with dpg.menu(label="Documentos"):
                    dpg.add_menu_item(label="Memorial Descritivo & Certificações (.docx)...", callback=lambda: MemorialDialog(self.viewport_model).show())

            # 2. Painel Central (Sidebar Esquerda + Viewport)
            with dpg.group(horizontal=True):
                with dpg.child_window(tag="left_sidebar", width=280, no_scrollbar=False):
                    dpg.add_text("GERENCIADOR DE CAMADAS", color=(0, 220, 255))
                    dpg.add_separator()

                    layer_names = list(self.engine.drawing.layers.keys())
                    dpg.add_combo(
                        label="Camada Atual",
                        items=layer_names,
                        default_value=self.engine.drawing.active_layer,
                        tag="active_layer_combo",
                        callback=lambda s, a: self._on_active_layer_change(a),
                    )
                    dpg.add_button(label="+ Nova Camada", callback=lambda: self._on_add_layer_click())

                    with dpg.child_window(tag="layers_scroll_child", height=140, no_scrollbar=False):
                        self._rebuild_layers_table()

                    dpg.add_spacer(height=10)
                    dpg.add_text("PROPRIEDADES DA ENTIDADE", color=(0, 220, 255))
                    dpg.add_separator()

                    with dpg.child_window(tag="properties_scroll_child", height=140, no_scrollbar=False):
                        dpg.add_text("Nenhuma entidade selecionada.", tag="prop_info_text")

                    dpg.add_spacer(height=10)
                    dpg.add_text("MODOS DE PRECISÃO", color=(0, 220, 255))
                    dpg.add_separator()
                    dpg.add_checkbox(
                        label="ORTHO (F8)",
                        default_value=self.viewport_model.ortho_enabled,
                        callback=lambda s, a: self._toggle_precision("ortho", a),
                    )
                    dpg.add_checkbox(
                        label="GRID SNAP (F9)",
                        default_value=self.viewport_model.grid_snap_enabled,
                        callback=lambda s, a: self._toggle_precision("grid", a),
                    )
                    dpg.add_checkbox(
                        label="POLAR TRACKING (F10)",
                        default_value=self.viewport_model.polar_enabled,
                        callback=lambda s, a: self._toggle_precision("polar", a),
                    )

                with dpg.child_window(tag="canvas_content_group", no_scrollbar=True, no_scroll_with_mouse=True, border=False):
                    self.cad_view.build_ui()

            # 3. Linha de Comando Fixa no Rodapé
            with dpg.child_window(tag="command_line_child", height=60, no_scrollbar=True, no_scroll_with_mouse=True, border=True):
                dpg.add_text(self.engine.prompt, tag="cmd_prompt_text", color=(255, 255, 0))
                dpg.add_input_text(
                    tag="cmd_input_box",
                    hint="Digite um comando (ex: LINE, POLIGONAL, VERTICES, DISTAZ, AREA, C, PL)...",
                    on_enter=True,
                    callback=lambda s, a: self._on_command_enter(a),
                    width=-1,
                )

            # 4. Barra de Status Fixa
            with dpg.child_window(tag="status_bar_child", height=28, no_scrollbar=True, no_scroll_with_mouse=True, border=False):
                with dpg.group(horizontal=True):
                    dpg.add_text("E: 0,000 m  |  N: 0,000 m", tag=self.cad_view.tag_status_coords, color=(0, 255, 128))
                    dpg.add_text(" | ", color=(100, 100, 100))
                    dpg.add_text("Pronto.", tag=self.cad_view.tag_status_measure, color=(255, 255, 0))
                    dpg.add_text(" | ", color=(100, 100, 100))
                    dpg.add_text("SNAP: VÉRTICE / ENDPOINT / MIDPOINT", tag=self.cad_view.tag_status_snap, color=(120, 200, 255))

            # Handlers de Teclado Globais para Atalhos (F8, F9, F10, Esc, Up, Down)
            with dpg.handler_registry(tag="global_key_handlers"):
                dpg.add_key_press_handler(key=dpg.mvKey_Escape, callback=lambda: self._on_key_escape())
                dpg.add_key_press_handler(key=dpg.mvKey_F8, callback=lambda: self._toggle_precision("ortho", not self.viewport_model.ortho_enabled))
                dpg.add_key_press_handler(key=dpg.mvKey_F9, callback=lambda: self._toggle_precision("grid", not self.viewport_model.grid_snap_enabled))
                dpg.add_key_press_handler(key=dpg.mvKey_F10, callback=lambda: self._toggle_precision("polar", not self.viewport_model.polar_enabled))
                dpg.add_key_press_handler(key=dpg.mvKey_Up, callback=lambda: self._on_key_history_prev())
                dpg.add_key_press_handler(key=dpg.mvKey_Down, callback=lambda: self._on_key_history_next())

        dpg.set_viewport_resize_callback(lambda s, a: self.on_viewport_resize())
        dpg.setup_dearpygui()
        dpg.set_primary_window("main_window", True)
        self.cad_view.render()

    def _run_command(self, cmd: str) -> None:
        resp = self.engine.feed(cmd)
        self._update_prompt_display()
        self.cad_view.render()

    def _on_command_enter(self, text: str) -> None:
        dpg = _get_dpg()
        if not dpg:
            return
        resp = self.engine.feed(text)
        if dpg.does_item_exist("cmd_input_box"):
            dpg.set_value("cmd_input_box", "")
        self._update_prompt_display()
        self._update_property_inspector()
        self.cad_view.render()

    def _on_key_escape(self) -> None:
        self.engine.cancel()
        self._update_prompt_display()
        self.cad_view.render()

    def _on_key_history_prev(self) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist("cmd_input_box"):
            return
        cmd = self.engine.get_previous_history_command()
        if cmd:
            dpg.set_value("cmd_input_box", cmd)

    def _on_key_history_next(self) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist("cmd_input_box"):
            return
        cmd = self.engine.get_next_history_command()
        dpg.set_value("cmd_input_box", cmd)

    def _update_prompt_display(self) -> None:
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("cmd_prompt_text"):
            dpg.set_value("cmd_prompt_text", self.engine.prompt)

    def _on_active_layer_change(self, layer_name: str) -> None:
        self.engine.drawing.set_active_layer(layer_name)

    def _on_add_layer_click(self) -> None:
        new_name = f"CAMADA_{len(self.engine.drawing.layers) + 1}"
        self.engine.drawing.add_layer(new_name, color_rgb=(255, 200, 0))
        dpg = _get_dpg()
        if dpg and dpg.does_item_exist("active_layer_combo"):
            dpg.configure_item("active_layer_combo", items=list(self.engine.drawing.layers.keys()))
            dpg.set_value("active_layer_combo", new_name)
        self.engine.drawing.set_active_layer(new_name)
        self._rebuild_layers_table()

    def _rebuild_layers_table(self) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist("layers_scroll_child"):
            return

        dpg.delete_item("layers_scroll_child", children_only=True)
        with dpg.table(header_row=True, resizable=True, policy=dpg.mvTable_SizingStretchProp, parent="layers_scroll_child"):
            dpg.add_table_column(label="Ativa", width_fixed=True, init_width_or_weight=40)
            dpg.add_table_column(label="Camada")
            dpg.add_table_column(label="Cor", width_fixed=True, init_width_or_weight=35)

            for name, lay in self.engine.drawing.layers.items():
                with dpg.table_row():
                    dpg.add_checkbox(
                        default_value=lay.visible,
                        user_data=name,
                        callback=lambda s, a, u: self._on_layer_visibility_toggle(u, a),
                    )
                    dpg.add_text(name)
                    dpg.add_color_button(
                        default_value=(*lay.color_rgb, 255),
                        no_alpha=True,
                        width=24,
                        height=18,
                    )

    def _on_layer_visibility_toggle(self, layer_name: str, visible: bool) -> None:
        if layer_name in self.engine.drawing.layers:
            self.engine.drawing.layers[layer_name].visible = visible
            self.cad_view.render()

    def _toggle_precision(self, mode_type: str, enabled: bool) -> None:
        if mode_type == "ortho":
            self.viewport_model.ortho_enabled = enabled
        elif mode_type == "grid":
            self.viewport_model.grid_snap_enabled = enabled
        elif mode_type == "polar":
            self.viewport_model.polar_enabled = enabled

        self.cad_view._update_status_tool()

    def _update_property_inspector(self) -> None:
        dpg = _get_dpg()
        if not dpg or not dpg.does_item_exist("prop_info_text"):
            return

        if not self.engine.selected_entity_ids:
            dpg.set_value("prop_info_text", "Nenhuma entidade selecionada.")
            return

        eid = list(self.engine.selected_entity_ids)[0]
        ent = self.engine.drawing.get_entity_by_id(eid)
        if ent:
            info = f"ID: {ent.entity_id}\nTipo: {type(ent).__name__}\nCamada: {ent.layer}"
            dpg.set_value("prop_info_text", info)

    def _on_new_project(self) -> None:
        self.engine.drawing.clear(record_undo=True)
        self.viewport_model.active_ruler_points.clear()
        self.viewport_model.selected_entity_ids.clear()
        self.current_project_path = None
        self.viewport_model.zoom_extents()
        self.cad_view.render()

    def _on_save_project(self) -> None:
        path = self.current_project_path or Path("projeto_vitacad.json")
        try:
            save_project_json(self.engine.drawing, path)
            self.current_project_path = path
        except Exception:
            pass

    def _on_open_project(self) -> None:
        path = Path("projeto_vitacad.json")
        if path.exists():
            try:
                if path.suffix.lower() == ".dxf":
                    dwg = load_dxf(path)
                    self.engine.drawing = dwg
                    self.viewport_model.engine = self.engine
                else:
                    dwg = load_project_json(path)
                    self.engine.drawing = dwg
                    self.viewport_model.engine = self.engine
                self.current_project_path = path
                self.viewport_model.zoom_extents()
                self.cad_view.render()
            except Exception:
                pass

    def _on_export_dxf(self) -> None:
        try:
            save_dxf(self.engine.drawing, Path("exportado.dxf"))
        except Exception:
            pass

    def _on_export_png(self) -> None:
        try:
            export_view_to_png(self.engine.drawing, Path("vista_vitacad.png"))
        except Exception:
            pass

    def run(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            print("Aviso: DearPyGui não disponível para execução da GUI.")
            return
        dpg.show_viewport()
        self.on_viewport_resize()
        dpg.start_dearpygui()
        dpg.destroy_context()
        set_dpg_initialized(False)


def main() -> None:
    app = TopoCadApp()
    app.setup_gui()
    app.run()


if __name__ == "__main__":
    main()
