"""Nucleo geodesico, topografico e calculos segundo normas brasileiras (NBR 13133, NBR 14166, INCRA/SIGEF).

Datum padrao: SIRGAS 2000 (EPSG:4674)
Zonas UTM: 18S a 25S (EPSG:31978 a 31985)
Plano Topografico Local (PTL) segundo ABNT NBR 14166.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np
import pyproj
from pyproj import CRS, Transformer

# Parametros do Elipsoide GRS80 / SIRGAS 2000
GRS80_A = 6378137.0  # Semieixo maior em metros
GRS80_F = 1.0 / 298.257222101  # Achatamento
GRS80_B = GRS80_A * (1.0 - GRS80_F)  # Semieixo menor
GRS80_E2 = 2.0 * GRS80_F - GRS80_F**2  # Primeira excentricidade ao quadrado
GRS80_E_PRIME2 = (GRS80_A**2 - GRS80_B**2) / (GRS80_B**2)  # Segunda excentricidade ao quadrado

EPSG_SIRGAS2000_GEOG = 4674

UTM_ZONES_SIRGAS2000 = {
    18: 31978,
    19: 31979,
    20: 31980,
    21: 31981,
    22: 31982,
    23: 31983,
    24: 31984,
    25: 31985,
}


def decimal_to_dms(deg: float) -> tuple[int, int, float]:
    """Converte graus decimais para graus, minutos e segundos (DMS)."""
    sign = -1 if deg < 0 else 1
    val = abs(deg)
    d = int(val)
    remainder = (val - d) * 60.0
    m = int(remainder)
    s = (remainder - m) * 60.0
    s = round(s, 4)
    if s >= 60.0:
        s = 0.0
        m += 1
    if m >= 60:
        m = 0
        d += 1
    return sign * d, m, s


def dms_to_decimal(degrees: int, minutes: int, seconds: float) -> float:
    """Converte graus, minutos e segundos para graus decimais."""
    sign = -1 if degrees < 0 else 1
    return sign * (abs(degrees) + (minutes / 60.0) + (seconds / 3600.0))


def format_dms(deg: float, decimals: int = 2) -> str:
    """Formata angulo em formato legivel (ex: 125°30'15.25\")."""
    d, m, s = decimal_to_dms(deg)
    sec_str = f"{s:05.{decimals}f}"
    return f"{d}°{m:02d}'{sec_str}\""


def calculate_azimuth(x1: float, y1: float, x2: float, y2: float) -> float:
    """Calcula o azimute plano a partir de dois pontos (E1, N1) e (E2, N2).

    Retorna o angulo em graus decimais [0, 360).
    """
    dx = x2 - x1
    dy = y2 - y1
    az_rad = math.atan2(dx, dy)
    az_deg = math.degrees(az_rad)
    return az_deg % 360.0


def calculate_bearing(azimuth: float) -> tuple[float, str]:
    """Converte azimute (0-360 deg) em rumo e seu quadrante (NE, SE, SW, NW).

    Retorna (rumo_em_graus, quadrante).
    """
    az = azimuth % 360.0
    if az == 0.0 or az == 360.0:
        return 0.0, "N"
    elif az == 90.0:
        return 90.0, "E"
    elif az == 180.0:
        return 0.0, "S"
    elif az == 270.0:
        return 90.0, "W"
    elif 0.0 < az < 90.0:
        return az, "NE"
    elif 90.0 < az < 180.0:
        return 180.0 - az, "SE"
    elif 180.0 < az < 270.0:
        return az - 180.0, "SW"
    else:
        return 360.0 - az, "NW"


def format_bearing(azimuth: float, decimals: int = 2) -> str:
    """Retorna o rumo formatado em string (ex: '45°12\'30.12\" NE')."""
    rumo_deg, quad = calculate_bearing(azimuth)
    if quad in ("N", "S", "E", "W"):
        return f"{format_dms(rumo_deg, decimals)} {quad}"
    return f"{format_dms(rumo_deg, decimals)} {quad}"


def calculate_horizontal_distance(x1: float, y1: float, x2: float, y2: float) -> float:
    """Calcula a distancia horizontal plana entre dois pontos."""
    return math.hypot(x2 - x1, y2 - y1)


def calculate_slope_distance(x1: float, y1: float, z1: float, x2: float, y2: float, z2: float) -> float:
    """Calcula a distancia inclinada entre dois pontos tridimensionais."""
    return math.sqrt((x2 - x1)**2 + (y2 - y1)**2 + (z2 - z1)**2)


def polygon_area_and_perimeter(vertices: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Calcula a area (Gauss / Shoelace) e o perimetro de uma poligonal plana fechada.

    Aceita lista de vertices (X, Y) ou (E, N).
    Retorna (area_m2, perimetro_m).
    """
    if len(vertices) < 3:
        raise ValueError("Uma poligonal requer ao menos 3 vertices.")

    pts = list(vertices)
    # Garante fechamento para o loop
    if pts[0] != pts[-1]:
        pts.append(pts[0])

    coords = np.asarray(pts, dtype=np.float64)
    x = coords[:, 0]
    y = coords[:, 1]

    # Area de Gauss
    area = 0.5 * np.abs(np.dot(x[:-1], y[1:]) - np.dot(y[:-1], x[1:]))

    # Perimetro
    dx = np.diff(x)
    dy = np.diff(y)
    perimeter = float(np.sum(np.hypot(dx, dy)))

    return float(area), perimeter


def get_utm_epsg_for_longitude(longitude: float) -> int:
    """Determina o codigo EPSG UTM (SIRGAS 2000, Hemisferio Sul) para a longitude fornecida."""
    zone = int(math.floor((longitude + 180.0) / 6.0)) + 1
    if zone not in UTM_ZONES_SIRGAS2000:
        raise ValueError(f"Zona UTM {zone} fora da cobertura do territorio brasileiro atendida (18S a 25S).")
    return UTM_ZONES_SIRGAS2000[zone]


def geodetic_to_utm(
    longitude: float | Sequence[float],
    latitude: float | Sequence[float],
    utm_zone: int | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Converte coordenadas Geograficas (SIRGAS 2000 EPSG:4674) para Projecao UTM.

    longitude: longitude em graus decimais (oeste negativo)
    latitude: latitude em graus decimais (sul negativo)
    utm_zone: numero da zona UTM (18 a 25). Se None, calculado pela media das longitudes.
    Retorna (Easting, Northing) em metros.
    """
    lon_arr = np.atleast_1d(longitude).astype(np.float64)
    lat_arr = np.atleast_1d(latitude).astype(np.float64)

    if utm_zone is None:
        mean_lon = float(np.mean(lon_arr))
        zone = int(math.floor((mean_lon + 180.0) / 6.0)) + 1
    else:
        zone = utm_zone

    if zone not in UTM_ZONES_SIRGAS2000:
        raise ValueError(f"Zona UTM {zone} invalida para SIRGAS 2000 Sul (permitido 18 a 25).")

    epsg_utm = UTM_ZONES_SIRGAS2000[zone]
    crs_geog = CRS.from_epsg(EPSG_SIRGAS2000_GEOG)
    crs_utm = CRS.from_epsg(epsg_utm)
    transformer = Transformer.from_crs(crs_geog, crs_utm, always_xy=True)

    easting, northing = transformer.transform(lon_arr, lat_arr)
    return easting, northing


def utm_to_geodetic(
    easting: float | Sequence[float],
    northing: float | Sequence[float],
    utm_zone: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Converte coordenadas UTM (SIRGAS 2000 Sul) para Geograficas EPSG:4674.

    Retorna (longitude, latitude) em graus decimais.
    """
    if utm_zone not in UTM_ZONES_SIRGAS2000:
        raise ValueError(f"Zona UTM {utm_zone} invalida para SIRGAS 2000 Sul (permitido 18 a 25).")

    epsg_utm = UTM_ZONES_SIRGAS2000[utm_zone]
    crs_utm = CRS.from_epsg(epsg_utm)
    crs_geog = CRS.from_epsg(EPSG_SIRGAS2000_GEOG)
    transformer = Transformer.from_crs(crs_utm, crs_geog, always_xy=True)

    e_arr = np.atleast_1d(easting).astype(np.float64)
    n_arr = np.atleast_1d(northing).astype(np.float64)

    lon, lat = transformer.transform(e_arr, n_arr)
    return lon, lat


@dataclass(frozen=True)
class PTLOrigin:
    """Parametros do Ponto de Origem para o Plano Topografico Local (NBR 14166)."""
    latitude: float   # Graus decimais
    longitude: float  # Graus decimais
    altitude: float   # Altitude geometrica h0 (metros)
    x0: float = 150000.0  # Coordenada Este atribuida ao polo (padrao NBR 14166 = 150.000m)
    y0: float = 250000.0  # Coordenada Norte atribuida ao polo (padrao NBR 14166 = 250.000m)


class LocalTopographicPlane:
    """Implementacao rigorosa do Plano Topografico Local (PTL - ABNT NBR 14166).

    Utiliza a transformacao topocentrica (ENU - East, North, Up) a partir das
    coordenadas geocentricas cartesianas (ECEF) no elipsoide SIRGAS 2000 / GRS80.
    """

    def __init__(self, origin: PTLOrigin):
        self.origin = origin
        self.phi0 = math.radians(origin.latitude)
        self.lam0 = math.radians(origin.longitude)
        self.h0 = origin.altitude
        self.x0 = origin.x0
        self.y0 = origin.y0

        # Calculo do ponto de origem no espaco geocentrico ECEF
        self.x_ecef_0, self.y_ecef_0, self.z_ecef_0 = self._geodetic_to_ecef(
            origin.longitude, origin.latitude, origin.altitude
        )

        # Matriz de rotacao topocentrica (ECEF -> Topocentrico [e, n, u])
        # e = -sin(lam)*dX + cos(lam)*dY
        # n = -sin(phi)*cos(lam)*dX - sin(phi)*sin(lam)*dY + cos(phi)*dZ
        # u = cos(phi)*cos(lam)*dX + cos(phi)*sin(lam)*dY + sin(phi)*dZ
        sin_phi = math.sin(self.phi0)
        cos_phi = math.cos(self.phi0)
        sin_lam = math.sin(self.lam0)
        cos_lam = math.cos(self.lam0)

        self.rot_matrix = np.array([
            [-sin_lam, cos_lam, 0.0],
            [-sin_phi * cos_lam, -sin_phi * sin_lam, cos_phi],
            [cos_phi * cos_lam, cos_phi * sin_lam, sin_phi],
        ], dtype=np.float64)

        # Matriz inversa (Topocentrico -> ECEF) e a transposta
        self.inv_rot_matrix = self.rot_matrix.T

    @staticmethod
    def _geodetic_to_ecef(
        lon: float | np.ndarray,
        lat: float | np.ndarray,
        h: float | np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Converte Geodetic (SIRGAS 2000) para ECEF X, Y, Z (metros)."""
        phi = np.radians(lat)
        lam = np.radians(lon)
        sin_phi = np.sin(phi)
        cos_phi = np.cos(phi)

        # Grande Normal N(phi)
        n = GRS80_A / np.sqrt(1.0 - GRS80_E2 * sin_phi**2)

        x = (n + h) * cos_phi * np.cos(lam)
        y = (n + h) * cos_phi * np.sin(lam)
        z = (n * (1.0 - GRS80_E2) + h) * sin_phi
        return x, y, z

    @staticmethod
    def _ecef_to_geodetic(
        x: float | np.ndarray,
        y: float | np.ndarray,
        z: float | np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Metodo iterativo rigoroso de Bowring para ECEF -> Geodesica (lat, lon, h)."""
        x_arr = np.atleast_1d(x).astype(np.float64)
        y_arr = np.atleast_1d(y).astype(np.float64)
        z_arr = np.atleast_1d(z).astype(np.float64)

        p = np.hypot(x_arr, y_arr)
        theta = np.arctan2(z_arr * GRS80_A, p * GRS80_B)
        
        sin_theta = np.sin(theta)
        cos_theta = np.cos(theta)

        lat = np.arctan2(
            z_arr + GRS80_E_PRIME2 * GRS80_B * sin_theta**3,
            p - GRS80_E2 * GRS80_A * cos_theta**3,
        )
        lon = np.arctan2(y_arr, x_arr)

        sin_lat = np.sin(lat)
        n = GRS80_A / np.sqrt(1.0 - GRS80_E2 * sin_lat**2)
        h = (p / np.cos(lat)) - n

        return np.degrees(lon), np.degrees(lat), h

    def geodetic_to_ptl(
        self,
        longitude: float | Sequence[float],
        latitude: float | Sequence[float],
        altitude: float | Sequence[float],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Transforma coordenadas geodesicas (lon, lat, h) para o PTL (X_ptl, Y_ptl, Z_ptl).

        Retorna X_ptl, Y_ptl, Z_ptl.
        """
        lon_arr = np.atleast_1d(longitude).astype(np.float64)
        lat_arr = np.atleast_1d(latitude).astype(np.float64)
        h_arr = np.atleast_1d(altitude).astype(np.float64)

        x_e, y_e, z_e = self._geodetic_to_ecef(lon_arr, lat_arr, h_arr)
        dx = x_e - self.x_ecef_0
        dy = y_e - self.y_ecef_0
        dz = z_e - self.z_ecef_0

        diff_vector = np.vstack([dx, dy, dz])  # shape (3, N)
        enu = np.dot(self.rot_matrix, diff_vector)  # shape (3, N)

        e = enu[0]
        n = enu[1]
        u = enu[2]

        x_ptl = self.x0 + e
        y_ptl = self.y0 + n
        z_ptl = self.h0 + u
        return x_ptl, y_ptl, z_ptl

    def ptl_to_geodetic(
        self,
        x_ptl: float | Sequence[float],
        y_ptl: float | Sequence[float],
        z_ptl: float | Sequence[float],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Transforma coordenadas do PTL (X_ptl, Y_ptl, Z_ptl) de volta para Geodesicas (lon, lat, h)."""
        x_arr = np.atleast_1d(x_ptl).astype(np.float64)
        y_arr = np.atleast_1d(y_ptl).astype(np.float64)
        z_arr = np.atleast_1d(z_ptl).astype(np.float64)

        e = x_arr - self.x0
        n = y_arr - self.y0
        u = z_arr - self.h0

        enu = np.vstack([e, n, u])  # (3, N)
        d_ecef = np.dot(self.inv_rot_matrix, enu)  # (3, N)

        x_e = d_ecef[0] + self.x_ecef_0
        y_e = d_ecef[1] + self.y_ecef_0
        z_e = d_ecef[2] + self.z_ecef_0

        return self._ecef_to_geodetic(x_e, y_e, z_e)

    def scale_factor_ptl_to_ellipsoid(self, latitude: float, height: float) -> float:
        """Fator de escala de altitude (Kh) conforme NBR 14166.

        Kh = 1 + h / Rm, onde Rm e o raio medio de curvatura do elipsoide.
        """
        phi = math.radians(latitude)
        sin_phi = math.sin(phi)
        # Raio de curvatura da secao meridiana
        m = (GRS80_A * (1.0 - GRS80_E2)) / ((1.0 - GRS80_E2 * sin_phi**2)**1.5)
        # Raio da grande normal
        n = GRS80_A / math.sqrt(1.0 - GRS80_E2 * sin_phi**2)
        r_m = math.sqrt(m * n)
        return 1.0 + (height / r_m)
