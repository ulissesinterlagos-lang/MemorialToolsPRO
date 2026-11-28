"""Gerador multi-padrao de memoriais descritivos topograficos.

Suporta exportacao em texto puro (.txt) e Word (.docx) nos seguintes padroes:
1. INCRA / SIGEF 3a Edicao (Georreferenciamento Rural).
2. Cartorio de Registro de Imoveis (Urbano e Rural, Lei 6.015/73).
3. Prefeitura e Parcelamento do Solo Urbano (Lei 6.766/79 - Frente, Fundos, Laterais).
4. Usucapiao (Constitucional, Extrajudicial - Provimento CNJ 65/2017 e Judicial).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Sequence

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from core.geodesy import (
    calculate_azimuth,
    calculate_bearing,
    calculate_horizontal_distance,
    decimal_to_dms,
    format_bearing,
    format_dms,
    polygon_area_and_perimeter,
    utm_to_geodetic,
)
from core.sigef_ods import format_sigef_coordinate


class MemorialStandard(str, Enum):
    """Padroes normativos brasileiros para Memorial Descritivo."""
    INCRA_SIGEF = "INCRA_SIGEF"
    CARTORIO_REGISTRO = "CARTORIO_REGISTRO"
    PREFEITURA_LOTEAMENTO = "PREFEITURA_LOTEAMENTO"
    USUCAPIAO = "USUCAPIAO"


@dataclass
class MemorialVertex:
    """Vertice para composicao de memorial descritivo."""
    code: str
    easting: float                # Coordenada Este / X (UTM ou Plano Local) em metros
    northing: float               # Coordenada Norte / Y (UTM ou Plano Local) em metros
    altitude: float = 0.0         # Cota / Altitude ortometrica ou geometrica (m)
    longitude: float | None = None  # Longitude decimal (se disponivel)
    latitude: float | None = None   # Latitude decimal (se disponivel)
    confrontant: str = ""         # Confrontante do segmento que parte deste vertice
    confrontant_mat: str = ""     # Matricula/transcricao do confrontante
    confrontant_cns: str = ""     # Codigo CNS do cartorio do confrontante
    boundary_type: str = "LA1"    # Codigo de limite INCRA (ex: LA1, LN1) ou descritivo
    boundary_desc: str = ""       # Descricao textual do limite (ex: "cerca de arame farpado")
    segment_role: str = ""        # Papel no loteamento: "frente", "lateral_direita", "lateral_esquerda", "fundos"


@dataclass
class MemorialMetadata:
    """Metadados cadastrais, juridicos e tecnicos do imovel."""
    imovel_nome: str = "Imóvel Sem Denominação"
    proprietario_ou_requerente: str = ""
    cpf_cnpj: str = ""
    estado_civil: str = ""
    nacionalidade: str = "brasileira"
    profissao: str = ""
    municipio: str = ""
    uf: str = ""
    comarca: str = ""
    circunscricao_cartorio: str = ""
    matricula_ou_transcricao: str = ""
    cns_cartorio: str = ""
    codigo_sncr: str = ""
    codigo_car: str = ""
    # Dados tecnicos
    responsavel_tecnico: str = ""
    qualificacao_tecnica: str = "Engenheiro Agrimensor"
    registro_profissional: str = ""
    art_trt: str = ""
    data_levantamento: str = ""
    datum: str = "SIRGAS 2000"
    zona_utm: int = 23
    meridiano_central: int = -45
    # Dados especificos de Loteamento / Prefeitura
    lote: str = ""
    quadra: str = ""
    loteamento: str = ""
    bairro: str = ""
    zoneamento_urbano: str = "Zona Urbana"
    # Dados especificos de Usucapiao
    tempo_posse: str = "mais de 15 (quinze) anos"
    tipo_posse: str = "mansa, pacífica, ininterrupta e sem qualquer oposição"
    origem_posse: str = "justo título e boa-fé"
    notificados: list[str] = field(default_factory=list)


def format_area_br(area_m2: float) -> str:
    """Formata area em m2 e hectares com extensao textual brasileira.

    Exemplo: "12.345,67 m² (1,2345 ha)"
    """
    ha = area_m2 / 10000.0
    area_fmt = f"{area_m2:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    ha_fmt = f"{ha:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{area_fmt} m² ({ha_fmt} ha)"


def format_linear_br(value: float, decimals: int = 2) -> str:
    """Formata medida linear em metros no padrao brasileiro (ex: '125,50 m')."""
    val_str = f"{value:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{val_str} m"


def format_coord_br(value: float, decimals: int = 2) -> str:
    """Formata coordenada linear em metros no padrao brasileiro (ex: '500.000,00 m')."""
    val_str = f"{value:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{val_str} m"


class MemorialGenerator:
    """Motor de geracao de Memoriais Descritivos multi-padrao."""

    def __init__(self, metadata: MemorialMetadata, vertices: Sequence[MemorialVertex]):
        if len(vertices) < 3:
            raise ValueError("O memorial descritivo requer no minimo 3 vertices perimetrais.")
        self.meta = metadata
        self.vertices = list(vertices)

        # Pre-calcula coordenadas geograficas se ausentes
        for v in self.vertices:
            if v.longitude is None or v.latitude is None:
                lon, lat = utm_to_geodetic(v.easting, v.northing, utm_zone=self.meta.zona_utm)
                v.longitude = float(lon[0])
                v.latitude = float(lat[0])

        # Calcula area e perimetro da poligonal
        coords_2d = [(v.easting, v.northing) for v in self.vertices]
        self.area_m2, self.perimeter_m = polygon_area_and_perimeter(coords_2d)

    # -------------------------------------------------------------------------
    # 1. PADRAO INCRA / SIGEF 3a EDICAO
    # -------------------------------------------------------------------------
    def _generate_incra_sigef_text(self) -> str:
        v0 = self.vertices[0]
        n_verts = len(self.vertices)

        lines: list[str] = []
        lines.append("MEMORIAL DESCRITIVO")
        lines.append("PADRÃO INCRA / SIGEF - 3ª EDIÇÃO DA NORMA TÉCNICA (LEI 10.267/01)")
        lines.append("=" * 78)
        lines.append(f"IMÓVEL: {self.meta.imovel_nome.upper()}")
        lines.append(f"MUNICÍPIO / UF: {self.meta.municipio.upper()} - {self.meta.uf.upper()}")
        lines.append(f"CÓDIGO SNCR / CCIR: {self.meta.codigo_sncr or 'Não informado'}")
        lines.append(f"MATRÍCULA / REGISTRO: {self.meta.matricula_ou_transcricao or 'Não informada'}")
        lines.append(f"ÁREA TOTAL: {format_area_br(self.area_m2)}")
        lines.append(f"PERÍMETRO: {format_linear_br(self.perimeter_m)}")
        lines.append(f"SISTEMA GEODÉSICO DE REFERÊNCIA: {self.meta.datum}")
        lines.append(f"PROJEÇÃO UTM - FUSO {self.meta.zona_utm}S (MC {self.meta.meridiano_central}° WGr)")
        lines.append("-" * 78)
        lines.append("")

        p_intro = (
            f"Inicia-se a descrição deste perímetro no vértice {v0.code}, "
            f"de coordenadas Geográficas Latitude {format_sigef_coordinate(v0.latitude, is_latitude=True)} "
            f"e Longitude {format_sigef_coordinate(v0.longitude, is_latitude=False)}, "
            f"e coordenadas Planas UTM N {format_coord_br(v0.northing)} e E {format_coord_br(v0.easting)}, "
            f"com altitude normal de {format_linear_br(v0.altitude)}."
        )
        lines.append(p_intro)

        for i in range(n_verts):
            v_curr = self.vertices[i]
            v_next = self.vertices[(i + 1) % n_verts]

            az = calculate_azimuth(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)
            dist = calculate_horizontal_distance(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)

            confront_str = v_curr.confrontant or "propriedade confrontante"
            if v_curr.confrontant_mat:
                confront_str += f" (Matrícula nº {v_curr.confrontant_mat})"

            boundary_text = v_curr.boundary_desc or f"limite por {v_curr.boundary_type}"

            if i < n_verts - 1:
                seg_text = (
                    f"Deste, segue confrontando com {confront_str}, através de {boundary_text}, "
                    f"com azimute de {format_dms(az, 2)} e distância de {format_linear_br(dist)}, "
                    f"até o vértice {v_next.code}, de coordenadas Geográficas "
                    f"Latitude {format_sigef_coordinate(v_next.latitude, is_latitude=True)} e "
                    f"Longitude {format_sigef_coordinate(v_next.longitude, is_latitude=False)}, "
                    f"e coordenadas UTM N {format_coord_br(v_next.northing)} e E {format_coord_br(v_next.easting)}, "
                    f"com altitude de {format_linear_br(v_next.altitude)};"
                )
            else:
                seg_text = (
                    f"Deste, segue confrontando com {confront_str}, através de {boundary_text}, "
                    f"com azimute de {format_dms(az, 2)} e distância de {format_linear_br(dist)}, "
                    f"até o vértice inicial {v0.code}, onde teve início esta descrição perimétrica, "
                    f"fechando a poligonal e encerrando a área de {format_area_br(self.area_m2)} "
                    f"e o perímetro de {format_linear_br(self.perimeter_m)}."
                )

            lines.append(seg_text)
            lines.append("")

        # Notas tecnicas e assinatura
        lines.append("-" * 78)
        lines.append("OBSERVAÇÕES TÉCNICAS:")
        lines.append("Todas as coordenadas aqui descritas estão georreferenciadas ao Sistema Geodésico Brasileiro,")
        lines.append(f"tendo como Datum o {self.meta.datum}, e encontram-se representadas no Sistema UTM,")
        lines.append(f"referenciadas ao Meridiano Central {self.meta.meridiano_central}° WGr (Fuso {self.meta.zona_utm} Sul).")
        lines.append("As coordenadas geográficas possuem precisões posicionais em conformidade com o Manual Técnico")
        lines.append("de Posicionamento e Limites do INCRA (3ª Edição).")
        lines.append("")
        lines.append(f"Local e Data: {self.meta.municipio} - {self.meta.uf}, {self.meta.data_levantamento or 'em vigência'}.")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"{self.meta.responsavel_tecnico}")
        lines.append(f"{self.meta.qualificacao_tecnica} - {self.meta.registro_profissional}")
        lines.append(f"ART / TRT: {self.meta.art_trt or 'Vigente'}")

        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # 2. PADRAO CARTORIO DE REGISTRO DE IMOVEIS (LEI 6.015/73)
    # -------------------------------------------------------------------------
    def _generate_cartorio_text(self) -> str:
        v0 = self.vertices[0]
        n_verts = len(self.vertices)

        lines: list[str] = []
        lines.append("MEMORIAL DESCRITIVO PARA FINS REGISTRAIS")
        lines.append("OFÍCIO DE REGISTRO DE IMÓVEIS (LEI FEDERAL Nº 6.015/1973)")
        lines.append("=" * 78)
        lines.append(f"IMÓVEL: {self.meta.imovel_nome.upper()}")
        lines.append(f"PROPRIETÁRIO: {self.meta.proprietario_ou_requerente.upper()}")
        if self.meta.cpf_cnpj:
            lines.append(f"CPF / CNPJ: {self.meta.cpf_cnpj}")
        lines.append(f"COMARCA: {self.meta.comarca or self.meta.municipio} - {self.meta.uf}")
        lines.append(f"CIRCUNSCRIÇÃO / SERVENTIA: {self.meta.circunscricao_cartorio or 'Registro de Imóveis Competente'}")
        if self.meta.matricula_ou_transcricao:
            lines.append(f"MATRÍCULA / TRANSCRIÇÃO DE ORIGEM: {self.meta.matricula_ou_transcricao}")
        lines.append(f"ÁREA APURADA: {format_area_br(self.area_m2)}")
        lines.append(f"PERÍMETRO TOTAL: {format_linear_br(self.perimeter_m)}")
        lines.append("-" * 78)
        lines.append("")

        p_body = (
            f"O presente memorial descritivo define a poligonal da gleba denominada "
            f"'{self.meta.imovel_nome}', situada no município de {self.meta.municipio} - {self.meta.uf}. "
            f"A descrição perimétrica tem início no vértice {v0.code}, com coordenadas planas UTM "
            f"N = {format_coord_br(v0.northing)} e E = {format_coord_br(v0.easting)}, referidas ao Datum {self.meta.datum}, "
            f"Fuso {self.meta.zona_utm} Sul, com Meridiano Central {self.meta.meridiano_central}° WGr."
        )
        lines.append(p_body)

        for i in range(n_verts):
            v_curr = self.vertices[i]
            v_next = self.vertices[(i + 1) % n_verts]

            az = calculate_azimuth(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)
            dist = calculate_horizontal_distance(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)
            rumo_str = format_bearing(az, 2)

            confront = v_curr.confrontant or "Proprietário confrontante"
            if v_curr.confrontant_mat:
                confront += f", Matrícula nº {v_curr.confrontant_mat}"
            if v_curr.confrontant_cns:
                confront += f" (CNS nº {v_curr.confrontant_cns})"

            b_desc = v_curr.boundary_desc or "linha demarcatória existente"

            if i < n_verts - 1:
                seg = (
                    f"Do vértice {v_curr.code}, segue confrontando com {confront}, através de {b_desc}, "
                    f"com o azimute de {format_dms(az, 2)} (rumo {rumo_str}) e a distância de {format_linear_br(dist)}, "
                    f"até alcançar o vértice {v_next.code} (N = {format_coord_br(v_next.northing)} e E = {format_coord_br(v_next.easting)});"
                )
            else:
                seg = (
                    f"Do vértice {v_curr.code}, segue confrontando com {confront}, através de {b_desc}, "
                    f"com o azimute de {format_dms(az, 2)} (rumo {rumo_str}) e a distância de {format_linear_br(dist)}, "
                    f"retornando ao vértice inicial {v0.code}, encerrando assim o presente perímetro, "
                    f"que perfaz uma área superficial de {format_area_br(self.area_m2)} e um perímetro de {format_linear_br(self.perimeter_m)}."
                )

            lines.append(seg)
            lines.append("")

        lines.append("-" * 78)
        lines.append(f"Município de {self.meta.municipio} - {self.meta.uf}, {self.meta.data_levantamento or 'em vigência'}.")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"{self.meta.responsavel_tecnico}")
        lines.append(f"{self.meta.qualificacao_tecnica} | Reg. Profissional: {self.meta.registro_profissional}")
        lines.append(f"ART/TRT nº: {self.meta.art_trt}")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"PROPRIETÁRIO / REQUERENTE: {self.meta.proprietario_ou_requerente}")

        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # 3. PADRAO PREFEITURA / LOTEAMENTO (LEI 6.766/79)
    # -------------------------------------------------------------------------
    def _generate_prefeitura_loteamento_text(self) -> str:
        lines: list[str] = []
        lines.append("MEMORIAL DESCRITIVO DE LOTE URBANO")
        lines.append("PARCELAMENTO DO SOLO URBANO (LEI FEDERAL Nº 6.766/1979)")
        lines.append("=" * 78)
        lines.append(f"LOTE: {self.meta.lote or '01'} | QUADRA: {self.meta.quadra or 'A'}")
        lines.append(f"LOTEAMENTO: {self.meta.loteamento or self.meta.imovel_nome}")
        lines.append(f"BAIRRO / DISTRITO: {self.meta.bairro or 'Centro'}")
        lines.append(f"MUNICÍPIO / UF: {self.meta.municipio} - {self.meta.uf}")
        lines.append(f"PROPRIETÁRIO / EMPREENDEDOR: {self.meta.proprietario_ou_requerente}")
        lines.append(f"ÁREA DO LOTE: {format_linear_br(self.area_m2).replace(' m', ' m²')}")
        lines.append(f"PERÍMETRO: {format_linear_br(self.perimeter_m)}")
        lines.append("-" * 78)
        lines.append("")

        intro = (
            f"O presente memorial descritivo tem por objeto definir as divisas e confrontações "
            f"do Lote nº {self.meta.lote or '01'}, integrante da Quadra {self.meta.quadra or 'A'} "
            f"do Loteamento denominado '{self.meta.loteamento or self.meta.imovel_nome}', "
            f"situado no Bairro {self.meta.bairro or 'Urbano'}, no Município de {self.meta.municipio} - {self.meta.uf}, "
            f"com área total de {format_linear_br(self.area_m2).replace(' m', ' m²')} e perímetro de {format_linear_br(self.perimeter_m)}, "
            f"possuindo as seguintes medidas perimétricas e confrontações:"
        )
        lines.append(intro)
        lines.append("")

        # Agrupamento por segmentos identificados (frente, fundo, laterais)
        frente_segs = []
        lat_dir_segs = []
        lat_esq_segs = []
        fundos_segs = []
        outros_segs = []

        n_verts = len(self.vertices)
        for i in range(n_verts):
            v_c = self.vertices[i]
            v_n = self.vertices[(i + 1) % n_verts]
            dist = calculate_horizontal_distance(v_c.easting, v_c.northing, v_n.easting, v_n.northing)
            az = calculate_azimuth(v_c.easting, v_c.northing, v_n.easting, v_n.northing)
            role = (v_c.segment_role or "").strip().lower()

            item = {
                "from": v_c.code,
                "to": v_n.code,
                "dist": dist,
                "az": az,
                "confront": v_c.confrontant or "Logradouro / Vizinho",
                "boundary": v_c.boundary_desc or "alinhamento predial",
            }

            if "frente" in role:
                frente_segs.append(item)
            elif "dir" in role:
                lat_dir_segs.append(item)
            elif "esq" in role:
                lat_esq_segs.append(item)
            elif "fund" in role:
                fundos_segs.append(item)
            else:
                outros_segs.append(item)

        # Se as tags de segmento nao foram especificadas, distribui proporcionalmente aos 4 lados
        if not (frente_segs or lat_dir_segs or lat_esq_segs or fundos_segs):
            for idx, item in enumerate(outros_segs):
                if idx == 0:
                    frente_segs.append(item)
                elif idx == 1:
                    lat_dir_segs.append(item)
                elif idx == 2:
                    fundos_segs.append(item)
                else:
                    lat_esq_segs.append(item)
            outros_segs.clear()

        def _print_segs(titulo: str, segs_list: list[dict]):
            if not segs_list:
                return
            tot_dist = sum(s["dist"] for s in segs_list)
            confronts = ", ".join(dict.fromkeys(s["confront"] for s in segs_list))
            lines.append(f"• {titulo.upper()}: Mede {format_linear_br(tot_dist)}, confrontando com {confronts}.")
            for s in segs_list:
                lines.append(
                    f"  Do vértice {s['from']} ao vértice {s['to']}, com azimute de {format_dms(s['az'], 2)} "
                    f"e extensão de {format_linear_br(s['dist'])};"
                )

        _print_segs("Frente", frente_segs)
        _print_segs("Lateral Direita (de quem da via olha para o lote)", lat_dir_segs)
        _print_segs("Lateral Esquerda", lat_esq_segs)
        _print_segs("Fundos", fundos_segs)
        if outros_segs:
            _print_segs("Demais Alinhamentos / Chanfros", outros_segs)

        lines.append("")
        lines.append("AMARRAÇÃO DAS COORDENADAS PLANAS (UTM - SIRGAS 2000):")
        for v in self.vertices:
            lines.append(f"- Vértice {v.code}: N = {format_coord_br(v.northing)}, E = {format_coord_br(v.easting)}")

        lines.append("")
        lines.append(f"Data: {self.meta.data_levantamento or 'em vigência'}.")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"{self.meta.responsavel_tecnico}")
        lines.append(f"{self.meta.qualificacao_tecnica} - CREA/CFT: {self.meta.registro_profissional}")
        lines.append(f"ART/TRT nº: {self.meta.art_trt}")

        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # 4. PADRAO USUCAPIAO (EXTRAJUDICIAL E JUDICIAL - PROV. CNJ 65/2017)
    # -------------------------------------------------------------------------
    def _generate_usucapiao_text(self) -> str:
        v0 = self.vertices[0]
        n_verts = len(self.vertices)

        lines: list[str] = []
        lines.append("MEMORIAL DESCRITIVO E PLANTA PARA FINS DE USUCAPIÃO")
        lines.append("(ART. 216-A DA LEI 6.015/73, PROVIMENTO CNJ Nº 65/2017 E CÓDIGO CIVIL)")
        lines.append("=" * 78)
        lines.append(f"REQUERENTE / POSSUIDOR(A): {self.meta.proprietario_ou_requerente.upper()}")
        if self.meta.cpf_cnpj:
            lines.append(f"CPF / CNPJ: {self.meta.cpf_cnpj}")
        lines.append(f"QUALIFICAÇÃO: {self.meta.nacionalidade}, {self.meta.estado_civil or 'estado civil não informado'}, {self.meta.profissao or 'profissão declarada'}")
        lines.append(f"IMÓVEL USUCAPIENDO: {self.meta.imovel_nome.upper()}")
        lines.append(f"COMARCA / COMARCA DE REGISTRO: {self.meta.comarca or self.meta.municipio} - {self.meta.uf}")
        lines.append(f"LOCALIZAÇÃO: {self.meta.bairro or 'Zona Rural/Urbana'}, {self.meta.municipio} - {self.meta.uf}")
        lines.append(f"TEMPO DE POSSE EXERCIDA: {self.meta.tempo_posse}")
        lines.append(f"CARACTERÍSTICAS DA POSSE: Posse própria, {self.meta.tipo_posse}, com {self.meta.origem_posse}.")
        lines.append(f"ÁREA USUCAPIENDA: {format_area_br(self.area_m2)}")
        lines.append(f"PERÍMETRO APURADO: {format_linear_br(self.perimeter_m)}")
        lines.append("-" * 78)
        lines.append("")

        p_declaracao = (
            f"O presente memorial descritivo instrui o pedido de Reconhecimento Extrajudicial / Judicial "
            f"de Usucapião, descrevendo de forma georreferenciada e unívoca o imóvel de posse exercida "
            f"por {self.meta.proprietario_ou_requerente}, exercida por {self.meta.tempo_posse}, de forma contínua, "
            f"sem contestação, perturbação ou oposição de quaisquer confinantes ou terceiros interessados."
        )
        lines.append(p_declaracao)
        lines.append("")

        p_inicio = (
            f"A descrição perimétrica do imóvel usucapiendo inicia-se no vértice {v0.code}, "
            f"de coordenadas UTM Este (X) = {format_coord_br(v0.easting, 3)} e Norte (Y) = {format_coord_br(v0.northing, 3)}, "
            f"com cota altimétrica de {format_linear_br(v0.altitude)}, referenciado ao Sistema Geodésico "
            f"{self.meta.datum}, Projeção UTM Fuso {self.meta.zona_utm} Sul, MC {self.meta.meridiano_central}° WGr."
        )
        lines.append(p_inicio)
        lines.append("")

        for i in range(n_verts):
            v_curr = self.vertices[i]
            v_next = self.vertices[(i + 1) % n_verts]

            az = calculate_azimuth(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)
            dist = calculate_horizontal_distance(v_curr.easting, v_curr.northing, v_next.easting, v_next.northing)
            rumo_str = format_bearing(az, 2)

            confront = v_curr.confrontant or "Confrontante tabular/possuidor confinante"
            if v_curr.confrontant_mat:
                confront += f", havido na Matrícula nº {v_curr.confrontant_mat}"

            limite_txt = v_curr.boundary_desc or "linha de divisa física consolidada há décadas (muro/cerca)"

            if i < n_verts - 1:
                seg_txt = (
                    f"Do vértice {v_curr.code}, segue confrontando com {confront}, "
                    f"ao longo de {limite_txt}, com o azimute de {format_dms(az, 2)} "
                    f"(rumo {rumo_str}) e distância linear de {format_linear_br(dist)}, "
                    f"atingindo o vértice {v_next.code} (E = {format_coord_br(v_next.easting, 3)}, N = {format_coord_br(v_next.northing, 3)});"
                )
            else:
                seg_txt = (
                    f"Do vértice {v_curr.code}, segue confrontando com {confront}, "
                    f"ao longo de {limite_txt}, com o azimute de {format_dms(az, 2)} "
                    f"(rumo {rumo_str}) e distância linear de {format_linear_br(dist)}, "
                    f"fechando o perímetro no vértice inicial {v0.code}, encerrando uma área superficial "
                    f"de posse consolidada de {format_area_br(self.area_m2)} e perímetro de {format_linear_br(self.perimeter_m)}."
                )

            lines.append(seg_txt)
            lines.append("")

        # Rol de confrontantes para notificacao (Provimento CNJ 65/2017)
        lines.append("-" * 78)
        lines.append("ROL DOS CONFRONTANTES PARA FINS DE NOTIFICAÇÃO (PROVIMENTO CNJ Nº 65/2017):")
        confrontantes_unicos = set()
        for v in self.vertices:
            if v.confrontant:
                mat_str = f" - Matrícula: {v.confrontant_mat}" if v.confrontant_mat else ""
                confrontantes_unicos.add(f"{v.confrontant}{mat_str}")

        if confrontantes_unicos:
            for idx, c in enumerate(sorted(confrontantes_unicos), start=1):
                lines.append(f"{idx}. {c}")
        else:
            lines.append("1. Confrontantes devidamente indicados em campo e na planta topográfica anexa.")

        lines.append("")
        lines.append("DECLARAÇÃO DO RESPONSÁVEL TÉCNICO:")
        lines.append("Declaro sob as penas da lei que o levantamento topográfico perimétrico foi executado")
        lines.append("in loco, com o respeito rigoroso às divisas físicas consolidadas, sem qualquer sobreposição a imóveis públicos ou terras da União, Estado ou Município.")
        lines.append("")
        lines.append(f"{self.meta.municipio} - {self.meta.uf}, {self.meta.data_levantamento or 'em vigência'}.")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"{self.meta.responsavel_tecnico}")
        lines.append(f"{self.meta.qualificacao_tecnica} - CREA/CFT: {self.meta.registro_profissional}")
        lines.append(f"ART/TRT nº: {self.meta.art_trt}")
        lines.append("")
        lines.append("____________________________________________________________")
        lines.append(f"REQUERENTE: {self.meta.proprietario_ou_requerente}")

        return "\n".join(lines)

    # -------------------------------------------------------------------------
    # API PUBLICA DE EXPORTACAO
    # -------------------------------------------------------------------------
    def generate_text(self, standard: MemorialStandard | str) -> str:
        """Gera o texto completo do Memorial Descritivo no padrao escolhido."""
        std = MemorialStandard(standard)
        if std == MemorialStandard.INCRA_SIGEF:
            return self._generate_incra_sigef_text()
        elif std == MemorialStandard.CARTORIO_REGISTRO:
            return self._generate_cartorio_text()
        elif std == MemorialStandard.PREFEITURA_LOTEAMENTO:
            return self._generate_prefeitura_loteamento_text()
        elif std == MemorialStandard.USUCAPIAO:
            return self._generate_usucapiao_text()
        raise ValueError(f"Padrao de memorial desconhecido: {standard}")

    def save_txt(self, standard: MemorialStandard | str, filepath: str | Path) -> None:
        """Salva o Memorial Descritivo em arquivo de texto plano (.txt)."""
        content = self.generate_text(standard)
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def save_docx(self, standard: MemorialStandard | str, filepath: str | Path) -> None:
        """Gera e salva o Memorial Descritivo em formato Microsoft Word (.docx)."""
        std = MemorialStandard(standard)
        text_content = self.generate_text(std)

        doc = docx.Document()

        # Margens conforme norma ABNT (Superior 3cm, Esquerda 3cm, Inferior 2cm, Direita 2cm)
        for section in doc.sections:
            section.top_margin = Inches(1.18)     # ~3.0 cm
            section.left_margin = Inches(1.18)    # ~3.0 cm
            section.bottom_margin = Inches(0.79)  # ~2.0 cm
            section.right_margin = Inches(0.79)   # ~2.0 cm

        # Estilo de titulo
        p_title = doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run_title = p_title.add_run("MEMORIAL DESCRITIVO")
        run_title.bold = True
        run_title.font.size = Pt(16)
        run_title.font.name = "Arial"
        run_title.font.color.rgb = RGBColor(0, 32, 96)

        # Subtitulo de acordo com o padrao
        subtitles = {
            MemorialStandard.INCRA_SIGEF: "GEORREFERENCIAMENTO DE IMÓVEL RURAL (PADRÃO INCRA / SIGEF - LEI 10.267/01)",
            MemorialStandard.CARTORIO_REGISTRO: "DESCRIÇÃO PERIMÉTRICA REGISTRAL (LEI FEDERAL Nº 6.015/1973)",
            MemorialStandard.PREFEITURA_LOTEAMENTO: "PARCELAMENTO DO SOLO URBANO (LEI FEDERAL Nº 6.766/1979)",
            MemorialStandard.USUCAPIAO: "PROCESSO DE USUCAPIÃO (EXTRAJUDICIAL / JUDICIAL - PROVIMENTO CNJ Nº 65/2017)",
        }

        p_sub = doc.add_paragraph()
        p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run_sub = p_sub.add_run(subtitles.get(std, ""))
        run_sub.bold = True
        run_sub.font.size = Pt(10)
        run_sub.font.name = "Arial"
        run_sub.font.color.rgb = RGBColor(100, 100, 100)

        # Divisor horizontal
        doc.add_paragraph("_________________________________________________________________________________").alignment = WD_ALIGN_PARAGRAPH.CENTER

        # Insercao dos paragrafos do memorial
        lines = text_content.splitlines()
        # Pula as linhas de cabecalho que ja foram inseridas no topo
        start_idx = 0
        for idx, line in enumerate(lines):
            if "IMÓVEL:" in line or "LOTE:" in line or "REQUERENTE" in line:
                start_idx = idx
                break

        for line in lines[start_idx:]:
            striped = line.strip()
            if not striped:
                continue

            if striped.startswith("---") or striped.startswith("==="):
                continue

            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = 1.15
            p.paragraph_format.space_after = Pt(4)

            # Destacar subtitulos ou rotulos
            if any(striped.startswith(tag) for tag in (
                "IMÓVEL:", "PROPRIETÁRIO", "REQUERENTE", "MUNICÍPIO", "COMARCA",
                "ÁREA", "PERÍMETRO", "LOTE:", "SISTEMA", "OBSERVAÇÕES", "ROL DOS CONFRONTANTES",
                "DECLARAÇÃO", "AMARRAÇÃO"
            )):
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(striped)
                run.bold = True
                run.font.name = "Arial"
                run.font.size = Pt(10)
                run.font.color.rgb = RGBColor(30, 30, 30)
            elif striped.startswith("•") or striped.startswith("-"):
                # Lista com marcadores
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(striped)
                run.font.name = "Arial"
                run.font.size = Pt(9.5)
            elif "_____" in striped:
                # Linha de assinatura
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run(striped)
                run.font.name = "Arial"
                run.font.size = Pt(10)
            else:
                # Texto perimetral justificado
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                run = p.add_run(striped)
                run.font.name = "Arial"
                run.font.size = Pt(10)

        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(path))
