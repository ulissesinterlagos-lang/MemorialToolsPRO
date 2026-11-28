"""Modulo de leitura, geracao e validacao de planilhas ODS no padrao INCRA/SIGEF.

Atende a 3a Edicao da Norma Tecnica para Georreferenciamento de Imoveis Rurais (INCRA)
e especificacoes do Sistema de Gestao Fundiaria (SIGEF).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from odf.opendocument import OpenDocumentSpreadsheet, load
from odf.style import ParagraphProperties, Style, TableCellProperties, TextProperties
from odf.table import Table, TableCell, TableColumn, TableRow
from odf.text import P

from core.geodesy import decimal_to_dms, dms_to_decimal


# Metodos de posicionamento admitidos pela Norma Tecnica INCRA (3a Edicao)
VALID_POSITIONING_METHODS = {
    "PG1",  # Relativo estatico
    "PG2",  # Relativo estatico rapido
    "PG3",  # Relativo semi-cinematico (stop and go)
    "PG4",  # Relativo cinematico
    "PG5",  # RTK (Cinematico em Tempo Real)
    "PG6",  # DGPS (GPS Diferencial)
    "PG7",  # Posicionamento por Ponto Preciso (PPP)
    "PG8",  # Rede GNSS ativa
    "PG9",  # Outros metodos GNSS
    "PV1",  # Poligonal classica (Estacao Total)
    "PV2",  # Irradiacao classica
    "PV3",  # Triangulacao / Trilateracao
    "PV4",  # Intersecao linear / angular
    "PE1",  # Sensoriamento Remoto / Fotogrametria digital
    "PE2",  # Escaneamento laser / LiDAR
    "MC1",  # Vetorizacao de carta topografica
    "MC2",  # Transformacao de levantamento anterior aprovado
}

# Tipos de limites conforme Manual Tecnico de Limites e Confrontacoes do INCRA
VALID_BOUNDARY_TYPES = {
    # Artificiais
    "LA1",  # Cerca
    "LA2",  # Muro
    "LA3",  # Linha seca ideal nao materializada
    "LA4",  # Estrada / Ferrovia / Rodovia
    "LA5",  # Valo / Vala
    "LA6",  # Canal
    "LA7",  # Outro limite artificial
    # Naturais
    "LN1",  # Curso d'agua / Rio / Corrego
    "LN2",  # Crista de elevacao / Espigao
    "LN3",  # Linha de cumeada
    "LN4",  # Grota / Talvegue
    "LN5",  # Outro limite natural
}

# Tolerancias maximas de precisao posicional (Sigma horizontal em metros) segundo INCRA 3a Ed.
PRECISION_TOLERANCES = {
    "ARTIFICIAL": 0.50,  # Limites artificiais: 0.50 m
    "NATURAL": 3.00,     # Limites naturais: 3.00 m
    "INACESSIVEL": 7.50, # Pontos inacessiveis / vao de grotas: 7.50 m
}


@dataclass
class SigefVertex:
    """Representacao de um vertice da poligonal conforme o padrao SIGEF/INCRA."""

    code: str                  # Ex: "ABC-M-0001", "ABC-P-0002", "ABC-V-0003"
    longitude: float           # Longitude em graus decimais (SIRGAS 2000)
    latitude: float            # Latitude em graus decimais (SIRGAS 2000)
    altitude: float            # Altitude geometrica h em metros
    sigma_x: float             # Incerteza da Longitude/Este em metros
    sigma_y: float             # Incerteza da Latitude/Norte em metros
    sigma_z: float             # Incerteza da Altitude em metros
    method: str                # Metodo de posicionamento (ex: PG7, PG5, PV1)
    boundary_type: str         # Tipo de limite (ex: LA1, LA3, LN1)
    confrontant: str = ""      # Nome do confrontante ou denominacao
    cns: str = ""              # Codigo Nacional de Serventias (Cartorio de Registro de Imoveis)
    confrontant_mat: str = ""  # Matricula ou transcricao do confrontante

    @property
    def vertex_type(self) -> str:
        """Tipo de vertice: 'M' (Marco), 'P' (Ponto) ou 'V' (Virtual)."""
        parts = self.code.split("-")
        if len(parts) >= 2 and parts[1].upper() in ("M", "P", "V"):
            return parts[1].upper()
        # Fallback de verificacao de caractere
        upper_code = self.code.upper()
        if "-M-" in upper_code:
            return "M"
        if "-P-" in upper_code:
            return "P"
        if "-V-" in upper_code:
            return "V"
        return "UNKNOWN"

    @property
    def sigma_horizontal(self) -> float:
        """Calcula o sigma horizontal combinado (hypot(sigma_x, sigma_y))."""
        import math
        return math.hypot(self.sigma_x, self.sigma_y)

    def validate(self) -> list[str]:
        """Valida o vertice segundo as regras normativas do INCRA/SIGEF."""
        errors: list[str] = []

        # 1. Validacao de formato do codigo (Credenciado-Tipo-Numero)
        # Padrao INCRA: 3 a 4 letras do credenciado, tipo (M, P ou V) e 4 digitos
        if not re.match(r"^[A-Z0-9]{3,4}-(M|P|V)-\d{1,6}$", self.code.upper()):
            errors.append(
                f"Codigo de vertice '{self.code}' invalido. Formato esperado: 'XXX-T-0001' (T = M, P ou V)."
            )

        # 2. Metodo de posicionamento
        method_norm = self.method.strip().upper()
        if method_norm not in VALID_POSITIONING_METHODS:
            errors.append(
                f"Metodo de posicionamento '{self.method}' invalido no vertice '{self.code}'. "
                f"Permitidos: {', '.join(sorted(VALID_POSITIONING_METHODS))}."
            )

        # 3. Tipo de limite
        boundary_norm = self.boundary_type.strip().upper()
        if boundary_norm not in VALID_BOUNDARY_TYPES:
            errors.append(
                f"Tipo de limite '{self.boundary_type}' invalido no vertice '{self.code}'. "
                f"Permitidos: {', '.join(sorted(VALID_BOUNDARY_TYPES))}."
            )

        # 4. Tolerancia de precisao posicional
        sigma_h = self.sigma_horizontal
        if boundary_norm.startswith("LA"):
            tol = PRECISION_TOLERANCES["ARTIFICIAL"]
            if sigma_h > tol:
                errors.append(
                    f"Vertice '{self.code}': precisao horizontal ({sigma_h:.3f}m) excede a tolerancia "
                    f"para limite artificial ({tol:.2f}m)."
                )
        elif boundary_norm.startswith("LN"):
            tol = PRECISION_TOLERANCES["NATURAL"]
            if sigma_h > tol:
                errors.append(
                    f"Vertice '{self.code}': precisao horizontal ({sigma_h:.3f}m) excede a tolerancia "
                    f"para limite natural ({tol:.2f}m)."
                )

        # 5. Coordenadas geograficas no Brasil
        if not (-74.5 <= self.longitude <= -34.0):
            errors.append(f"Longitude {self.longitude} fora da extensao territorial brasileira.")
        if not (-34.0 <= self.latitude <= 5.5):
            errors.append(f"Latitude {self.latitude} fora da extensao territorial brasileira.")

        return errors


@dataclass
class SigefProperty:
    """Metadados do imovel e do responsavel tecnico para planilha SIGEF."""

    nome_imovel: str = ""
    codigo_sncr: str = ""          # Codigo SNCR / CCIR do INCRA
    municipio: str = ""
    uf: str = ""
    matricula: str = ""
    natureza: str = "Particular"   # Particular, Publico, etc.
    situacao: str = "Registrado"   # Registrado, Posse, Titulado, etc.
    cns_cartorio: str = ""         # CNS do Registro de Imoveis do Imovel
    responsavel_nome: str = ""
    responsavel_codigo: str = ""   # Codigo do credenciado no INCRA (ex: ABCD)
    art_trt: str = ""              # Numero da ART (CREA) ou TRT (CFT)
    datum: str = "SIRGAS 2000"


def format_sigef_coordinate(deg: float, is_latitude: bool) -> str:
    """Formata coordenadas no padrao SIGEF (ex: 23°33'01,872" S ou 46°38'00,000" W)."""
    d, m, s = decimal_to_dms(deg)
    d_abs = abs(d)

    if is_latitude:
        direction = "S" if deg < 0 else "N"
    else:
        direction = "W" if deg < 0 else "E"

    s_str = f"{s:06.3f}".replace(".", ",")
    return f"{d_abs:02d}°{m:02d}'{s_str}\" {direction}"


def parse_sigef_coordinate(val: Any) -> float:
    """Interpreta coordenadas SIGEF a partir de string formatada em DMS ou float decimal."""
    if isinstance(val, (int, float)):
        return float(val)

    text = str(val).strip()
    if not text:
        raise ValueError("Coordenada vazia.")

    # Tentativa 1: float simples
    try:
        return float(text.replace(",", "."))
    except ValueError:
        pass

    # Tentativa 2: DMS no padrao 12°34'56,789" S ou 12°34'56.789" W
    pattern = r"""(?P<deg>\d+)\s*°\s*(?P<min>\d+)\s*'\s*(?P<sec>\d+(?:[\.,]\d+)?)\s*"\s*(?P<dir>[NSEOW])?"""
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        raise ValueError(f"Nao foi possivel interpretar a coordenada: '{text}'")

    deg = int(match.group("deg"))
    minute = int(match.group("min"))
    sec = float(match.group("sec").replace(",", "."))
    dir_letter = (match.group("dir") or "").upper()

    dec = dms_to_decimal(deg, minute, sec)
    if dir_letter in ("S", "W", "O"):
        dec = -abs(dec)
    elif dir_letter in ("N", "E"):
        dec = abs(dec)

    return dec


def _get_cell_text(cell: TableCell) -> str:
    """Extrai o texto concatenado de dentro de uma celula ODF."""
    texts: list[str] = []
    for p in cell.getElementsByType(P):
        for node in p.childNodes:
            if hasattr(node, "data"):
                texts.append(str(node.data))
    return "".join(texts).strip()


def _add_text_cell(row: TableRow, text: str, bold: bool = False, custom_style: Style | None = None) -> TableCell:
    """Cria e insere uma celula de texto na linha."""
    cell = TableCell()
    if custom_style:
        cell.setAttribute("stylename", custom_style.getAttribute("name"))
    p = P(text=str(text))
    cell.addElement(p)
    row.addElement(cell)
    return cell


def write_sigef_ods(
    prop: SigefProperty,
    vertices: Sequence[SigefVertex],
    filepath: str | Path,
) -> None:
    """Gera um arquivo de planilha no padrao ODS compativel com INCRA/SIGEF."""
    filepath = Path(filepath)
    if not filepath.parent.exists():
        filepath.parent.mkdir(parents=True, exist_ok=True)

    doc = OpenDocumentSpreadsheet()

    # Estilos basicos
    header_style = Style(name="SigefHeader", family="table-cell")
    header_style.addElement(TableCellProperties(backgroundcolor="#e6ecf5"))
    header_style.addElement(TextProperties(fontweight="bold", color="#002060"))
    doc.styles.addElement(header_style)

    bold_style = Style(name="SigefBold", family="table-cell")
    bold_style.addElement(TextProperties(fontweight="bold"))
    doc.styles.addElement(bold_style)

    # 1. ABA IDENTIFICACAO
    t_id = Table(name="Identificação")
    doc.spreadsheet.addElement(t_id)

    id_data = [
        ("NOME DO IMÓVEL", prop.nome_imovel),
        ("CÓDIGO SNCR / CCIR", prop.codigo_sncr),
        ("MUNICÍPIO", prop.municipio),
        ("UF", prop.uf),
        ("MATRÍCULA", prop.matricula),
        ("CNS DO CARTÓRIO", prop.cns_cartorio),
        ("NATUREZA", prop.natureza),
        ("SITUAÇÃO", prop.situacao),
        ("RESPONSÁVEL TÉCNICO", prop.responsavel_nome),
        ("CÓDIGO CREDENCIADO", prop.responsavel_codigo),
        ("ART / TRT", prop.art_trt),
        ("SISTEMA GEODÉSICO", prop.datum),
    ]

    for label, val in id_data:
        r = TableRow()
        _add_text_cell(r, label, custom_style=bold_style)
        _add_text_cell(r, val)
        t_id.addElement(r)

    # 2. ABA PERIMETRO (VERTICES)
    t_vert = Table(name="Perímetro")
    doc.spreadsheet.addElement(t_vert)

    # Cabecalho da aba de vertices
    headers = [
        "Vértice",
        "Longitude",
        "Latitude",
        "Altitude (m)",
        "Sigma X (m)",
        "Sigma Y (m)",
        "Sigma Z (m)",
        "Método Posicionamento",
        "Tipo Limite",
        "Confrontante",
        "CNS Confrontante",
        "Matrícula Confrontante",
    ]

    r_hdr = TableRow()
    for h in headers:
        _add_text_cell(r_hdr, h, custom_style=header_style)
    t_vert.addElement(r_hdr)

    # Linhas de vertices
    for v in vertices:
        r = TableRow()
        _add_text_cell(r, v.code)
        _add_text_cell(r, format_sigef_coordinate(v.longitude, is_latitude=False))
        _add_text_cell(r, format_sigef_coordinate(v.latitude, is_latitude=True))
        _add_text_cell(r, f"{v.altitude:.2f}")
        _add_text_cell(r, f"{v.sigma_x:.3f}")
        _add_text_cell(r, f"{v.sigma_y:.3f}")
        _add_text_cell(r, f"{v.sigma_z:.3f}")
        _add_text_cell(r, v.method)
        _add_text_cell(r, v.boundary_type)
        _add_text_cell(r, v.confrontant)
        _add_text_cell(r, v.cns)
        _add_text_cell(r, v.confrontant_mat)
        t_vert.addElement(r)

    doc.save(str(filepath))


def read_sigef_ods(filepath: str | Path) -> tuple[SigefProperty, list[SigefVertex]]:
    """Le uma planilha SIGEF no formato ODS (.ods).

    Retorna uma tupla contendo (SigefProperty, lista de SigefVertex).
    """
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {filepath}")

    doc = load(str(filepath))
    tables = doc.spreadsheet.getElementsByType(Table)
    if not tables:
        raise ValueError("Planilha ODS nao contem abas (tabelas) validas.")

    prop = SigefProperty()
    vertices: list[SigefVertex] = []

    # Dicionario de abas por nome normalizado
    table_map: dict[str, Table] = {}
    for t in tables:
        name = t.getAttribute("name") or ""
        table_map[name.strip().lower()] = t

    # Leitura da aba de identificacao (se presente)
    id_table = None
    for key, t in table_map.items():
        if "identific" in key:
            id_table = t
            break

    if id_table:
        for row in id_table.getElementsByType(TableRow):
            cells = row.getElementsByType(TableCell)
            if len(cells) < 2:
                continue
            key = _get_cell_text(cells[0]).upper()
            val = _get_cell_text(cells[1])
            if not key:
                continue

            if "NOME" in key or "DENOMINA" in key:
                prop.nome_imovel = val
            elif "SNCR" in key or "CCIR" in key:
                prop.codigo_sncr = val
            elif "MUNIC" in key:
                prop.municipio = val
            elif "UF" in key:
                prop.uf = val
            elif "MATR" in key:
                prop.matricula = val
            elif "CNS" in key:
                prop.cns_cartorio = val
            elif "NATUREZA" in key:
                prop.natureza = val
            elif "SITUA" in key:
                prop.situacao = val
            elif "RESPONS" in key:
                prop.responsavel_nome = val
            elif "CREDENCIADO" in key:
                prop.responsavel_codigo = val
            elif "ART" in key or "TRT" in key:
                prop.art_trt = val
            elif "DATUM" in key or "GEOD" in key:
                prop.datum = val

    # Leitura da aba de vertices (Perimetro, Gleba ou primeira aba com tabela de coordenadas)
    vert_table = None
    for key, t in table_map.items():
        if any(w in key for w in ("perim", "gleba", "vertice", "poligonal")):
            vert_table = t
            break

    if vert_table is None:
        # Se nao encontrou pelo nome, usa a primeira tabela que nao seja a de identificacao
        for t in tables:
            if t != id_table:
                vert_table = t
                break

    if vert_table is None and tables:
        vert_table = tables[0]

    if vert_table is not None:
        rows = vert_table.getElementsByType(TableRow)
        if not rows:
            return prop, vertices

        # Detecta linha de cabecalho
        header_idx = -1
        col_map: dict[str, int] = {}
        for r_i, r in enumerate(rows):
            cell_texts = [_get_cell_text(c).upper() for c in r.getElementsByType(TableCell)]
            if any("VÉRTICE" in ct or "VERTICE" in ct or "PONTO" in ct for ct in cell_texts):
                header_idx = r_i
                for c_i, ct in enumerate(cell_texts):
                    if "VÉRTICE" in ct or "VERTICE" in ct or "PONTO" in ct:
                        col_map["vertice"] = c_i
                    elif "LONGITUDE" in ct or "LONG" in ct:
                        col_map["longitude"] = c_i
                    elif "LATITUDE" in ct or "LAT" in ct:
                        col_map["latitude"] = c_i
                    elif "ALTITUDE" in ct or "ALT" in ct:
                        col_map["altitude"] = c_i
                    elif "SIGMA X" in ct or "SX" in ct:
                        col_map["sigma_x"] = c_i
                    elif "SIGMA Y" in ct or "SY" in ct:
                        col_map["sigma_y"] = c_i
                    elif "SIGMA Z" in ct or "SZ" in ct:
                        col_map["sigma_z"] = c_i
                    elif "MÉTODO" in ct or "METODO" in ct:
                        col_map["method"] = c_i
                    elif "LIMITE" in ct or "TIPO" in ct:
                        col_map["boundary"] = c_i
                    elif "CONFRONTANTE" in ct:
                        if "CNS" not in ct and "MAT" not in ct:
                            col_map["confrontant"] = c_i
                    elif "CNS" in ct:
                        col_map["cns"] = c_i
                    elif "MATRÍCULA" in ct or "MATRICULA" in ct or "TRANS" in ct:
                        col_map["mat"] = c_i
                break

        start_row = header_idx + 1 if header_idx >= 0 else 0
        for r in rows[start_row:]:
            cells = r.getElementsByType(TableCell)
            if not cells:
                continue
            row_texts = [_get_cell_text(c) for c in cells]

            # Ignora linhas vazias
            if not any(row_texts):
                continue

            v_code = row_texts[col_map.get("vertice", 0)] if col_map.get("vertice", 0) < len(row_texts) else ""
            if not v_code:
                continue

            # Parsing seguro de campos
            try:
                lon_raw = row_texts[col_map.get("longitude", 1)]
                lat_raw = row_texts[col_map.get("latitude", 2)]
                alt_raw = row_texts[col_map.get("altitude", 3)]
                sx_raw = row_texts[col_map.get("sigma_x", 4)]
                sy_raw = row_texts[col_map.get("sigma_y", 5)]
                sz_raw = row_texts[col_map.get("sigma_z", 6)]

                lon = parse_sigef_coordinate(lon_raw)
                lat = parse_sigef_coordinate(lat_raw)
                alt = float(alt_raw.replace(",", "."))
                sx = float(sx_raw.replace(",", "."))
                sy = float(sy_raw.replace(",", "."))
                sz = float(sz_raw.replace(",", "."))
            except (ValueError, IndexError):
                # Linha de rodape ou cabecalho repetido
                continue

            method = row_texts[col_map.get("method", 7)] if col_map.get("method", 7) < len(row_texts) else "PG7"
            boundary = row_texts[col_map.get("boundary", 8)] if col_map.get("boundary", 8) < len(row_texts) else "LA1"
            confront = row_texts[col_map.get("confrontant", 9)] if col_map.get("confrontant", 9) < len(row_texts) else ""
            cns = row_texts[col_map.get("cns", 10)] if col_map.get("cns", 10) < len(row_texts) else ""
            mat = row_texts[col_map.get("mat", 11)] if col_map.get("mat", 11) < len(row_texts) else ""

            vertex = SigefVertex(
                code=v_code,
                longitude=lon,
                latitude=lat,
                altitude=alt,
                sigma_x=sx,
                sigma_y=sy,
                sigma_z=sz,
                method=method.upper(),
                boundary_type=boundary.upper(),
                confrontant=confront,
                cns=cns,
                confrontant_mat=mat,
            )
            vertices.append(vertex)

    return prop, vertices
