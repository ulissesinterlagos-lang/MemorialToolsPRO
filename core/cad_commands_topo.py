"""Comandos topográficos integrados ao motor CAD."""

from core.cad_engine import CadCommand, CadEngine
from core.cad_model import PointEntity, TextEntity, PolylineEntity
from core.geodesy import calculate_azimuth, calculate_horizontal_distance, format_dms

class VerticesCommand(CadCommand):
    def start(self) -> str:
        return "VERTICES: Selecione polilinha, informe prefixo e número inicial (ex: M- 01):"
    
    def feed(self, user_input: str) -> str:
        # Ex: "M- 01"
        parts = user_input.split()
        if len(parts) < 2: return "Formato inválido. Use: PREFIXO NUMERO"
        prefix = parts[0]
        try:
            start_num = int(parts[1])
        except ValueError:
            return "Número inicial inválido."
        
        # Seleciona a última polilinha criada
        polys = [e for e in self.drawing.entities if e.geom_type == "POLYLINE"]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada."
        poly = polys[-1]
        
        for i, v in enumerate(poly.vertices):
            txt = TextEntity(
                entity_id=self.drawing.generate_id("TXT"),
                text=f"{prefix}{start_num + i:02d}",
                position=v
            )
            self.drawing.add_entity(txt)
        self.is_finished = True
        return "Vértices numerados."

class DistAzCommand(CadCommand):
    def start(self) -> str:
        self.pts = []
        return "DISTAZ: Clique no primeiro ponto:"
    
    def feed(self, user_input: str) -> str:
        from core.cad_engine import parse_coordinate_string
        pt = parse_coordinate_string(user_input)
        if not pt: return "Ponto inválido."
        self.pts.append(pt)
        if len(self.pts) == 2:
            az = calculate_azimuth(self.pts[0][0], self.pts[0][1], self.pts[1][0], self.pts[1][1])
            dist = calculate_horizontal_distance(self.pts[0][0], self.pts[0][1], self.pts[1][0], self.pts[1][1])
            self.is_finished = True
            return f"Az: {format_dms(az)}, Dist: {dist:.3f}m"
        return "Clique no segundo ponto:"
