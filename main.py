"""Ponto de entrada oficial do Software Topográfico CAD (VitaCAD)."""

from __future__ import annotations

import ctypes
import os
import sys


try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


os.environ["PYTHONIOENCODING"] = "utf-8"

try:
    ctypes.windll.kernel32.SetConsoleOutputCP(65001)
except Exception:
    pass


from core.cad_engine import CadEngine
from ui.cad_viewport import (
    CadViewportModel,
    DearPyGuiCadViewport,
    set_dpg_initialized,
)


class TopoCadApp:
    def __init__(self):
        self.engine = CadEngine()
        self.viewport_model = CadViewportModel(
            engine=self.engine,
            width=980.0,
            height=680.0,
        )
        self.cad_view = DearPyGuiCadViewport(self.viewport_model)
        self._resize_callback_registered = False

    def _on_new_project(self):
        self.engine.drawing.clear(record_undo=True)
        self.viewport_model.active_ruler_points.clear()
        self.viewport_model.drawing_points = []
        self.viewport_model.zoom_extents()
        self.cad_view.render()

    def _on_viewport_resize(self):
        """Atualiza o layout e a câmera quando a viewport é redimensionada."""
        import dearpygui.dearpygui as dpg

        if not self._resize_callback_registered:
            return

        vp_w = dpg.get_viewport_client_width()
        vp_h = dpg.get_viewport_client_height()

        self.cad_view.resize(vp_w, vp_h)

    def setup_gui(self):
        import dearpygui.dearpygui as dpg

        dpg.create_context()
        set_dpg_initialized(True)

        dpg.create_viewport(
            title="VitaCAD",
            width=1280,
            height=800,
            min_width=900,
            min_height=600,
        )

        self.cad_view.build_ui()

        dpg.setup_dearpygui()
        dpg.set_primary_window(self.cad_view.tag_main_window, True)

        self._resize_callback_registered = True
        dpg.set_viewport_resize_callback(self._on_viewport_resize)

        self._on_viewport_resize()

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
