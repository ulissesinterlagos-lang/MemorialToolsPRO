"""Modulo importador universal de coordenadas, levantamentos de estacao total e dados brutos GNSS.

Suporta:
1. Formatos ASCII customizaveis e predefinidos (PNEZD, PENZD, NEZ, ENZ, XYZ, CSV, TXT, delimitadores variados).
2. Cadernetas de Estacao Total:
   - Leica GSI (GSI-8 e GSI-16)
   - Topcon GTS-6 / GTS-7
   - Nikon RAW / DTM
   - Sokkia SDR33
   com reducao rigorosa de coordenadas (estacao, re, hi, hr, Hz, Vz, dist. inclinada).
3. Parser de cabecalhos e dados aproximados de arquivos RINEX (.obs, .rnx, .??o).
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import IO, Any, Callable, Iterable, Sequence

from core.geodesy import LocalTopographicPlane, calculate_azimuth


class AsciiFormat(str, Enum):
    """Formatos padronizados de colunas para arquivos ASCII."""
    PNEZD = "PNEZD"   # Ponto, Norte, Este, Cota, Descricao
    PENZD = "PENZD"   # Ponto, Este, Norte, Cota, Descricao
    PNEZ = "PNEZ"     # Ponto, Norte, Este, Cota
    PENZ = "PENZ"     # Ponto, Este, Norte, Cota
    NEZ = "NEZ"       # Norte, Este, Cota
    ENZ = "ENZ"       # Este, Norte, Cota
    XYZ = "XYZ"       # X(Este), Y(Norte), Z(Cota)
    CUSTOM = "CUSTOM" # Ordem de colunas customizada


@dataclass
class TopoPoint:
    """Registro de ponto topografico tridimensional."""
    name: str
    easting: float
    northing: float
    elevation: float = 0.0
    description: str = ""
    code_type: str = ""        # Ex: "M", "P", "V", "IRR", "EST"
    source: str = "ASCII"      # Origem do dado (ASCII, LEICA_GSI, TOPCON, NIKON, SDR, RINEX)
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def x(self) -> float:
        return self.easting

    @property
    def y(self) -> float:
        return self.northing

    @property
    def z(self) -> float:
        return self.elevation


@dataclass
class StationOccupation:
    """Dados de ocupacao de estacao topografica."""
    station_name: str
    easting: float = 0.0
    northing: float = 0.0
    elevation: float = 0.0
    hi: float = 0.0            # Altura do instrumento (m)
    backsight_name: str = ""   # Nome do ponto de re
    backsight_azimuth: float = 0.0  # Azimute da re em graus [0, 360)
    backsight_circle: float = 0.0   # Leitura do limbo horizontal na re (graus)


@dataclass
class RawObservation:
    """Leitura bruta de estacao total para irradiacao/vante."""
    target_name: str
    hz_deg: float              # Angulo horizontal lido (graus decimais)
    vz_deg: float              # Angulo vertical / zenital (graus decimais)
    slope_dist: float          # Distancia inclinada (m)
    hr: float = 0.0            # Altura do prisma/alvo (m)
    description: str = ""


# =============================================================================
# 1. IMPORTADOR ASCII CONFIGURAVEL (TXT, CSV, XYZ, PNEZD, PENZD)
# =============================================================================

def _parse_float(val: Any) -> float:
    """Converte valor para float tratando virgula como separador decimal."""
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".")
    return float(s)


def detect_delimiter(sample_lines: Sequence[str]) -> str:
    """Detecta automaticamente o delimitador a partir das primeiras linhas do arquivo."""
    candidates = [",", ";", "\t", " "]
    counts = {c: 0 for c in candidates}

    non_empty = [l.strip() for l in sample_lines if l.strip() and not l.strip().startswith(("#", "//"))]
    if not non_empty:
        return ","

    for line in non_empty[:15]:
        for c in [",", ";", "\t"]:
            counts[c] += line.count(c)
        # Para espacos literais apenas (evita contar tabs como espacos)
        space_splits = len(re.split(r" +", line))
        if space_splits > 2:
            counts[" "] += (space_splits - 1)

    # Se delimitadores estruturados (, ; \t) estiverem presentes, prioriza sobre espaco
    structured_delims = [",", ";", "\t"]
    best_structured = max(structured_delims, key=lambda c: counts[c])
    if counts[best_structured] > 0 and counts[best_structured] >= len(non_empty[:15]):
        return best_structured

    best_delim = max(counts, key=counts.get)
    if counts[best_delim] == 0:
        return ","
    return best_delim


def parse_ascii_points(
    content: str | Sequence[str],
    fmt: AsciiFormat | str = AsciiFormat.PNEZD,
    delimiter: str | None = None,
    has_header: bool | None = None,
    column_mapping: dict[str, int] | None = None,
    default_elevation: float = 0.0,
) -> list[TopoPoint]:
    """Interpreta pontos a partir de texto ASCII, CSV ou sequencia de linhas."""
    if isinstance(content, str):
        lines = content.splitlines()
    else:
        lines = list(content)

    clean_lines = [l.strip() for l in lines if l.strip() and not l.strip().startswith(("#", "//"))]
    if not clean_lines:
        return []

    # Detecta delimitador se nao fornecido
    delim = delimiter or detect_delimiter(clean_lines)

    # Detecta cabecalho se nao fornecido
    first_row_cells = [c.strip() for c in (clean_lines[0].split(delim) if delim != " " else re.split(r"\s+", clean_lines[0]))]
    is_header = False
    if has_header is None:
        lower_cells = [c.lower() for c in first_row_cells]
        keywords = ("ponto", "point", "norte", "north", "este", "leste", "east", "cota", "z", "desc", "x", "y")
        if any(any(kw in c for kw in keywords) for c in lower_cells):
            is_header = True
        else:
            try:
                _parse_float(first_row_cells[0])
                _parse_float(first_row_cells[1])
                is_header = False
            except (ValueError, IndexError):
                is_header = True
    else:
        is_header = has_header

    start_idx = 1 if is_header else 0

    fmt_enum = AsciiFormat(fmt) if isinstance(fmt, str) else fmt
    mapping: dict[str, int] = {}

    if fmt_enum == AsciiFormat.PNEZD:
        mapping = {"name": 0, "north": 1, "east": 2, "elevation": 3, "desc": 4}
    elif fmt_enum == AsciiFormat.PENZD:
        mapping = {"name": 0, "east": 1, "north": 2, "elevation": 3, "desc": 4}
    elif fmt_enum == AsciiFormat.PNEZ:
        mapping = {"name": 0, "north": 1, "east": 2, "elevation": 3}
    elif fmt_enum == AsciiFormat.PENZ:
        mapping = {"name": 0, "east": 1, "north": 2, "elevation": 3}
    elif fmt_enum == AsciiFormat.NEZ:
        mapping = {"name": -1, "north": 0, "east": 1, "elevation": 2}
    elif fmt_enum == AsciiFormat.ENZ:
        mapping = {"name": -1, "east": 0, "north": 1, "elevation": 2}
    elif fmt_enum == AsciiFormat.XYZ:
        mapping = {"name": -1, "east": 0, "north": 1, "elevation": 2}
    elif fmt_enum == AsciiFormat.CUSTOM:
        if not column_mapping:
            raise ValueError("column_mapping e obrigatorio para formato CUSTOM.")
        mapping = column_mapping

    points: list[TopoPoint] = []
    generated_idx = 1

    for line in clean_lines[start_idx:]:
        if delim == " ":
            parts = [c.strip() for c in re.split(r"\s+", line) if c.strip()]
        else:
            parts = [c.strip() for c in line.split(delim)]

        if len(parts) < 2:
            continue

        try:
            name_idx = mapping.get("name", -1)
            if name_idx >= 0 and name_idx < len(parts):
                p_name = parts[name_idx]
            else:
                p_name = f"P_{generated_idx}"
                generated_idx += 1

            e_idx = mapping["east"]
            easting = _parse_float(parts[e_idx])

            n_idx = mapping["north"]
            northing = _parse_float(parts[n_idx])

            z_idx = mapping.get("elevation", -1)
            if z_idx >= 0 and z_idx < len(parts):
                elevation = _parse_float(parts[z_idx])
            else:
                elevation = default_elevation

            d_idx = mapping.get("desc", -1)
            desc = parts[d_idx] if (d_idx >= 0 and d_idx < len(parts)) else ""

            pt = TopoPoint(
                name=p_name,
                easting=easting,
                northing=northing,
                elevation=elevation,
                description=desc,
                source="ASCII",
            )
            points.append(pt)
        except (ValueError, KeyError, IndexError):
            continue

    return points


def load_ascii_file(
    filepath: str | Path,
    fmt: AsciiFormat | str = AsciiFormat.PNEZD,
    delimiter: str | None = None,
    has_header: bool | None = None,
    column_mapping: dict[str, int] | None = None,
    encoding: str = "utf-8",
) -> list[TopoPoint]:
    """Le arquivo ASCII/CSV de pontos a partir do sistema de arquivos."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {path}")

    try:
        content = path.read_text(encoding=encoding)
    except UnicodeDecodeError:
        content = path.read_text(encoding="latin-1")

    return parse_ascii_points(
        content=content,
        fmt=fmt,
        delimiter=delimiter,
        has_header=has_header,
        column_mapping=column_mapping,
    )


# =============================================================================
# 2. MOTOR DE REDUCAO DE CADERNETAS DE ESTACAO TOTAL
# =============================================================================

def reduce_tacheometry(
    station: StationOccupation,
    obs: RawObservation,
) -> TopoPoint:
    """Calcula coordenadas topograficas a partir da visada taqueometrica.

    Conforme ABNT NBR 13133:
      Azimute = (Az_re + (Hz_visada - Hz_re)) mod 360
      Distancia Horizontal = SD * sin(Vz)
      Diferenca de nivel = SD * cos(Vz)
      E = E_est + DH * sin(Az)
      N = N_est + DH * cos(Az)
      Z = Z_est + hi + dH - hr
    """
    hz_rad = math.radians(obs.hz_deg)
    vz_rad = math.radians(obs.vz_deg)

    dh = obs.slope_dist * math.sin(vz_rad)
    dn = obs.slope_dist * math.cos(vz_rad)

    delta_hz = (obs.hz_deg - station.backsight_circle) % 360.0
    azimuth = (station.backsight_azimuth + delta_hz) % 360.0
    az_rad = math.radians(azimuth)

    calc_e = station.easting + dh * math.sin(az_rad)
    calc_n = station.northing + dh * math.cos(az_rad)
    calc_z = station.elevation + station.hi + dn - obs.hr

    return TopoPoint(
        name=obs.target_name,
        easting=calc_e,
        northing=calc_n,
        elevation=calc_z,
        description=obs.description,
        source="TOTAL_STATION",
        attributes={
            "station": station.station_name,
            "hi": station.hi,
            "hr": obs.hr,
            "hz_deg": obs.hz_deg,
            "vz_deg": obs.vz_deg,
            "slope_dist": obs.slope_dist,
            "horizontal_dist": dh,
            "delta_z": dn,
            "azimuth": azimuth,
        },
    )


# -----------------------------------------------------------------------------
# 2.1 PARSER NIKON RAW / DTM-300 / NPL
# -----------------------------------------------------------------------------

def parse_nikon_raw(content: str | Sequence[str]) -> tuple[list[StationOccupation], list[TopoPoint]]:
    """Le arquivo de caderneta de campo no padrao Nikon RAW / DTM."""
    lines = content.splitlines() if isinstance(content, str) else list(content)

    stations: list[StationOccupation] = []
    points: list[TopoPoint] = []
    current_station = StationOccupation(station_name="E0")

    for line in lines:
        l = line.strip()
        if not l:
            continue

        if l.startswith("MP,") or l.startswith("UP,"):
            parts = l.split(",")
            if len(parts) >= 6:
                try:
                    p_name = parts[1].strip()
                    n = _parse_float(parts[3])
                    e = _parse_float(parts[4])
                    z = _parse_float(parts[5])
                    desc = parts[6].strip() if len(parts) > 6 else ""
                    points.append(TopoPoint(name=p_name, easting=e, northing=n, elevation=z, description=desc, source="NIKON_RAW"))
                except ValueError:
                    pass

        elif l.startswith("STN,"):
            parts = l.split(",")
            st_name = parts[1].strip() if len(parts) > 1 else "EST"
            hi = _parse_float(parts[3]) if (len(parts) > 3 and parts[3]) else 0.0
            bs_name = parts[4].strip() if len(parts) > 4 else ""

            bs_az = 0.0
            bs_circ = 0.0
            for p in parts:
                p_up = p.upper()
                if p_up.startswith("AZ"):
                    bs_az = _parse_float(p[2:])
                elif p_up.startswith("BS") and not bs_name:
                    bs_name = p[2:]

            st_e, st_n, st_z = 0.0, 0.0, 0.0
            for pt in points:
                if pt.name == st_name:
                    st_e, st_n, st_z = pt.easting, pt.northing, pt.elevation
                    break

            current_station = StationOccupation(
                station_name=st_name,
                easting=st_e,
                northing=st_n,
                elevation=st_z,
                hi=hi,
                backsight_name=bs_name,
                backsight_azimuth=bs_az,
                backsight_circle=bs_circ,
            )
            stations.append(current_station)

        elif l.startswith("SS,") or l.startswith("F1,"):
            parts = l.split(",")
            if len(parts) >= 6:
                try:
                    pt_name = parts[1].strip()
                    hr = _parse_float(parts[2]) if parts[2] else 0.0
                    sd = _parse_float(parts[3])
                    ha = _parse_float(parts[4])
                    va = _parse_float(parts[5])
                    desc = parts[7].strip() if len(parts) > 7 else (parts[6].strip() if len(parts) > 6 else "")

                    obs = RawObservation(
                        target_name=pt_name,
                        hz_deg=ha,
                        vz_deg=va,
                        slope_dist=sd,
                        hr=hr,
                        description=desc,
                    )
                    reduced_pt = reduce_tacheometry(current_station, obs)
                    reduced_pt.source = "NIKON_RAW"
                    points.append(reduced_pt)
                except (ValueError, IndexError):
                    continue

    return stations, points


# -----------------------------------------------------------------------------
# 2.2 PARSER TOPCON GTS (GTS-6 / GTS-7)
# -----------------------------------------------------------------------------

def parse_topcon_gts(content: str | Sequence[str]) -> tuple[list[StationOccupation], list[TopoPoint]]:
    """Le arquivo de caderneta Topcon GTS-6 / GTS-7."""
    lines = content.splitlines() if isinstance(content, str) else list(content)

    stations: list[StationOccupation] = []
    points: list[TopoPoint] = []
    current_station = StationOccupation(station_name="E0")

    for line in lines:
        l = line.strip()
        if not l:
            continue

        if l.startswith("STN,") or l.startswith("OCC,"):
            parts = l.split(",")
            st_name = parts[1].strip() if len(parts) > 1 else "EST"
            hi = _parse_float(parts[2]) if len(parts) > 2 and parts[2] else 0.0
            current_station = StationOccupation(station_name=st_name, hi=hi)
            stations.append(current_station)

        elif l.startswith("POS,") or l.startswith("XYZ,"):
            parts = l.split(",")
            if len(parts) >= 4:
                try:
                    e = _parse_float(parts[1])
                    n = _parse_float(parts[2])
                    z = _parse_float(parts[3])
                    current_station.easting = e
                    current_station.northing = n
                    current_station.elevation = z
                except ValueError:
                    pass

        elif l.startswith("BS,") or l.startswith("BACKSIGHT,"):
            parts = l.split(",")
            if len(parts) >= 3:
                current_station.backsight_name = parts[1].strip()
                try:
                    current_station.backsight_azimuth = _parse_float(parts[2])
                    if len(parts) >= 4:
                        current_station.backsight_circle = _parse_float(parts[3])
                except ValueError:
                    pass

        elif l.startswith("SS,") or l.startswith("FS,") or l.startswith("SD,"):
            parts = l.split(",")
            if len(parts) >= 6:
                try:
                    pt_name = parts[1].strip()
                    hr = _parse_float(parts[2]) if parts[2] else 0.0
                    ha = _parse_float(parts[3])
                    va = _parse_float(parts[4])
                    sd = _parse_float(parts[5])
                    desc = parts[6].strip() if len(parts) > 6 else ""

                    obs = RawObservation(
                        target_name=pt_name,
                        hz_deg=ha,
                        vz_deg=va,
                        slope_dist=sd,
                        hr=hr,
                        description=desc,
                    )
                    reduced_pt = reduce_tacheometry(current_station, obs)
                    reduced_pt.source = "TOPCON_GTS"
                    points.append(reduced_pt)
                except (ValueError, IndexError):
                    continue

    return stations, points


# -----------------------------------------------------------------------------
# 2.3 PARSER SOKKIA SDR (SDR33 / SDR2x)
# -----------------------------------------------------------------------------

def parse_sokkia_sdr(content: str | Sequence[str]) -> tuple[list[StationOccupation], list[TopoPoint]]:
    """Le arquivo de caderneta Sokkia SDR33."""
    lines = content.splitlines() if isinstance(content, str) else list(content)

    stations: list[StationOccupation] = []
    points: list[TopoPoint] = []
    current_station = StationOccupation(station_name="E0")

    for line in lines:
        l = line.strip()
        if not l or len(l) < 4:
            continue

        rec_type = l[:4]
        body = l[4:]
        # Descola numeros que possam estar colados diretamente com descricoes alfabeticas
        body_normalized = re.sub(r"([0-9]+\.?[0-9]*)([A-Za-z_])", r"\1 \2", body)

        # 08KI / 08POS / 08TP: Coordenadas conhecidas
        if rec_type in ("08KI", "08PO", "08TP"):
            parsed_ok = False
            if len(body) >= 64:
                try:
                    p_name = body[0:16].strip()
                    n = _parse_float(body[16:32])
                    e = _parse_float(body[32:48])
                    z = _parse_float(body[48:64])
                    desc = body[64:80].strip() if len(body) >= 80 else body[64:].strip()
                    if p_name:
                        points.append(TopoPoint(name=p_name, easting=e, northing=n, elevation=z, description=desc, source="SOKKIA_SDR"))
                        parsed_ok = True
                except (ValueError, IndexError):
                    pass

            if not parsed_ok:
                parts = body_normalized.split()
                if len(parts) >= 4:
                    try:
                        p_name = parts[0]
                        n = _parse_float(parts[1])
                        e = _parse_float(parts[2])
                        z = _parse_float(parts[3])
                        desc = " ".join(parts[4:]) if len(parts) > 4 else ""
                        points.append(TopoPoint(name=p_name, easting=e, northing=n, elevation=z, description=desc, source="SOKKIA_SDR"))
                    except (ValueError, IndexError):
                        pass

        # 02SC / 02KI: Estacao Ocupada (Station Setup)
        elif rec_type in ("02SC", "02KI"):
            try:
                parts = body_normalized.split()
                st_name = parts[0] if parts else body[0:16].strip()
                hi = _parse_float(parts[1]) if len(parts) > 1 else (_parse_float(body[16:32]) if len(body) >= 32 else 0.0)

                st_e, st_n, st_z = 0.0, 0.0, 0.0
                for pt in points:
                    if pt.name == st_name:
                        st_e, st_n, st_z = pt.easting, pt.northing, pt.elevation
                        break

                current_station = StationOccupation(
                    station_name=st_name,
                    easting=st_e,
                    northing=st_n,
                    elevation=st_z,
                    hi=hi,
                )
                stations.append(current_station)
            except (ValueError, IndexError):
                pass

        # 03NM / 03BK: Orientacao da Re (Backsight)
        elif rec_type in ("03NM", "03BK"):
            try:
                parts = body_normalized.split()
                bs_name = parts[0] if parts else body[0:16].strip()
                bs_az = _parse_float(parts[1]) if len(parts) > 1 else (_parse_float(body[16:32]) if len(body) >= 32 else 0.0)
                current_station.backsight_name = bs_name
                current_station.backsight_azimuth = bs_az
            except (ValueError, IndexError):
                pass

        # 09MC / 09F1: Leitura de visada (Observation)
        elif rec_type in ("09MC", "09F1", "09KI"):
            parsed_obs = False

            # Tentativa 1: largura fixa SDR33 (16 caracteres cada)
            if len(body) >= 80:
                try:
                    tgt_name = body[16:32].strip()
                    sd = _parse_float(body[32:48])
                    vz = _parse_float(body[48:64])
                    hz = _parse_float(body[64:80])
                    desc = body[80:96].strip() if len(body) >= 96 else body[80:].strip()
                    if tgt_name:
                        obs = RawObservation(
                            target_name=tgt_name,
                            hz_deg=hz,
                            vz_deg=vz,
                            slope_dist=sd,
                            hr=0.0,
                            description=desc,
                        )
                        reduced_pt = reduce_tacheometry(current_station, obs)
                        reduced_pt.source = "SOKKIA_SDR"
                        points.append(reduced_pt)
                        parsed_obs = True
                except (ValueError, IndexError):
                    pass

            # Tentativa 2: leitura flexivel por tokens delimitados
            if not parsed_obs:
                try:
                    parts = body_normalized.split()
                    if len(parts) >= 5:
                        tgt_name = parts[1]
                        sd = _parse_float(parts[2])
                        vz = _parse_float(parts[3])
                        hz = _parse_float(parts[4])
                        desc = " ".join(parts[5:]) if len(parts) > 5 else ""
                        obs = RawObservation(
                            target_name=tgt_name,
                            hz_deg=hz,
                            vz_deg=vz,
                            slope_dist=sd,
                            hr=0.0,
                            description=desc,
                        )
                        reduced_pt = reduce_tacheometry(current_station, obs)
                        reduced_pt.source = "SOKKIA_SDR"
                        points.append(reduced_pt)
                except (ValueError, IndexError):
                    continue

    return stations, points


# -----------------------------------------------------------------------------
# 2.4 PARSER LEICA GSI (GSI-8 e GSI-16)
# -----------------------------------------------------------------------------

def _parse_gsi_word(word: str) -> tuple[str, float | str]:
    """Interpreta palavra individual GSI (ex: 110001+00000001 ou 21.304+12530150)."""
    word = word.strip()
    if not word or len(word) < 7:
        return "", ""

    code = word[:2]
    sign_pos = -1
    for idx, char in enumerate(word[2:], start=2):
        if char in ("+", "-"):
            sign_pos = idx
            break

    if sign_pos == -1:
        return code, word[2:].strip()

    val_str = word[sign_pos:]
    if code == "11":
        return code, val_str.lstrip("+").lstrip("0") or "0"

    try:
        raw_num = float(val_str)
        if code in ("21", "22"):
            abs_num = abs(raw_num)
            deg = math.floor(abs_num / 100000.0)
            rem = abs_num - deg * 100000.0
            minute = math.floor(rem / 1000.0)
            sec = (rem - minute * 1000.0) / 10.0
            decimal_deg = deg + (minute / 60.0) + (sec / 3600.0)
            if raw_num < 0:
                decimal_deg = -decimal_deg
            return code, decimal_deg
        elif code in ("31", "32", "33", "81", "82", "83", "87", "88"):
            # Em GSI-8/16 padrao mm -> divide por 1000
            return code, raw_num / 1000.0
        else:
            return code, raw_num
    except ValueError:
        return code, val_str


def parse_leica_gsi(content: str | Sequence[str]) -> list[TopoPoint]:
    """Le arquivo Leica GSI (GSI-8 / GSI-16) contendo coordenadas ou leituras."""
    lines = content.splitlines() if isinstance(content, str) else list(content)
    points: list[TopoPoint] = []

    for line in lines:
        l = line.strip()
        if not l or not l.startswith("*"):
            continue

        words = l.lstrip("*").split()
        data: dict[str, Any] = {}

        for w in words:
            code, val = _parse_gsi_word(w)
            if code:
                data[code] = val

        if "81" in data and "82" in data:
            p_name = str(data.get("11", f"P_{len(points)+1}"))
            e = float(data["81"])
            n = float(data["82"])
            z = float(data.get("83", 0.0))
            points.append(TopoPoint(name=p_name, easting=e, northing=n, elevation=z, source="LEICA_GSI"))

        elif "21" in data and "22" in data and "31" in data:
            p_name = str(data.get("11", f"P_{len(points)+1}"))
            hz = float(data["21"])
            vz = float(data["22"])
            sd = float(data["31"])
            hr = float(data.get("88", 0.0))

            obs = RawObservation(target_name=p_name, hz_deg=hz, vz_deg=vz, slope_dist=sd, hr=hr)
            pt = reduce_tacheometry(StationOccupation(station_name="GSI_ORIG"), obs)
            pt.source = "LEICA_GSI"
            points.append(pt)

    return points


# =============================================================================
# 3. PARSER RINEX (Cabecalho e Coordenadas Aproximadas GNSS)
# =============================================================================

@dataclass
class RinexHeaderInfo:
    """Informacoes essenciais extraidas do cabecalho RINEX."""
    version: float = 2.11
    file_type: str = "O"       # O = Observation
    marker_name: str = ""
    marker_number: str = ""
    observer: str = ""
    agency: str = ""
    receiver_number: str = ""
    receiver_type: str = ""
    receiver_version: str = ""
    antenna_number: str = ""
    antenna_type: str = ""
    approx_x: float = 0.0      # Coordenadas aproximadas ECEF X em metros
    approx_y: float = 0.0      # Coordenadas aproximadas ECEF Y em metros
    approx_z: float = 0.0      # Coordenadas aproximadas ECEF Z em metros
    antenna_delta_h: float = 0.0  # Altura da antena (H)
    antenna_delta_e: float = 0.0  # Excentricidade Este (E)
    antenna_delta_n: float = 0.0  # Excentricidade Norte (N)
    time_first_obs: str = ""
    time_last_obs: str = ""


RINEX_KNOWN_LABELS = (
    "RINEX VERSION / TYPE",
    "MARKER NAME",
    "MARKER NUMBER",
    "OBSERVER / AGENCY",
    "REC # / TYPE / VERS",
    "ANT # / TYPE",
    "APPROX POSITION XYZ",
    "ANTENNA: DELTA H/E/N",
    "TIME OF FIRST OBS",
    "TIME OF LAST OBS",
    "END OF HEADER",
)


def parse_rinex_header(content: str | Sequence[str]) -> RinexHeaderInfo:
    """Extrai todos os metadados do cabecalho de arquivos RINEX (v2.x e v3.x)."""
    lines = content.splitlines() if isinstance(content, str) else list(content)
    info = RinexHeaderInfo()

    for line in lines:
        if not line.strip():
            continue

        matched_label = ""
        data_part = ""

        # Tentativa 1: posicao padrao de 60 colunas
        if len(line) >= 60:
            lbl_candidate = line[60:].strip()
            for known in RINEX_KNOWN_LABELS:
                if known in lbl_candidate:
                    matched_label = known
                    data_part = line[:60]
                    break

        # Tentativa 2: busca por substring para linhas com espacamento flexivel
        if not matched_label:
            for known in RINEX_KNOWN_LABELS:
                if known in line:
                    matched_label = known
                    data_part = line[:line.index(known)]
                    break

        if not matched_label:
            continue

        if matched_label == "RINEX VERSION / TYPE":
            try:
                info.version = float(data_part[:20].strip())
                info.file_type = data_part[20:40].strip()[:1]
            except ValueError:
                pass

        elif matched_label == "MARKER NAME":
            info.marker_name = data_part.strip()

        elif matched_label == "MARKER NUMBER":
            info.marker_number = data_part.strip()

        elif matched_label == "OBSERVER / AGENCY":
            if len(data_part) >= 40:
                info.observer = data_part[:20].strip()
                info.agency = data_part[20:].strip()
            else:
                parts = data_part.split(None, 1)
                info.observer = parts[0] if parts else ""
                info.agency = parts[1] if len(parts) > 1 else ""

        elif matched_label == "REC # / TYPE / VERS":
            info.receiver_number = data_part[:20].strip() if len(data_part) >= 20 else ""
            info.receiver_type = data_part[20:40].strip() if len(data_part) >= 40 else data_part.strip()
            info.receiver_version = data_part[40:].strip() if len(data_part) >= 40 else ""

        elif matched_label == "ANT # / TYPE":
            info.antenna_number = data_part[:20].strip() if len(data_part) >= 20 else ""
            info.antenna_type = data_part[20:40].strip() if len(data_part) >= 40 else data_part.strip()

        elif matched_label == "APPROX POSITION XYZ":
            parts = data_part.split()
            if len(parts) >= 3:
                try:
                    info.approx_x = float(parts[0])
                    info.approx_y = float(parts[1])
                    info.approx_z = float(parts[2])
                except ValueError:
                    pass

        elif matched_label == "ANTENNA: DELTA H/E/N":
            parts = data_part.split()
            if len(parts) >= 3:
                try:
                    info.antenna_delta_h = float(parts[0])
                    info.antenna_delta_e = float(parts[1])
                    info.antenna_delta_n = float(parts[2])
                except ValueError:
                    pass

        elif matched_label == "TIME OF FIRST OBS":
            info.time_first_obs = data_part.strip()

        elif matched_label == "TIME OF LAST OBS":
            info.time_last_obs = data_part.strip()

        elif matched_label == "END OF HEADER":
            break

    return info


def extract_point_from_rinex(
    filepath_or_content: str | Path,
) -> TopoPoint:
    """Extrai ponto geodesico e metadados a partir de um arquivo RINEX de observacao."""
    if isinstance(filepath_or_content, Path) or (
        isinstance(filepath_or_content, str) and "\n" not in filepath_or_content and Path(filepath_or_content).exists()
    ):
        path = Path(filepath_or_content)
        content = path.read_text(encoding="utf-8", errors="ignore")
    else:
        content = str(filepath_or_content)

    header = parse_rinex_header(content)

    lon, lat, h = 0.0, 0.0, 0.0
    if abs(header.approx_x) > 1000.0:
        lons, lats, hs = LocalTopographicPlane._ecef_to_geodetic(
            header.approx_x, header.approx_y, header.approx_z
        )
        lon = float(lons[0])
        lat = float(lats[0])
        h = float(hs[0])

    p_name = header.marker_name or header.marker_number or "RINEX_GNSS"

    return TopoPoint(
        name=p_name,
        easting=header.approx_x,
        northing=header.approx_y,
        elevation=header.approx_z,
        description=f"GNSS Rec:{header.receiver_type} Ant:{header.antenna_type}",
        source="RINEX",
        attributes={
            "rinex_version": header.version,
            "approx_ecef": (header.approx_x, header.approx_y, header.approx_z),
            "approx_geodetic": (lon, lat, h),
            "antenna_delta": (header.antenna_delta_h, header.antenna_delta_e, header.antenna_delta_n),
            "observer": header.observer,
            "agency": header.agency,
            "time_first_obs": header.time_first_obs,
        },
    )
