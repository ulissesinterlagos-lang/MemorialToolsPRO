"""Ponto de entrada oficial do Software Topografico CAD (VitaCAD).

Construido com Python 3.11+, DearPyGui e modulos independentes em core/.
Nenhum codigo matematico reside na interface grafica.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ativacao de DPI Awareness no Windows antes de qualquer inicializacao de GUI
try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from core.drawing_layout import DrawingLayoutOptions, PaperSize, StampData, generate_cad_sheet
from core.geodesy import format_dms, polygon_area_and_perimeter
from core.importers_points import TopoPoint
from core.memorial import MemorialStandard, MemorialVertex
from ui.cad_viewport import (
    CadEntity,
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
    """Gerenciador principal da aplicacao Desktop Topografica CAD (VitaCAD)."""

    def __init__(self):
        # Inicializa o modelo de dados do CAD estritamente vazio (Estado inicial limpo - TASK-15)
        self.viewport_model = CadViewportModel(width=980.0, height=680.0)
        self.cad_view = DearPyGuiCadViewport(self.viewport_model)

        # Instanciacao dos dialogos tecnicos integrados
        self.dlg_import_points = ImportPointsDialog(self.viewport_model)
        self.dlg_sigef = SigefDialog(self.viewport_model)
        self.dlg_memorial = MemorialDialog(self.viewport_model)
        self.dlg_subdivision = SubdivisionDialog(self.viewport_model)
        self.dlg_mdt = MdtTerrainDialog(self.viewport_model)
        self.dlg_export_sheet = ExportCadSheetDialog(self.viewport_model)

    def on_viewport_resize(self) -> None:
        """Callback responsivo acionado no redimensionamento da janela viewport."""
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

        sidebar_width = 260
        status_height = 28
        menu_height = 24
        toolbar_height = 36
        padding_h = 16
        padding_w = 20

        main_content_height = max(100, vh - menu_height - status_height - padding_h)

        if dpg.does_item_exist("left_sidebar"):
            dpg.set_item_width("left_sidebar", sidebar_width)
            dpg.set_item_height("left_sidebar", main_content_height)

        if dpg.does_item_exist("layers_scroll_child"):
            layers_child_height = max(80, main_content_height - 200)
            dpg.set_item_height("layers_scroll_child", layers_child_height)

        canvas_w = max(100, vw - sidebar_width - padding_w)
        canvas_h = max(100, main_content_height - toolbar_height - 4)

        if dpg.does_item_exist("canvas_content_group"):
            dpg.set_item_width("canvas_content_group", canvas_w)
            dpg.set_item_height("canvas_content_group", main_content_height)

        self.cad_view.resize(canvas_w, canvas_h)

    def setup_gui(self) -> None:
        """Cria e organiza todos os containers e menus da aplicacao com layout responsivo."""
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
            # 1. Barra Superior de Menus Tecnicos Integrados
            with dpg.menu_bar():
                with dpg.menu(label="Arquivo"):
                    dpg.add_menu_item(label="Novo Projeto", callback=lambda: self._on_new_project())
                    dpg.add_menu_item(label="Importar Coordenadas (ASCII/CSV)...", callback=lambda: ImportPointsDialog(self.viewport_model).show())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Exportar Prancha CAD (.DXF)...", callback=lambda: ExportCadSheetDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Exportar Planilha SIGEF (.ODS)...", callback=lambda: SigefDialog(self.viewport_model).show())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Sair", callback=lambda: dpg.destroy_context())

                with dpg.menu(label="Topografia & Poligonais"):
                    dpg.add_menu_item(label="Calcular e Compensar Poligonal (NBR 13133)...", callback=lambda: TraverseDialog(self.viewport_model).show())

                with dpg.menu(label="MDT & Terraplenagem"):
                    dpg.add_menu_item(label="Gerar Malha Triangular & Curvas de Nível...", callback=lambda: MdtTerrainDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Cálculo de Volumes (Corte e Aterro)...", callback=lambda: EarthworkDialog(self.viewport_model).show())

                with dpg.menu(label="Parcelamento"):
                    dpg.add_menu_item(label="Desmembramento Paralelo...", callback=lambda: SubdivisionDialog(self.viewport_model).show())

                with dpg.menu(label="Documentos"):
                    dpg.add_menu_item(label="Memorial Descritivo & Certificações (.docx)...", callback=lambda: MemorialDialog(self.viewport_model).show())

                with dpg.menu(label="Ajuda"):
                    dpg.add_menu_item(label="Sobre o VitaCAD", callback=lambda: None)

            # 2. Layout Central Dividido: Painel Esquerdo + Viewport CAD
            with dpg.group(horizontal=True):
                with dpg.child_window(width=260, tag="left_sidebar", no_scrollbar=True, no_scroll_with_mouse=True):
                    dpg.add_text("GERENCIADOR DE CAMADAS", color=(0, 220, 255))
                    dpg.add_separator()

                    with dpg.child_window(tag="layers_scroll_child", height=240, no_scrollbar=False):
                        with dpg.table(header_row=True, resizable=True, policy=dpg.mvTable_SizingStretchProp):
                            dpg.add_table_column(label="Ativa", width_fixed=True, init_width_or_weight=40)
                            dpg.add_table_column(label="Camada")
                            dpg.add_table_column(label="Cor", width_fixed=True, init_width_or_weight=35)

                            for name, lay in self.viewport_model.layers.items():
                                with dpg.table_row():
                                    dpg.add_checkbox(
                                        default_value=lay.visible,
                                        user_data=name,
                                        callback=lambda s, app_data, user_data: self._on_layer_toggle(user_data, app_data),
                                    )
                                    dpg.add_text(name)
                                    dpg.add_color_button(
                                        default_value=(*lay.color_rgb, 255),
                                        no_alpha=True,
                                        width=24,
                                        height=18,
                                    )

                    dpg.add_spacer(height=12)
                    dpg.add_text("MODOS DE SNAP MAGNÉTICO", color=(0, 220, 255))
                    dpg.add_separator()
                    dpg.add_checkbox(label="Vértice / Ponto", default_value=True, callback=lambda s, a: self._toggle_snap(SnapMode.VERTEX, a))
                    dpg.add_checkbox(label="Ponto Final (Endpoint)", default_value=True, callback=lambda s, a: self._toggle_snap(SnapMode.ENDPOINT, a))
                    dpg.add_checkbox(label="Ponto Médio (Midpoint)", default_value=True, callback=lambda s, a: self._toggle_snap(SnapMode.MIDPOINT, a))
                    dpg.add_checkbox(label="Mais Próximo (Nearest)", default_value=False, callback=lambda s, a: self._toggle_snap(SnapMode.NEAREST, a))

                with dpg.child_window(tag="canvas_content_group", no_scrollbar=True, no_scroll_with_mouse=True, border=False):
                    self.cad_view.build_ui()

            # 3. Barra de Status Fixa no Rodapé
            with dpg.child_window(tag="status_bar_child", height=28, no_scrollbar=True, no_scroll_with_mouse=True, border=False):
                with dpg.group(horizontal=True):
                    dpg.add_text("E: 0,000 m  |  N: 0,000 m", tag=self.cad_view.tag_status_coords, color=(0, 255, 128))
                    dpg.add_text(" | ", color=(100, 100, 100))
                    dpg.add_text("Pronto.", tag=self.cad_view.tag_status_measure, color=(255, 255, 0))
                    dpg.add_text(" | ", color=(100, 100, 100))
                    dpg.add_text("SNAP: VÉRTICE / ENDPOINT / MIDPOINT", tag=self.cad_view.tag_status_snap, color=(120, 200, 255))

        dpg.set_viewport_resize_callback(lambda s, a: self.on_viewport_resize())

        dpg.setup_dearpygui()
        dpg.set_primary_window("main_window", True)
        self.cad_view.render()

    def _on_layer_toggle(self, layer_name: str, visible: bool) -> None:
        if layer_name in self.viewport_model.layers:
            self.viewport_model.layers[layer_name].visible = visible
            self.cad_view.render()

    def _toggle_snap(self, snap_mode: SnapMode, enabled: bool) -> None:
        if enabled:
            self.viewport_model.enabled_snaps.add(snap_mode)
        else:
            self.viewport_model.enabled_snaps.discard(snap_mode)

    def _on_new_project(self) -> None:
        """Reinicia o projeto CAD com tela limpa."""
        self.viewport_model.entities.clear()
        self.viewport_model.active_ruler_points.clear()
        self.viewport_model.zoom_extents()
        self.cad_view.render()

    def run(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            print("Aviso: DearPyGui nao disponivel para execucao da GUI.")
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
