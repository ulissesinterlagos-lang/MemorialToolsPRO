# Especificação do Software Topográfico CAD (Estilo Métrica TOPO)

## Objetivo
Construir um software desktop para Windows em Python compilável via PyInstaller/Nuitka, focado em topografia, georreferenciamento (INCRA/SIGEF) e CAD 2D rápido e lógico.

## Stack Obrigatória
- Linguagem: Python 3.11+
- Geodésia e Geometria: `pyproj`, `shapely`, `numpy`
- Planilha SIGEF (.ods): `odfpy`, `pandas`
- CAD (.dxf): `ezdxf`
- Interface Gráfica (GUI): `DearPyGui` (foco em viewport 2D rápida com pan/zoom, snap de vértices e menus técnicos)
- Testes: `pytest`

## Regras de Arquitetura
1. Separar totalmente o núcleo matemático (`core/`) da interface gráfica (`ui/`).
2. Todo cálculo topográfico deve suportar SIRGAS 2000 (UTM e Geográficas - EPSG:4674 e zonas UTM 18S a 25S).
3. Nenhuma tarefa é considerada concluída sem testes unitários passando em `tests/`.
