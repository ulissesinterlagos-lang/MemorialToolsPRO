# Especificação do Software Topográfico CAD (Estilo Métrica TOPO)

## Objetivo
Construir um software desktop para Windows em Python compilável via PyInstaller, focado em topografia, georreferenciamento (INCRA/SIGEF), parcelamento de solo e CAD 2D/3D rápido e lógico.

## Stack Obrigatória
- Linguagem: Python 3.11+
- Geodésia, Geometria e MDT: `pyproj`, `shapely`, `numpy`, `scipy`
- Vetores GIS (SHP, GPKG, KML, GeoJSON): `geopandas`, `pyogrio`
- Planilha SIGEF (.ods): `odfpy`, `pandas`
- CAD (.dxf): `ezdxf`
- Documentos (.docx, .txt): `python-docx`
- Interface Gráfica (GUI): `DearPyGui` (viewport 2D rápida com pan/zoom, snap de vértices e menus técnicos)
- Testes: `pytest`

## Normas e Padrões Brasileiros Obrigatórios
1. **Datum e Projeções:** SIRGAS 2000 (EPSG:4674 Geográficas e zonas UTM 18S a 25S - EPSG:31978 a 31985), além de suporte a Plano Topográfico Local (PTL - NBR 14166).
2. **Georreferenciamento:** Norma Técnica para Georreferenciamento de Imóveis Rurais (INCRA 3ª Edição / Manual Técnico de Posicionamento e Limites).
3. **Topografia Clássica:** ABNT NBR 13133 (tolerâncias angulares e lineares de poligonais, irradiações).
4. **Registro Público:** Padrões de Memorial Descritivo exigidos por Cartórios de Registro de Imóveis (Lei 6.015/73), Prefeituras (loteamentos - Lei 6.766/79) e USUCAPIÃO.

## Regras de Arquitetura
1. Separar totalmente o núcleo matemático (`core/`) da interface gráfica (`ui/`).
2. Nenhuma tarefa é considerada concluída sem testes unitários passando em `tests/`.

## Status dos Módulos (TASK-01 a TASK-13)
- `core/geodesy.py`: Concluído e auditado (SIRGAS 2000, UTM 18S-25S, PTL NBR 14166).
- `core/importers_points.py`: Concluído e auditado (ASCII, Leica GSI, Topcon GTS, Nikon RAW, Sokkia SDR, RINEX).
- `core/sigef_ods.py`: Concluído e auditado (INCRA/SIGEF 3ª Edição ODS leitura/escrita/validação).
- `core/memorial.py`: Concluído e auditado (Memoriais multi-padrão INCRA, CRI Lei 6015, Prefeitura Lei 6766, Usucapião Prov. CNJ 65 em .docx/.txt).
- `core/vector_io.py`: Concluído e auditado (CAD DXF com camadas padronizadas, Shapefile, GeoPackage, GeoJSON, KML 2.2).
- `core/subdivision.py`: Concluído e auditado (Desmembramento paralelo/radial, divisão em N lotes, remembramento).
- `core/traverse.py`: Concluído e auditado (Poligonais fechadas/enquadradas/abertas, Bowditch/Transit, tolerâncias NBR 13133).
- `core/dtm.py`: Concluído e auditado (TIN Delaunay, breaklines, curvas de nível mestras/intermediárias suavizadas Chaikin).
- `core/earthwork.py`: Concluído e auditado (Prismas triangulares exatos, MDT vs Platô, MDT vs MDT, perfis e seções).
- `core/drawing_layout.py`: Concluído e auditado (Pranchas A0-A4, escala automática, malha UTM, carimbo ABNT, quadro analítico).
- `ui/cad_viewport.py`: Concluído e auditado (Viewport 2D, pan/zoom, snap magnético, medições em tempo real, frustum culling).
- `ui/dialogs.py`: Concluído e integrado (Assistentes modais conectados aos motores do core e menus DearPyGui).
- `topocad.spec` e `build_exe.py`: Configurados para empacotamento completo com PyInstaller incluindo dependências C/dados ocultos.
