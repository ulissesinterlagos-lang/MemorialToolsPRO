"""Comandos topográficos integrados ao motor CAD."""

from core.cad_engine import CadCommand
from core.cad_model import PointEntity, PolylineEntity, TextEntity
from core.geodesy import calculate_azimuth, calculate_horizontal_distance, format_bearing, format_dms, polygon_area_and_perimeter

class VerticesCommand(CadCommand):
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
            txt = TextEntity(self.drawing.generate_id("TXT"), "VERTICES", f"{prefix}{i+1:02d}", (v[0]+1, v[1]+1, v[2]), height=2.0)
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
