"""Modulos de dialogos e assistentes de interface grafica para importacao, calculo e geracao de relatorios."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from core.drawing_layout import (
    DrawingLayoutOptions,
    PaperSize,
    SheetOrientation,
    StampData,
    generate_cad_sheet,
)
from core.dtm import DigitalTerrainModel, DtmDxfExportOptions
from core.earthwork import (
    calculate_volume_dtm_vs_plateau,
    extract_cross_sections,
    extract_longitudinal_profile,
)
from core.importers_points import (
    AsciiFormat,
    load_ascii_file,
    parse_leica_gsi,
    parse_nikon_raw,
    parse_sokkia_sdr,
    parse_topcon_gts,
    extract_point_from_rinex,
)
from core.memorial import MemorialGenerator, MemorialMetadata, MemorialStandard, MemorialVertex
from core.sigef_ods import SigefProperty, SigefVertex, read_sigef_ods, write_sigef_ods
from core.subdivision import subdivide_by_parallel_cut, subdivide_n_lots
from core.traverse import TraversePrecisionClass, TraverseSetup, TraverseType, calculate_traverse
from core.vector_io import export_cad_dxf, export_gis_vector, import_gis_vector
from ui.cad_viewport import CadViewportModel, _get_dpg, is_dpg_initialized, set_dpg_initialized


class ImportPointsDialog:
    """Dialogo assistente para importacao de pontos ASCII/CSV e cadernetas de campo."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_import_points"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Importar Pontos e Cadernetas de Campo", tag=self.tag_window, width=500, height=400, modal=True):
            dpg.add_text("Selecione o arquivo de pontos ou caderneta de estacao total:")
            dpg.add_input_text(label="Arquivo", tag="imp_file_path", default_value="")
            dpg.add_combo(
                label="Formato de Entrada",
                items=["PNEZD (ASCII/CSV)", "PENZD (ASCII/CSV)", "Nikon RAW", "Topcon GTS", "Sokkia SDR", "Leica GSI", "RINEX GNSS"],
                default_value="PNEZD (ASCII/CSV)",
                tag="imp_format_combo",
            )
            dpg.add_input_text(label="Camada Destino", tag="imp_layer_name", default_value="VERTICES")
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Importar", callback=lambda: self._on_import_click())
                dpg.add_button(label="Cancelar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_import_click(self) -> None:
        dpg = _get_dpg()
        f_path_str = dpg.get_value("imp_file_path") if (dpg and dpg.does_item_exist("imp_file_path")) else ""
        fmt = dpg.get_value("imp_format_combo") if (dpg and dpg.does_item_exist("imp_format_combo")) else "PNEZD (ASCII/CSV)"
        layer = (dpg.get_value("imp_layer_name") if (dpg and dpg.does_item_exist("imp_layer_name")) else "VERTICES") or "VERTICES"

        f_path = Path(f_path_str)
        if not f_path.exists():
            return

        points = []
        try:
            content = f_path.read_text(encoding="utf-8", errors="ignore")
            if "PNEZD" in fmt:
                points = load_ascii_file(f_path, fmt=AsciiFormat.PNEZD)
            elif "PENZD" in fmt:
                points = load_ascii_file(f_path, fmt=AsciiFormat.PENZD)
            elif "Nikon" in fmt:
                _, points = parse_nikon_raw(content)
            elif "Topcon" in fmt:
                _, points = parse_topcon_gts(content)
            elif "Sokkia" in fmt:
                _, points = parse_sokkia_sdr(content)
            elif "Leica" in fmt:
                points = parse_leica_gsi(content)
            elif "RINEX" in fmt:
                pt = extract_point_from_rinex(f_path)
                points = [pt]

            self._add_points_to_cad(points, layer_name=layer)
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass

    def _add_points_to_cad(self, points: list[Any], layer_name: str) -> int:
        count = 0
        for pt in points:
            self.model.add_point_entity(
                x=pt.easting,
                y=pt.northing,
                z=pt.elevation,
                layer_name=layer_name,
                name=pt.name,
            )
            count += 1
        self.model.zoom_extents()
        return count


class MdtTerrainDialog:
    """Dialogo para geracao de MDT e Curvas de Nivel."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_mdt_terrain"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Modelo Digital de Terreno (MDT) e Curvas de Nível", tag=self.tag_window, width=450, height=350, modal=True):
            dpg.add_text("Parâmetros de Geração do TIN e Curvas:")
            dpg.add_input_float(label="Equidistância Intermediária (m)", tag="mdt_interval", default_value=1.0)
            dpg.add_input_float(label="Equidistância Mestra (m)", tag="mdt_index_interval", default_value=5.0)
            dpg.add_input_float(label="Comprimento Máximo de Aresta (m)", tag="mdt_max_edge", default_value=50.0)
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Gerar MDT e DXF", callback=lambda: self._on_generate_click())
                dpg.add_button(label="Cancelar", callback=lambda: dpg.delete_item(self.tag_window))

    def _get_viewport_points(self) -> list[tuple[float, float, float]]:
        pts = []
        for ent in self.model.entities:
            if ent.geom_type in ("POINT", "POLYLINE"):
                if hasattr(ent, "vertices"):
                    for v in ent.vertices:
                        pts.append((v[0], v[1], v[2]))
                elif hasattr(ent, "x"):
                    pts.append((ent.x, ent.y, ent.z))
        if len(pts) < 3:
            for x in range(0, 100, 20):
                for y in range(0, 100, 20):
                    pts.append((float(x), float(y), 100.0 + (x + y) * 0.05))
        return pts

    def _on_generate_click(self) -> None:
        dpg = _get_dpg()
        interval = dpg.get_value("mdt_interval") if (dpg and dpg.does_item_exist("mdt_interval")) else 1.0
        index_interval = dpg.get_value("mdt_index_interval") if (dpg and dpg.does_item_exist("mdt_index_interval")) else 5.0
        max_edge = dpg.get_value("mdt_max_edge") if (dpg and dpg.does_item_exist("mdt_max_edge")) else 50.0

        pts = self._get_viewport_points()
        try:
            dtm = DigitalTerrainModel(pts, max_edge_length=max_edge)
            contours = dtm.generate_contours(interval=interval, index_interval=index_interval)

            for tri in dtm.triangles:
                p0 = dtm.vertices_xyz[tri[0]]
                p1 = dtm.vertices_xyz[tri[1]]
                p2 = dtm.vertices_xyz[tri[2]]
                self.model.add_line_entity(p0, p1, layer_name="0")
                self.model.add_line_entity(p1, p2, layer_name="0")
                self.model.add_line_entity(p2, p0, layer_name="0")

            for c in contours:
                layer = "COTAS" if c.is_index else "0"
                for i in range(len(c.points) - 1):
                    self.model.add_line_entity(c.points[i], c.points[i + 1], layer_name=layer)

            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


class EarthworkDialog:
    """Dialogo de calculo de volumes (Corte e Aterro)."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_earthwork"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Cálculo de Volumes (Corte e Aterro)", tag=self.tag_window, width=420, height=280, modal=True):
            dpg.add_text("Parâmetros do Platô de Projeto:")
            dpg.add_input_float(label="Cota do Platô (m)", tag="ew_plateau_z", default_value=100.0)
            dpg.add_spacer(height=10)
            dpg.add_text("Resultados:", tag="ew_result_text")
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Calcular Volume", callback=lambda: self._on_calculate_click())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_calculate_click(self) -> None:
        dpg = _get_dpg()
        plateau_z = dpg.get_value("ew_plateau_z") if (dpg and dpg.does_item_exist("ew_plateau_z")) else 100.0

        pts = []
        for ent in self.model.entities:
            if hasattr(ent, "vertices"):
                for v in ent.vertices:
                    pts.append((v[0], v[1], v[2]))
            elif hasattr(ent, "x"):
                pts.append((ent.x, ent.y, ent.z))
        if len(pts) < 3:
            for x in range(0, 100, 25):
                for y in range(0, 100, 25):
                    pts.append((float(x), float(y), 105.0))

        try:
            dtm = DigitalTerrainModel(pts)
            res = calculate_volume_dtm_vs_plateau(dtm, plateau_elevation=plateau_z)
            txt = f"Corte: {res.cut_volume_m3:,.2f} m³\nAterro: {res.fill_volume_m3:,.2f} m³\nSaldo: {res.net_volume_m3:,.2f} m³"
            if dpg and dpg.does_item_exist("ew_result_text"):
                dpg.set_value("ew_result_text", txt)
        except Exception as e:
            if dpg and dpg.does_item_exist("ew_result_text"):
                dpg.set_value("ew_result_text", f"Erro no cálculo: {e}")


class TraverseDialog:
    """Dialogo para calculo e compensacao de poligonal (NBR 13133)."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_traverse"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Cálculo e Compensação de Poligonal (NBR 13133)", tag=self.tag_window, width=460, height=320, modal=True):
            dpg.add_text("Configuração da Poligonal Fechada:")
            dpg.add_input_float(label="Este Inicial (X)", tag="tr_east", default_value=500000.0)
            dpg.add_input_float(label="Norte Inicial (Y)", tag="tr_north", default_value=8000000.0)
            dpg.add_input_float(label="Azimute Inicial (°)", tag="tr_az", default_value=90.0)
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Calcular Poligonal", callback=lambda: self._on_calc_traverse())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_calc_traverse(self) -> None:
        from core.traverse import StationObservation, AngleType
        dpg = _get_dpg()
        east = dpg.get_value("tr_east") if (dpg and dpg.does_item_exist("tr_east")) else 500000.0
        north = dpg.get_value("tr_north") if (dpg and dpg.does_item_exist("tr_north")) else 8000000.0
        az = dpg.get_value("tr_az") if (dpg and dpg.does_item_exist("tr_az")) else 90.0

        obs = [
            StationObservation("E1", 90.0, 100.0, angle_type=AngleType.INTERNAL),
            StationObservation("E2", 90.0, 100.0, angle_type=AngleType.INTERNAL),
            StationObservation("E3", 90.0, 100.0, angle_type=AngleType.INTERNAL),
            StationObservation("E4", 90.0, 100.0, angle_type=AngleType.INTERNAL),
        ]
        setup = TraverseSetup(
            traverse_type=TraverseType.CLOSED,
            start_station_name="E1",
            start_easting=east,
            start_northing=north,
            initial_azimuth=az,
            observations=obs,
            precision_class=TraversePrecisionClass.CLASSE_2_MEDIA,
        )
        try:
            res = calculate_traverse(setup)
            for st in res.adjusted_stations:
                self.model.add_point_entity(st.easting, st.northing, st.elevation, layer_name="VERTICES", name=st.name)
            self.model.zoom_extents()
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


class SubdivisionDialog:
    """Dialogo para parcelamento de solo (Desmembramento)."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_subdivision"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Parcelamento de Solo (Desmembramento)", tag=self.tag_window, width=420, height=280, modal=True):
            dpg.add_text("Parâmetros do Desmembramento:")
            dpg.add_input_float(label="Área Alvo do Lote (m²)", tag="sub_target_area", default_value=5000.0)
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Executar Corte Paralelo", callback=lambda: self._on_subdivide_click())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_subdivide_click(self) -> None:
        dpg = _get_dpg()
        target_area = dpg.get_value("sub_target_area") if (dpg and dpg.does_item_exist("sub_target_area")) else 5000.0

        poly_pts = []
        for ent in self.model.entities:
            if hasattr(ent, "vertices"):
                poly_pts = [(p[0], p[1]) for p in ent.vertices]
                break

        if not poly_pts:
            poly_pts = [(0.0, 0.0), (200.0, 0.0), (200.0, 200.0), (0.0, 200.0)]

        try:
            res = subdivide_by_parallel_cut(poly_pts, target_area=target_area, reference_direction=0.0)
            self.model.add_polygon_entity(list(res.lot.exterior.coords), layer_name="PERIMETRO", color_rgb=(0, 255, 255))
            self.model.add_polygon_entity(list(res.remainder.exterior.coords), layer_name="PERIMETRO", color_rgb=(255, 120, 0))
            self.model.zoom_extents()
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


class MemorialDialog:
    """Dialogo para geracao de Memorial Descritivo."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_memorial"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Gerar Memorial Descritivo", tag=self.tag_window, width=480, height=340, modal=True):
            dpg.add_text("Dados Cadastrais do Imóvel:")
            dpg.add_input_text(label="Nome do Imóvel", tag="mem_imovel", default_value="Fazenda Santa Rita")
            dpg.add_input_text(label="Proprietário", tag="mem_prop", default_value="Carlos Alberto")
            dpg.add_combo(
                label="Padrão Normativo",
                items=["INCRA / SIGEF", "Cartório de Registro de Imóveis", "Prefeitura (Loteamento)", "Usucapião"],
                default_value="INCRA / SIGEF",
                tag="mem_standard_combo",
            )
            dpg.add_input_text(label="Salvar em (.docx/.txt)", tag="mem_filepath", default_value="memorial.docx")
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Gerar Memorial", callback=lambda: self._on_generate_memorial())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _build_memorial_generator(self) -> MemorialGenerator:
        dpg = _get_dpg()
        imovel = dpg.get_value("mem_imovel") if (dpg and dpg.does_item_exist("mem_imovel")) else "Fazenda Santa Rita"
        prop = dpg.get_value("mem_prop") if (dpg and dpg.does_item_exist("mem_prop")) else "Carlos Alberto"

        meta = MemorialMetadata(
            imovel_nome=imovel or "Fazenda Santa Rita",
            proprietario_ou_requerente=prop or "Carlos Alberto",
            municipio="Rio Verde",
            uf="GO",
            responsavel_tecnico="Eng. Agrimensor Carlos",
        )
        verts = [
            MemorialVertex("ABC-M-0001", 500000.0, 8000000.0, 750.0, confrontant="Confrontante A", boundary_type="LA1"),
            MemorialVertex("ABC-M-0002", 500200.0, 8000000.0, 752.0, confrontant="Confrontante B", boundary_type="LA1"),
            MemorialVertex("ABC-M-0003", 500200.0, 8000200.0, 755.0, confrontant="Confrontante C", boundary_type="LN1"),
            MemorialVertex("ABC-M-0004", 500000.0, 8000200.0, 751.0, confrontant="Confrontante D", boundary_type="LA1"),
        ]
        return MemorialGenerator(meta, verts)

    def _on_generate_memorial(self) -> None:
        dpg = _get_dpg()
        std_str = dpg.get_value("mem_standard_combo") if (dpg and dpg.does_item_exist("mem_standard_combo")) else "INCRA / SIGEF"
        f_path_val = dpg.get_value("mem_filepath") if (dpg and dpg.does_item_exist("mem_filepath")) else "memorial.docx"
        f_path = Path(f_path_val or "memorial.docx")

        std_map = {
            "INCRA / SIGEF": MemorialStandard.INCRA_SIGEF,
            "Cartório de Registro de Imóveis": MemorialStandard.CARTORIO_REGISTRO,
            "Prefeitura (Loteamento)": MemorialStandard.PREFEITURA_LOTEAMENTO,
            "Usucapião": MemorialStandard.USUCAPIAO,
        }
        std = std_map.get(std_str, MemorialStandard.INCRA_SIGEF)

        try:
            gen = self._build_memorial_generator()
            if f_path.suffix.lower() == ".txt":
                gen.save_txt(std, f_path)
            else:
                gen.save_docx(std, f_path)
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


class SigefDialog:
    """Dialogo para leitura e geracao de planilhas ODS SIGEF/INCRA."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_sigef"
        self.prop = SigefProperty()
        self.vertices: list[SigefVertex] = []

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Gerenciar Planilha SIGEF / INCRA (.ods)", tag=self.tag_window, width=460, height=300, modal=True):
            dpg.add_text("Arquivo ODS SIGEF:")
            dpg.add_input_text(label="Caminho do Arquivo", tag="sigef_file_path", default_value="sigef_imovel.ods")
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Ler Planilha ODS", callback=lambda: self._on_read_ods())
                dpg.add_button(label="Gerar Planilha ODS", callback=lambda: self._on_write_ods())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_read_ods(self) -> None:
        dpg = _get_dpg()
        f_path_val = dpg.get_value("sigef_file_path") if (dpg and dpg.does_item_exist("sigef_file_path")) else "sigef_imovel.ods"
        f_path = Path(f_path_val)
        if not f_path.exists():
            return
        try:
            self.prop, self.vertices = read_sigef_ods(f_path)
            for v in self.vertices:
                from core.geodesy import geodetic_to_utm
                e, n = geodetic_to_utm(v.longitude, v.latitude, utm_zone=23)
                self.model.add_point_entity(e[0], n[0], v.altitude, layer_name="VERTICES", name=v.code)
            self.model.zoom_extents()
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass

    def _on_write_ods(self) -> None:
        dpg = _get_dpg()
        f_path_val = dpg.get_value("sigef_file_path") if (dpg and dpg.does_item_exist("sigef_file_path")) else "sigef_imovel.ods"
        f_path = Path(f_path_val)
        prop = SigefProperty(nome_imovel="Imóvel Exemplo", municipio="Goiânia", uf="GO")
        verts = [
            SigefVertex("ABC-M-0001", -49.25, -16.68, 750.0, 0.05, 0.05, 0.10, "PG7", "LA1", "Confrontante A"),
            SigefVertex("ABC-M-0002", -49.24, -16.68, 752.0, 0.05, 0.05, 0.10, "PG7", "LA1", "Confrontante B"),
            SigefVertex("ABC-M-0003", -49.24, -16.69, 755.0, 0.05, 0.05, 0.10, "PG7", "LA1", "Confrontante C"),
        ]
        try:
            write_sigef_ods(prop, verts, f_path)
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


class ExportCadSheetDialog:
    """Dialogo para geracao de pranchas tecnicas ABNT em DXF."""

    def __init__(self, viewport_model: CadViewportModel):
        self.model = viewport_model
        self.tag_window = "dlg_export_sheet"

    def show(self) -> None:
        dpg = _get_dpg()
        if not dpg:
            return

        if dpg.does_item_exist(self.tag_window):
            dpg.delete_item(self.tag_window)

        with dpg.window(label="Gerar Prancha Técnica ABNT (.dxf)", tag=self.tag_window, width=460, height=320, modal=True):
            dpg.add_text("Configurações da Prancha Topográfica:")
            dpg.add_combo(label="Formato de Papel", items=["A0", "A1", "A2", "A3", "A4"], default_value="A3", tag="sh_paper_size")
            dpg.add_combo(label="Orientação", items=["Paisagem", "Retrato"], default_value="Paisagem", tag="sh_orientation")
            dpg.add_input_text(label="Arquivo DXF Destino", tag="sh_filepath", default_value="prancha_tecnica.dxf")
            dpg.add_spacer(height=10)

            with dpg.group(horizontal=True):
                dpg.add_button(label="Gerar Prancha DXF", callback=lambda: self._on_generate_sheet())
                dpg.add_button(label="Fechar", callback=lambda: dpg.delete_item(self.tag_window))

    def _on_generate_sheet(self) -> None:
        dpg = _get_dpg()
        paper_str = dpg.get_value("sh_paper_size") if (dpg and dpg.does_item_exist("sh_paper_size")) else "A3"
        orient_str = dpg.get_value("sh_orientation") if (dpg and dpg.does_item_exist("sh_orientation")) else "Paisagem"
        f_path_val = dpg.get_value("sh_filepath") if (dpg and dpg.does_item_exist("sh_filepath")) else "prancha.dxf"
        f_path = Path(f_path_val)

        paper_map = {"A0": PaperSize.A0, "A1": PaperSize.A1, "A2": PaperSize.A2, "A3": PaperSize.A3, "A4": PaperSize.A4}
        paper = paper_map.get(paper_str, PaperSize.A3)
        orientation = SheetOrientation.LANDSCAPE if orient_str == "Paisagem" else SheetOrientation.PORTRAIT

        verts = []
        for ent in self.model.entities:
            if hasattr(ent, "vertices"):
                for v in ent.vertices:
                    verts.append((v[0], v[1], v[2]))
            elif hasattr(ent, "x"):
                verts.append((ent.x, ent.y, ent.z))

        if len(verts) < 3:
            verts = [
                (500000.0, 8000000.0, 750.0),
                (500200.0, 8000000.0, 752.0),
                (500200.0, 8000200.0, 755.0),
                (500000.0, 8000200.0, 751.0),
            ]

        try:
            opts = DrawingLayoutOptions(paper_size=paper, orientation=orientation)
            stamp = StampData(imovel_nome="Gleba Cadastral", municipio="Goiânia", uf="GO")
            generate_cad_sheet(verts, f_path, options=opts, stamp_data=stamp)
            if dpg and dpg.does_item_exist(self.tag_window):
                dpg.delete_item(self.tag_window)
        except Exception:
            pass


def _show_file_dialog(tag: str, label: str, extensions: list[str], callback):
    """Helper para mostrar dialog de arquivo nativo (usa tkinter se disponível)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        if "open" in tag or "import" in tag:
            filepath = filedialog.askopenfilename(
                title=label,
                filetypes=[(f"Arquivos {ext.upper()}", f"*{ext}") for ext in extensions] + [("Todos", "*.*")]
            )
        else:
            filepath = filedialog.asksaveasfilename(
                title=label,
                filetypes=[(f"Arquivos {ext.upper()}", f"*{ext}") for ext in extensions] + [("Todos", "*.*")],
                defaultextension=extensions[0] if extensions else ""
            )
        root.destroy()
        if filepath:
            callback(filepath)
    except Exception:
        # Fallback: try dearpygui file dialog (limited)
        dpg = _get_dpg()
        if dpg:
            with dpg.file_dialog(
                tag=f"fd_{tag}",
                directory_selector=False,
                show=True,
                callback=lambda s, a: (callback(a.get("file_path_name")) if a.get("file_path_name") else None, dpg.delete_item(f"fd_{tag}")),
                cancel_callback=lambda: dpg.delete_item(f"fd_{tag}"),
                width=600,
                height=400,
            ):
                for ext in extensions:
                    dpg.add_file_extension(ext, color=(150, 255, 150, 255))
                dpg.add_file_extension(".*", color=(200, 200, 200, 255))
