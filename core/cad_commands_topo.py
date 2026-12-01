"""Comandos topográficos integrados ao motor CAD."""

import math
import re
from pathlib import Path

from core.cad_engine import CadCommand, parse_coordinate_string
from core.cad_model import LineEntity, PointEntity, PolylineEntity, TextEntity
from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_bearing,
    format_dms,
    polygon_area_and_perimeter,
    utm_to_geodetic,
    geodetic_to_utm,
)
from core.memorial import MemorialGenerator, MemorialMetadata, MemorialStandard, MemorialVertex
from core.sigef_ods import SigefProperty, SigefVertex, write_sigef_ods
from core.subdivision import subdivide_n_lots, subdivide_by_parallel_cut

class VerticesCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.start_number = 1

    def start(self) -> str:
        return "VERTICES: Informe prefixo (ex: M-):"

    def feed(self, user_input: str) -> str:
        prefix = user_input.strip() or "M-"
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys: 
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        
        poly = polys[-1]
        for i, v in enumerate(poly.vertices):
            txt = TextEntity(
                self.drawing.generate_id("TXT"),
                "VERTICES",
                text=f"{prefix}{self.start_number + i:02d}",
                position=(v[0] + 1, v[1] + 1, v[2]),
                height=2.0,
            )
            self.drawing.add_entity(txt)
        self.is_finished = True
        return "Vértices numerados."

class DistAzCommand(CadCommand):
    def start(self) -> str:
        self.pts = []
        return "DISTAZ: Informe o primeiro ponto:"

    def feed(self, user_input: str) -> str:
        from core.cad_engine import parse_coordinate_string
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt: return "Ponto inválido."
        self.pts.append(pt)
        if len(self.pts) == 2:
            p1, p2 = self.pts
            dist = calculate_horizontal_distance(p1[0], p1[1], p2[0], p2[1])
            az = calculate_azimuth(p1[0], p1[1], p2[0], p2[1])
            self.is_finished = True
            return f"Dist: {dist:.3f}m | Az: {format_dms(az)}"
        return "Informe o segundo ponto:"

class AreaCommand(CadCommand):
    def start(self) -> str:
        self.pts = []
        return "AREA: Informe vértices (Enter para calcular):"

    def feed(self, user_input: str) -> str:
        if not user_input.strip():
            area, perim = polygon_area_and_perimeter([(p[0], p[1]) for p in self.pts])
            self.is_finished = True
            return f"Área: {area:.2f} m² | Perímetro: {perim:.2f} m"
        from core.cad_engine import parse_coordinate_string
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if pt: self.pts.append(pt)
        return "Próximo vértice:"

class PoligonalCommand(CadCommand):
    def start(self) -> str:
        self.pts = []
        return "POLIGONAL: Informe vértices (Enter para fechar):"

    def feed(self, user_input: str) -> str:
        if not user_input.strip():
            poly = PolylineEntity(self.drawing.generate_id("POLI"), "PERIMETRO", vertices=self.pts, is_closed=True)
            self.drawing.add_entity(poly)
            self.is_finished = True
            return "Poligonal criada."
        from core.cad_engine import parse_coordinate_string
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if pt: self.pts.append(pt)
        return "Próximo vértice:"


class PontuarCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.prefix = "M-"
        self.start_number = 1

    def start(self) -> str:
        return "PONTUAR: Informe prefixo (ex: M-):"

    def feed(self, user_input: str) -> str:
        self.prefix = user_input.strip() or self.prefix
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        for i, v in enumerate(poly.vertices):
            self.drawing.add_entity(
                TextEntity(
                    self.drawing.generate_id("TXT"),
                    "VERTICES",
                    text=f"{self.prefix}{self.start_number + i:02d}",
                    position=(v[0] + 1, v[1] + 1, v[2]),
                    height=2.0,
                )
            )
        self.is_finished = True
        return "Vértices numerados."


class TextoPontosCommand(CadCommand):
    def start(self) -> str:
        return "TEXTOPONTOS: Informe tipo (numero/coord/dist):"

    def feed(self, user_input: str) -> str:
        mode = user_input.strip().lower() or "numero"
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        prefix = "M-"
        start = 1
        for i, v in enumerate(poly.vertices):
            n = start + i
            if mode == "numero":
                txt = f"{prefix}{n:02d}"
            elif mode == "coord":
                txt = f"{v[0]:.3f} , {v[1]:.3f}"
            elif mode == "dist":
                txt = f"{calculate_horizontal_distance(poly.vertices[0][0], poly.vertices[0][1], v[0], v[1]):.3f}"
            else:
                txt = f"{prefix}{n:02d}"
            self.drawing.add_entity(
                TextEntity(
                    self.drawing.generate_id("TXT"),
                    "TEXTOPONTOS",
                    text=txt,
                    position=(v[0], v[1], v[2]),
                    height=2.0,
                )
            )
        self.is_finished = True
        return "Textos criados."


class AutolineCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.prefix = "M-"
        self.start_number = 1

    def start(self) -> str:
        return "AUTOLINHA: Informe prefixo (ex: M-):"

    def feed(self, user_input: str) -> str:
        self.prefix = user_input.strip() or self.prefix
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        poly = polys[-1] if polys else None
        texts = sorted(
            [
                e
                for e in self.drawing.entities
                if isinstance(e, TextEntity) and str(e.layer) == "VERTICES" and str(e.text).startswith(self.prefix)
            ],
            key=lambda t: str(t.text),
        )
        pts = []
        for t in texts:
            num = str(t.text)[len(self.prefix):]
            if not num.isdigit():
                continue
            idx = int(num) - self.start_number
            if poly is not None and 0 <= idx < poly.num_vertices:
                pts.append(poly.vertices[idx])
        if len(pts) < 2:
            self.is_finished = True
            return "Pontos insuficientes para auto-linha."
        auto = PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=pts, is_closed=False)
        self.drawing.add_entity(auto)
        self.is_finished = True
        return "Auto-linha criada."


class RegiaoCommand(CadCommand):
    def start(self) -> str:
        return "REGIAO: Contorno fechado a partir de linhas."

    def feed(self, user_input: str) -> str:
        lines = [e for e in self.drawing.entities if isinstance(e, LineEntity)]
        if not lines:
            self.is_finished = True
            return "Nenhuma linha encontrada."
        pts: list[tuple[float, float, float]] = []
        for ln in lines:
            for p in (ln.start, ln.end):
                if not any(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 for q in pts):
                    pts.append(p)
        if len(pts) < 3:
            self.is_finished = True
            return "Pontos insuficientes para contorno."
        contorno = PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=pts, is_closed=True)
        self.drawing.add_entity(contorno)
        self.is_finished = True
        return "Contorno criado."


class InversorCommand(CadCommand):
    def start(self) -> str:
        return "INSVERT: Polilinha:"

    def feed(self, user_input: str) -> str:
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        poly.vertices = list(reversed(poly.vertices))
        self.is_finished = True
        return "Polilinha invertida."


class RemvertCommand(CadCommand):
    def start(self) -> str:
        return "REMVERT: Indice do vertice:"

    def feed(self, user_input: str) -> str:
        try:
            idx = int(user_input.strip())
        except ValueError:
            self.is_finished = True
            return "Indice invalido."
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if idx < 0 or idx >= len(poly.vertices):
            self.is_finished = True
            return "Vertice inexistente."
        poly.vertices.pop(idx)
        self.is_finished = True
        return "Vertice removido."


class QuebvertCommand(CadCommand):
    def start(self) -> str:
        return "QUEBVERT: Indice do vertice:"

    def feed(self, user_input: str) -> str:
        try:
            idx = int(user_input.strip())
        except ValueError:
            self.is_finished = True
            return "Indice invalido."
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if idx < 0 or idx >= len(poly.vertices):
            self.is_finished = True
            return "Vertice inexistente."
        vertex = poly.vertices[idx]
        poly.vertices.insert(idx + 1, vertex)
        self.is_finished = True
        return "Polilinha quebrada."


class RemsegCommand(CadCommand):
    def start(self) -> str:
        return "REMSEG: Indice do segmento:"

    def feed(self, user_input: str) -> str:
        try:
            idx = int(user_input.strip())
        except ValueError:
            self.is_finished = True
            return "Indice invalido."
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if idx < 0 or idx + 1 >= len(poly.vertices):
            self.is_finished = True
            return "Segmento inexistente."
        first = poly.vertices[idx]
        second = poly.vertices[idx + 1]
        poly.vertices = poly.vertices[: idx + 1]
        if len(poly.vertices) > 1:
            poly.vertices.append(second)
        self.is_finished = True
        return "Segmento removido."


class JuntarCommand(CadCommand):
    def start(self) -> str:
        return "JUNTAR: Linhas a juntar:"

    def feed(self, user_input: str) -> str:
        lines = [e for e in self.drawing.entities if isinstance(e, LineEntity)]
        if len(lines) < 2:
            self.is_finished = True
            return "Pontos insuficientes para juntar."
        pts: list[tuple[float, float, float]] = []
        for ln in lines:
            for p in (ln.start, ln.end):
                if not any(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 for q in pts):
                    pts.append(p)
        if len(pts) < 2:
            self.is_finished = True
            return "Pontos insuficientes para juntar."
        junta = PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=pts, is_closed=False)
        self.drawing.add_entity(junta)
        self.is_finished = True
        return "Linhas juntadas."


class VertdupCommand(CadCommand):
    def start(self) -> str:
        return "VERTDUP: Polilinha:"

    def feed(self, user_input: str) -> str:
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        cleaned: list[tuple[float, float, float]] = []
        for v in poly.vertices:
            if not cleaned or abs(v[0] - cleaned[-1][0]) > 1e-6 or abs(v[1] - cleaned[-1][1]) > 1e-6:
                cleaned.append(v)
        if len(cleaned) > 1 and abs(cleaned[0][0] - cleaned[-1][0]) < 1e-6 and abs(cleaned[0][1] - cleaned[-1][1]) < 1e-6:
            cleaned.pop()
        poly.vertices = cleaned
        self.is_finished = True
        return "Vértices duplicados removidos."


class ComprCommand(CadCommand):
    def start(self) -> str:
        return "COMPR: Polilinha:"

    def feed(self, user_input: str) -> str:
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        dist = 0.0
        n = len(poly.vertices)
        for i in range(n - 1):
            dist += calculate_horizontal_distance(poly.vertices[i][0], poly.vertices[i][1], poly.vertices[i + 1][0], poly.vertices[i + 1][1])
        if poly.is_closed and n > 1:
            dist += calculate_horizontal_distance(poly.vertices[-1][0], poly.vertices[-1][1], poly.vertices[0][0], poly.vertices[0][1])
        self.is_finished = True
        return f"Compr: {dist:.3f} m"


class DistCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pts: list[tuple[float, float, float]] = []

    def start(self) -> str:
        return "DIST: Primeiro ponto:"

    def feed(self, user_input: str) -> str:
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True
            return "Ponto invalido."
        self.pts.append(pt)
        if len(self.pts) == 2:
            dist = calculate_horizontal_distance(self.pts[0][0], self.pts[0][1], pt[0], pt[1])
            self.is_finished = True
            return f"Dist: {dist:.3f} m"
        return "Informe o segundo ponto:"


class CoordCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pt = None

    def start(self) -> str:
        return "COORD: Ponto:"

    def feed(self, user_input: str) -> str:
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True
            return "Ponto invalido."
        self.pt = pt
        self.is_finished = True
        return f"Coord: {pt[0]:.3f} , {pt[1]:.3f}"


class AngCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pts: list[tuple[float, float, float]] = []

    def start(self) -> str:
        return "ANG: Primeiro alinhamento:"

    def feed(self, user_input: str) -> str:
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True
            return "Ponto invalido."
        self.pts.append(pt)
        if len(self.pts) < 4:
            return "Informe o segundo alinhamento (4 pontos):"
        az1 = calculate_azimuth(self.pts[0][0], self.pts[0][1], self.pts[1][0], self.pts[1][1])
        az2 = calculate_azimuth(self.pts[2][0], self.pts[2][1], self.pts[3][0], self.pts[3][1])
        ang = abs((az1 - az2) % 180.0)
        self.is_finished = True
        return f"Ang: {ang:.3f} graus"


class CotarCommand(CadCommand):
    def start(self) -> str:
        return "COTAR: Indice do segmento:"

    def feed(self, user_input: str) -> str:
        try:
            idx = int(user_input.strip())
        except ValueError:
            self.is_finished = True
            return "Indice invalido."
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if idx < 0 or idx + 1 >= len(poly.vertices):
            self.is_finished = True
            return "Segmento inexistente."
        dist = calculate_horizontal_distance(poly.vertices[idx][0], poly.vertices[idx][1], poly.vertices[idx + 1][0], poly.vertices[idx + 1][1])
        self.is_finished = True
        return f"Cot: {dist:.3f} m"


class RoteiroCommand(CadCommand):
    def start(self) -> str:
        return "ROTEIRO: Polilinha:"

    def feed(self, user_input: str) -> str:
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if len(poly.vertices) < 3:
            self.is_finished = True
            return "Polilinha insuficiente para roteiro."
        dist = 0.0
        prev = poly.vertices[0]
        for v in poly.vertices[1:]:
            dist += calculate_horizontal_distance(prev[0], prev[1], v[0], v[1])
            prev = v
        if poly.is_closed and len(poly.vertices) > 1:
            dist += calculate_horizontal_distance(prev[0], prev[1], poly.vertices[0][0], poly.vertices[0][1])
        self.is_finished = True
        return f"Roteiro: {len(poly.vertices)} vertices | Perimetro: {dist:.3f} m"


class MemorialCommand(CadCommand):
    def start(self) -> str:
        return "MEMORIAL: Polilinha:"

    def feed(self, user_input: str) -> str:
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        if len(poly.vertices) < 3:
            self.is_finished = True
            return "Polilinha insuficiente para memorial."
        metadata = MemorialMetadata()
        vertices = [
            MemorialVertex(
                code=f"M-{i + 1:02d}",
                easting=v[0],
                northing=v[1],
                altitude=v[2],
            )
            for i, v in enumerate(poly.vertices)
        ]
        generator = MemorialGenerator(metadata, vertices)
        text = generator.generate_text(MemorialStandard.INCRA_SIGEF)
        self.is_finished = True
        return f"Memorial gerado: {len(text)} caracteres"


class SigefCreateCommand(CadCommand):
    def start(self) -> str:
        return "CRIARSIGEF: Arquivo (.ods):"

    def feed(self, user_input: str) -> str:
        filepath = (user_input or "").strip().strip('"').strip("'")
        if not filepath:
            self.is_finished = True
            return "Arquivo de saida nao informado."
        closed = [e for e in self.drawing.entities if isinstance(e, PolylineEntity) and e.is_closed]
        if not closed:
            self.is_finished = True
            return "Nenhuma polilinha fechada encontrada."
        poly = closed[-1]
        vertices: list[SigefVertex] = []
        for i, v in enumerate(poly.vertices):
            easting = float(v[0])
            northing = float(v[1])
            lon, lat = utm_to_geodetic(easting, northing, utm_zone=18)
            vertices.append(
                SigefVertex(
                    code=f"ABC-P-{i + 1:04d}",
                    longitude=float(lon[0]),
                    latitude=float(lat[0]),
                    altitude=float(v[2]),
                    sigma_x=0.0,
                    sigma_y=0.0,
                    sigma_z=0.0,
                    method="PV1",
                    boundary_type="LA1",
                )
            )
        prop = SigefProperty(
            nome_imovel="IMOVEL",
            codigo_sncr="0000000",
            municipio="MUNICIPIO",
            uf="UF",
            matricula="000",
        )
        write_sigef_ods(prop, vertices, filepath)
        self.is_finished = True
        return f"SIGEF: planilha ODS gerada com {len(vertices)} vertices -> {filepath}"


class SigefCsvCommand(CadCommand):
    def start(self) -> str:
        return "CSVSIGEF: Arquivo:"

    def feed(self, user_input: str) -> str:
        filepath = (user_input or "").strip().strip('"').strip("'")
        if not filepath:
            self.is_finished = True
            return "Arquivo de saida nao informado."
        closed = [e for e in self.drawing.entities if isinstance(e, PolylineEntity) and e.is_closed]
        if not closed:
            self.is_finished = True
            return "Nenhuma polilinha fechada encontrada."
        poly = closed[-1]
        lines = ["codigo,easting,northing,altitude_m"]
        for i, v in enumerate(poly.vertices):
            lines.append(f"ABC-P-{i + 1:04d},{float(v[0]):.3f},{float(v[1]):.3f},{float(v[2]):.3f}")
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        Path(filepath).write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.is_finished = True
        return f"CSVSIGEF: CSV gerado com {len(poly.vertices)} vertices -> {filepath}"


class SigmasCommand(CadCommand):
    def start(self) -> str:
        return "SIGMAS: RMS (metros):"

    def feed(self, user_input: str) -> str:
        try:
            sigma = float(str(user_input).strip().replace(",", "."))
        except ValueError:
            self.is_finished = True
            return "RMS invalido."
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        errors: list[str] = []
        for i, v in enumerate(poly.vertices):
            lon_arr, lat_arr = utm_to_geodetic(float(v[0]), float(v[1]), utm_zone=18)
            sv = SigefVertex(
                code=f"ABC-P-{i + 1:04d}",
                longitude=float(lon_arr[0]),
                latitude=float(lat_arr[0]),
                altitude=float(v[2]),
                sigma_x=sigma,
                sigma_y=sigma,
                sigma_z=sigma,
                method="PV1",
                boundary_type="LA1",
            )
            errors.extend(sv.validate())
        self.is_finished = True
        return f"SIGMAS: RMS {sigma:.3f} aplicado nos vertices. Validacoes: {len(errors)} erros."


class CompCoordCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pts: list[tuple[float, float, float]] = []

    def start(self) -> str:
        return "COMPCOORD: Versao A:"

    def feed(self, user_input: str) -> str:
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True
            return "Ponto invalido."
        self.pts.append(pt)
        self.engine.last_point = pt
        if len(self.pts) < 2:
            return "Versao B:"
        p1, p2 = self.pts[0], self.pts[1]
        delta_e = p2[0] - p1[0]
        delta_n = p2[1] - p1[1]
        self.is_finished = True
        return f"Comp: Delta Este {delta_e:.3f} m | Delta Norte {delta_n:.3f} m"


class AreasglCommand(CadCommand):
    def start(self) -> str:
        return "AREASGL: Polilinha:"

    def feed(self, user_input: str) -> str:
        closed = [e for e in self.drawing.entities if isinstance(e, PolylineEntity) and e.is_closed]
        if not closed:
            self.is_finished = True
            return "Nenhuma polilinha fechada encontrada."
        poly = closed[-1]
        area, perimeter = polygon_area_and_perimeter([(v[0], v[1]) for v in poly.vertices])
        self.is_finished = True
        return f"Areasgl: Area SGL {area:.3f} m2 | Perimetro {perimeter:.3f} m"


class DivisaoCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)

    def start(self) -> str:
        return "DIVISAO: <área | proporção | N partes>:"

    def feed(self, user_input: str) -> str:
        spec = (user_input or "").strip()
        tokens = spec.split()
        n_lots: int | None = None
        target_area: float | None = None
        proportion: float | None = None
        if len(tokens) >= 2 and tokens[0].upper() == "N":
            n_lots = int(tokens[1])
        elif tokens:
            key = tokens[0].upper()
            rest = "".join(tokens[1:]).replace(",", ".")
            if key.startswith("AREA") or key.startswith("ÁREA"):
                target_area = float(rest) if rest else None
            elif key.startswith("PRO") or key.startswith("PROP"):
                proportion = float(rest) if rest else None
            elif re.fullmatch(r"\d+(\.\d+)?", key):
                target_area = float(key)
            elif re.fullmatch(r"0(\.\d+)?|1(\.0+)?", key):
                proportion = float(key)
        closed = [e for e in self.drawing.entities if isinstance(e, PolylineEntity) and e.is_closed]
        if not closed:
            self.is_finished = True
            return "Nenhuma polilinha fechada encontrada."
        poly = closed[-1]
        coords = [(float(v[0]), float(v[1])) for v in poly.vertices]
        if n_lots is not None:
            results = subdivide_n_lots(coords, n_lots, reference_direction=0.0)
            lots_added = 0
            for res in results[:-1]:
                if res.lot.is_empty:
                    continue
                ring = [(float(c[0]), float(c[1])) for c in res.lot.exterior.coords]
                if ring[0] == ring[-1]:
                    ring.pop()
                self.drawing.add_entity(
                    PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=ring, is_closed=True)
                )
                lots_added += 1
            self.is_finished = True
            return f"Divisao: {lots_added} lotes criados."
        if target_area is not None and target_area > 0.0:
            res = subdivide_by_parallel_cut(coords, target_area, reference_direction=0.0, side="lower")
            self.is_finished = True
            return f"Divisao: lote de {target_area:.2f} m2 criado."
        if proportion is not None and 0.0 < proportion < 1.0:
            n = max(2, round(1.0 / proportion))
            results = subdivide_n_lots(coords, n, reference_direction=0.0)
            lots_added = 0
            for res in results[:-1]:
                if res.lot.is_empty:
                    continue
                ring = [(float(c[0]), float(c[1])) for c in res.lot.exterior.coords]
                if ring[0] == ring[-1]:
                    ring.pop()
                self.drawing.add_entity(
                    PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=ring, is_closed=True)
                )
                lots_added += 1
            self.is_finished = True
            return f"Divisao: {lots_added} lotes criados por proporcao."
        self.is_finished = True
        return "Divisao: criterio invalido."


class ConverterCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.utm_zone = 18

    def start(self) -> str:
        return "CONVERTER: Valor < De> <Para>:"

    def feed(self, user_input: str) -> str:
        tokens = (user_input or "").strip().split()
        if len(tokens) < 2:
            self.is_finished = True
            return "Informe: <valor> <sistema_origem> <sistema_destino>."
        value = tokens[0]
        source = tokens[1].upper().replace(" ", "")
        target = tokens[2].upper().replace(" ", "") if len(tokens) > 2 else source
        source = source.replace("SIRGAS2000", "SIRGAS").replace("SIRGAS_2000", "SIRGAS")
        target = target.replace("SIRGAS2000", "SIRGAS").replace("SIRGAS_2000", "SIRGAS")
        if source == target:
            self.is_finished = True
            return f"Converter: {value} ja esta em {source}."
        result = self._convert(value, source, target)
        self.is_finished = True
        return f"Converter: {source} -> {target} = {result}"

    _DATUM_EPSG = {"SIRGAS": 4674, "SAD69": 4267, "WGS84": 4326}

    def _shift_lon_lat(self, lon: float, lat: float, source: str, target: str) -> tuple[float, float]:
        if source == target or source not in self._DATUM_EPSG or target not in self._DATUM_EPSG:
            return lon, lat
        src_epsg = self._DATUM_EPSG[source]
        tgt_epsg = self._DATUM_EPSG[target]
        if src_epsg == tgt_epsg:
            return lon, lat
        try:
            from pyproj import Transformer

            tr = Transformer.from_crs(f"EPSG:{src_epsg}", f"EPSG:{tgt_epsg}", always_xy=True)
            x, y = tr.transform(lon, lat)
            return float(x), float(y)
        except Exception:
            return lon, lat

    def _convert(self, value: str, source: str, target: str) -> str:
        if source == "UTM" or target == "UTM":
            parts = str(value).replace(";", ",").split(",")
            easting = float(parts[0])
            northing = float(parts[1]) if len(parts) > 1 else 0.0
            k = 0.9996
            delta_lon_deg = math.degrees((easting - 200000.0) / (k * 6378137.0))
            zone = self.utm_zone
            zone_center = -180.0 + 6.0 * (zone - 1)
            lon = zone_center + delta_lon_deg
            lon = ((lon + 180.0) % 360.0) - 180.0
            utm_lon, utm_lat = utm_to_geodetic(easting, northing, utm_zone=zone)
            lon = float(utm_lon[0])
            lat = float(utm_lat[0])
            if source == "UTM" and target == "UTM":
                e3, n3 = geodetic_to_utm(lon, lat, utm_zone=zone)
                return f"{float(e3[0]):.3f}, {float(n3[0]):.3f}"
            if source == "UTM":
                lon2, lat2 = self._shift_lon_lat(lon, lat, "SIRGAS", target)
                return f"{lon2:.6f}, {lat2:.6f}"
            lon2, lat2 = self._shift_lon_lat(lon, lat, source, "SIRGAS")
            e4, n4 = geodetic_to_utm(float(lon2), float(lat2), utm_zone=zone)
            return f"{float(e4[0]):.3f}, {float(n4[0]):.3f}"
        return f"{value} m"


class LermemCommand(CadCommand):
    def start(self) -> str:
        return "LERMEMO: Memorial:"

    def feed(self, user_input: str) -> str:
        text = user_input or ""
        if not text.strip():
            self.is_finished = True
            return "Memorial vazio."
        codes = re.findall(r"no\s+[Vv]ertice\s+([A-Z0-9]+-[MPV]-\d+)", text, re.IGNORECASE)
        coords = re.findall(r"N ([\d.,]+)\s*m e E ([\d.,]+)\s*m", text, re.IGNORECASE)
        if not codes or not coords:
            self.is_finished = True
            return "Memorial: nao foi possivel extrair a poligonal."
        vertices: list[tuple[float, float, float]] = []
        n = len(codes)
        for i in range(n):
            northing = float(str(coords[i % len(coords)][0]).replace(".", "").replace(",", "."))
            easting = float(str(coords[i % len(coords)][1]).replace(".", "").replace(",", "."))
            vertices.append((easting, northing, 0.0))
        poly = PolylineEntity(self.drawing.generate_id("POLI"), self.drawing.active_layer, vertices=vertices, is_closed=len(vertices) > 2)
        self.drawing.add_entity(poly)
        self.is_finished = True
        return f"Memorial: poligonal restituida com {len(vertices)} vertices."
