"""Ponto de entrada oficial do Software Topográfico CAD (VitaCAD)."""

from __future__ import annotations
import sys
from pathlib import Path
import ctypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception: pass

from core.cad_engine import CadEngine
from ui.cad_viewport import CadViewportModel, DearPyGuiCadViewport, _get_dpg, set_dpg_initialized
from ui.dialogs import (
    EarthworkDialog, ExportCadSheetDialog, ImportPointsDialog,
    MdtTerrainDialog, MemorialDialog, SigefDialog, SubdivisionDialog, TraverseDialog,
)

class TopoCadApp:
    def __init__(self):
        self.engine = CadEngine()
        self.viewport_model = CadViewportModel(engine=self.engine, width=980.0, height=680.0)
        self.cad_view = DearPyGuiCadViewport(self.viewport_model)

    def _on_new_project(self):
        self.engine.drawing.clear(record_undo=True)
        self.viewport_model.active_ruler_points.clear()
        self.viewport_model.zoom_extents()
        self.cad_view.render()

    def setup_gui(self):
        import dearpygui.dearpygui as dpg
        dpg.create_context()
        set_dpg_initialized(True)
        dpg.create_viewport(title="VitaCAD", width=1280, height=800)
        with dpg.window(tag="main_window"):
            self.cad_view.build_ui()
        dpg.setup_dearpygui()
        dpg.set_primary_window("main_window", True)

    def run(self):
        import dearpygui.dearpygui as dpg
        dpg.show_viewport()
        dpg.start_dearpygui()
        dpg.destroy_context()

def main():
    app = TopoCadApp()
    app.setup_gui()
    app.run()

if __name__ == "__main__":
    main()
