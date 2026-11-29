"""Ponto de entrada do Software Topografico CAD estilo Metrica TOPO.

Construido com Python 3.11+, DearPyGui e bibliotecas cientificas e geodesicas.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _get_dpg():
    """Importacao lazy e verificacao segura de contexto DearPyGui."""
    try:
        import dearpygui.dearpygui as dpg
        dpg.is_dearpygui_running()
        return dpg
    except Exception:
        return None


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
    """Gerenciador da aplicacao Desktop Topografica CAD."""

    def __init__(self):
        self.viewport_model = CadViewportModel(width=1000.0, height=700.0)
        self.cad_view = DearPyGuiCadViewport(self.viewport_model)

        # Instanciacao dos dialogos tecnicos integrados
        self.dlg_import_points = ImportPointsDialog(self.viewport_model)
        self.dlg_sigef = SigefDialog(self.viewport_model)
        self.dlg_memorial = MemorialDialog(self.viewport_model)
        self.dlg_subdivision = SubdivisionDialog(self.viewport_model)
        self.dlg_mdt = MdtTerrainDialog(self.viewport_model)
        self.dlg_export_sheet = ExportCadSheetDialog(self.viewport_model)

        self._populate_demo_data()

    def _populate_demo_data(self) -> None:
        """Carrega poligonal topografica de demonstracao (gleba rural)."""
        demo_vertices = [
            (500000.0, 8000000.0, 750.0),
            (500250.0, 8000000.0, 752.5),
            (500300.0, 8000200.0, 758.0),
            (500150.0, 8000250.0, 755.0),
            (500000.0, 8000180.0, 751.0),
        ]

        # Adiciona poligono perimetral
        self.viewport_model.add_polygon_entity(
            demo_vertices,
            layer_name="PERIMETRO",
            color_rgb=(255, 50, 50),
            thickness=2.5,
        )

        # Adiciona vertices rotulados
        for idx, (x, y, z) in enumerate(demo_vertices):
            self.viewport_model.add_point_entity(
                x,
                y,
                z,
                layer_name="VERTICES",
                name=f"M-0{idx + 1}",
                color_rgb=(50, 255, 50),
            )

        # Ajusta visada para caber toda a gleba
        self.viewport_model.zoom_extents()

    def setup_gui(self) -> None:
        """Cria e organiza todos os containers e menus da aplicacao."""
        try:
            import dearpygui.dearpygui as dpg
        except ImportError:
            return

        dpg.create_context()
        dpg.create_viewport(
            title="Software Topográfico CAD - [Georreferenciamento & Engenharia]",
            width=1280,
            height=800,
            min_width=900,
            min_height=600,
        )

        # Janela principal de tela cheia
        with dpg.window(tag="main_window", no_title_bar=True, no_resize=True, no_move=True):
            # 1. Barra Superior de Menus Tecnicos Integrados
            with dpg.menu_bar():
                with dpg.menu(label="Arquivo"):
                    dpg.add_menu_item(label="Novo Projeto", callback=lambda: self._on_new_project())
                    dpg.add_menu_item(label="Importar Coordenadas (ASCII/CSV)...", callback=lambda: ImportPointsDialog(self.viewport_model).show())
                    dpg.add_separator()
                    dpg.add_menu_item(label="Exportar Prancha CAD (.DXF)...", callback=lambda: ExportCadSheetDialog(self.viewport_model).show())
                    dpg.add_menu_item(label="Exportar Planilha SIGEF (.ODS)...", callback=lambda: SigefDialog(self.viewport_model).show())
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
                    dpg.add_menu_item(label="Sobre o Software Topográfico CAD", callback=lambda: None)

            # 2. Layout Central Dividido: Painel Esquerdo (Camadas/Propriedades) + Viewport CAD
            with dpg.group(horizontal=True):
                # Painel Lateral de Camadas e Propriedades
                with dpg.child_window(width=260, autosize_y=True, tag="left_sidebar"):
                    dpg.add_text("GERENCIADOR DE CAMADAS", color=(0, 220, 255))
                    dpg.add_separator()

                    # Tabela de Camadas (Layers)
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

                # Viewport CAD (Área de Desenho)
                with dpg.group():
                    self.cad_view.build_ui()

            # 3. Barra de Status Inferior com Coordenadas e Medições
            with dpg.group(horizontal=True):
                dpg.add_text("E: 500.000,000 m  |  N: 8.000.000,000 m", tag=self.cad_view.tag_status_coords, color=(0, 255, 128))
                dpg.add_text(" | ", color=(100, 100, 100))
                dpg.add_text("Pronto.", tag=self.cad_view.tag_status_measure, color=(255, 255, 0))
                dpg.add_text(" | ", color=(100, 100, 100))
                dpg.add_text("SNAP: VÉRTICE / ENDPOINT", tag=self.cad_view.tag_status_snap, color=(120, 200, 255))

        dpg.setup_dearpygui()
        dpg.set_primary_window("main_window", True)
        self.cad_view.render()

    def _on_layer_toggle(self, layer_name: str, visible: bool) -> None:
        """Altera a visibilidade da camada."""
        if layer_name in self.viewport_model.layers:
            self.viewport_model.layers[layer_name].visible = visible
            self.cad_view.render()

    def _toggle_snap(self, snap_mode: SnapMode, enabled: bool) -> None:
        """Habilita ou desabilita um modo de snap magnetico."""
        if enabled:
            self.viewport_model.enabled_snaps.add(snap_mode)
        else:
            self.viewport_model.enabled_snaps.discard(snap_mode)

    def _on_new_project(self) -> None:
        """Reinicia o projeto CAD."""
        self.viewport_model.entities.clear()
        self.viewport_model.active_ruler_points.clear()
        self.cad_view.render()

    def run(self) -> None:
        """Inicia a execucao da interface grafica."""
        dpg = _get_dpg()
        if not dpg:
            print("Aviso: DearPyGui nao disponivel para execucao da GUI.")
            return
        dpg.show_viewport()
        dpg.start_dearpygui()
        dpg.destroy_context()


def main() -> None:
    """Funcao de entrada principal."""
    app = TopoCadApp()
    app.setup_gui()
    app.run()


if __name__ == "__main__":
    main()
