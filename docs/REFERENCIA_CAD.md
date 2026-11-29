# Referência de comportamento do CAD (VitaCAD)

Fonte de inspiração: projeto CADCraft (github.com/storytold/cadcraft), apenas como
referência de RESULTADO. Não copiar código. Implementar de forma independente em Python.

## Princípios
- Toda ferramenta é um COMANDO. Menu, botão da barra e linha de comando chamam o mesmo comando.
- O motor (core/cad_engine.py) não conhece a interface; a UI (DearPyGui) só envia eventos
  (clique, tecla, texto) e desenha o que o motor devolve. Isso permite testar sem janela.
- Comandos têm estados e prompts: ex. LINE -> "Primeiro ponto:" -> "Próximo ponto ou [Desfazer/Fechar]:".
- Enter, espaço ou botão direito finalizam ou repetem o último comando; Esc cancela.

## Linha de comando
- Campo de texto fixo no rodapé, com histórico (setas cima/baixo) e aliases:
  L=LINE, PL=PLINE, C=CIRCLE, A=ARC, REC=RECTANG, PO=POINT, M=MOVE, CO=COPY, RO=ROTATE,
  SC=SCALE, MI=MIRROR, O=OFFSET, TR=TRIM, EX=EXTEND, E=ERASE, U=UNDO, Z=ZOOM, LA=LAYER.
- Entrada de coordenadas: "x,y" absoluta, "@dx,dy" relativa, "@dist<angulo" polar,
  "#x,y" absoluta forçada. Entrada direta de distância: mover o mouse na direção e digitar a distância.

## Desenho (Draw)
LINE (sequência de segmentos, Desfazer, Fechar), POLYLINE, CIRCLE (centro+raio, centro+diâmetro,
2 pontos, 3 pontos), ARC, RECTANGLE, POLYGON, POINT (com estilo e tamanho visíveis), TEXT.

## Edição (Modify)
ERASE, MOVE, COPY, ROTATE, SCALE, MIRROR, OFFSET, TRIM, EXTEND, FILLET, CHAMFER,
BREAK, JOIN, EXPLODE. Todos com seleção prévia ou posterior.

## Precisão
- Object snap: endpoint, midpoint, center, node (ponto), quadrant, intersection,
  perpendicular, nearest, com marcador visual diferente por tipo e rótulo no cursor.
- ORTHO (F8) e POLAR (F10) com ângulos configuráveis; GRID snap (F9).
- Seleção por clique, janela (esquerda->direita, só objetos totalmente dentro)
  e captura (direita->esquerda, objetos que tocam). Grips (pegadores) nos objetos selecionados.

## Camadas e propriedades
- Painel de camadas: ligar/desligar, congelar, bloquear, cor, tipo de linha, espessura.
- Camada atual definida; novos objetos nascem nela. Painel de propriedades edita objeto selecionado.

## Visualização
- Zoom na roda do mouse centrado no cursor, pan com botão do meio, Zoom Extents (Z, E), Zoom Window.
- Canvas sempre vazio ao iniciar um desenho novo; geometria só vem de comandos ou de importação.
- Undo/Redo ilimitado (Ctrl+Z / Ctrl+Y) para toda operação de desenho e edição.

## Arquivos
Abrir/salvar DXF (ezdxf), exportar PNG/PDF da vista, salvar projeto nativo (.json).

## Cotas e anotação (fase posterior)
Cotas lineares, alinhadas, angulares e de raio; hachura; blocos.

## Automação
Todo comando deve poder ser chamado por código: engine.run("LINE 0,0 @10,0 @0,5 C"),
retornando o estado do desenho. Isso permite testes automáticos e uso por agentes.
---
# Complemento: funções de referência (software de topografia brasileiro, tipo Métrica TOPO)

Usar apenas como referência de RESULTADO e fluxo de trabalho. Não copiar interface, nomes
proprietários nem textos. Implementar de forma original. Prioridade: P1 = essencial,
P2 = importante, P3 = futuro. Funções que já existem em core/ devem ser REUSADAS, não reescritas.

## A. Projeto e arquivos (P1)
- Novo, abrir, salvar projeto; backup automático e restauração do último backup.
- Importar e exportar DXF/DWG (DWG opcional via conversor externo), importar PDF como fundo,
  exportar KML e SHP, importar KML e SHP.
- Imprimir/plotar a prancha com escala; purge de camadas, blocos e estilos não usados.
- Cadastros reutilizáveis (P2): clientes, serviços, imóveis, responsáveis técnicos, com
  vínculo ao projeto para preencher memoriais e selos automaticamente.
- Opções de exibição: unidades, casas decimais, tamanho de pontos e textos.

## B. Pontos (P1)
- Criar ponto isolado; criar símbolo; inserir símbolo em pontos existentes.
- Numerar/pontuar os vértices de uma polilinha em sequência (M-01, M-02...) com prefixo e
  numeração inicial configuráveis; gerar textos com número, coordenadas ou cota nos pontos.
- Importar pontos de ASCII (UTM ou local) e de coletores GNSS; interpolar pontos; gerar pontos
  sobre curvas de nível; capturar altimetria de um MDT/raster para os pontos.
- Locação: lista de pontos de locação em UTM e em Lat/Long a partir de estação e ré.
- Referência de nível (altitude) editável por ponto.

## C. Segmentos e polilinhas (P1)
- LINE, POLYLINE, mão livre, multilinhas, arco, círculo, elipse, retângulo, texto, tabela, hachura.
- Auto-linha: ligar pontos automaticamente na ordem de numeração.
- Região/contorno: criar polilinha fechada clicando dentro de uma área delimitada por linhas.
- Edição de polilinha: inserir, remover e quebrar vértice; remover segmento; juntar; inverter
  sentido; localizar e remover vértices duplicados.
- Geotrecho: criar trecho a partir de rumo/azimute e distância digitados.
- Retificar matrícula: ajustar a poligonal para a descrição da matrícula existente.
- Ler memorial: interpretar um memorial descritivo em texto e restituir (redesenhar) a poligonal.

## D. Cotas e anotações (P1/P2)
- Cotar segmentos (distância, azimute ou rumo), curvas circulares (raio, arco, corda), ângulos
  e lotes inteiros automaticamente, com posição do texto ajustada para não sobrepor.
- Estilos de dimensão e de texto; tabelas de coordenadas e áreas; atributos e blocos
  (criar, inserir, exportar bloco).

## E. Edição geral de CAD (P1)
- Apagar, copiar, mover, rotacionar, escalar, espelhar, paralela (offset), múltiplas cópias
  (array retangular e polar), alinhar, esticar (stretch), comprimento (lengthen), cortar, estender,
  dividir segmento ou arco em partes iguais, quebrar, concordância (fillet), chanfro, explodir.
- Seleção: janela, captura, laço, selecionar similar, seleção rápida por propriedade.
- Propriedades editáveis; igualar propriedades; trazer para frente/enviar para trás.
- Camada, cor, tipo de linha, espessura, estilo de ponto, estilo de texto.
- Undo/Redo, copiar/colar entre projetos.

## F. Visualização (P1)
- Pan, zoom janela, extents, in, out, anterior, zoom na camada; regenerar; órbita 3D e vista em planta.
- Listar propriedades do objeto; linha de comando redimensionável (F2) com histórico.

## G. Topografia e medição (P1)
- Área, comprimento (de polilinha), distância e azimute entre dois pontos, coordenada de um ponto
  clicado, ângulo entre alinhamentos.
- Divisão de áreas (por área exata, por proporção, por N partes, paralela ou por ponto fixo).
- Geoclique: clicar em divisa para gerar a descrição do confrontante; clicar em vértice para ver
  seus dados (coordenadas, sigmas, método); definir confrontações por clique.
- Roteiro perimétrico (tabela de vértices, rumos/azimutes, distâncias, confrontantes).
- Memorial descritivo: fluxo = escolher polilinha fechada -> escolher vértice inicial e sentido
  -> escolher modelo -> editar dados -> gerar documento (DOC/DOCX/TXT) e opcionalmente gerar
  pontos/símbolos no desenho. Biblioteca grande de modelos (dezenas) editáveis pelo usuário
  em um editor de modelos com campos variáveis; documentos auxiliares (cartas de anuência).
- Converter sistema de coordenadas (UTM <-> Geográfica, fusos, datums SIRGAS 2000/SAD69/WGS84).
- Inserir georreferência no projeto (fuso, meridiano central, datum, convergência meridiana).
- Transposição (mudar de fuso/plano) e Plano Topográfico Local.
- Talude: desenhar taludes de corte/aterro com inclinação e altura.
- Inserir folha/prancha com carimbo e escala; planta de situação automática; malha de coordenadas.
- Imagens georreferenciadas de satélite como fundo (mosaico por região) com medição sobre elas.

## H. Georreferenciamento INCRA/SIGEF (P1/P2)
- Criar planilha SIGEF (.ods) a partir da poligonal, em UTM (SGL) e Lat/Long; ler/importar
  CSV/planilha; exibir parcelas SIGEF no desenho; abrir portal.
- Inserir sigmas (RMS) por vértice; comparar coordenadas entre duas versões; definir cota zero.
- Área em Sistema Geodésico Local (SGL) e área elipsoidal; vértice virtual.
- Roteiro perimétrico e memorial descritivo conforme a edição vigente da norma técnica.
- Assinatura/identificação do responsável no documento.

## I. CAR e agro (P3)
- Criar e editar projeto CAR (camadas de APP, reserva legal, uso do solo) exportando shapefile.
- Agro: cortar, prolongar e estender linhas de plantio dentro de um talhão e gerar tabela
  de linhas de plantio.

## J. Volumetria e MDT (P2)
- Triangulação (TIN) com edição manual de triângulos, adensamento e expansão do MDT.
- Platô plano e inclinado; volume MDT x MDT; volume MDT x plano; volume por região; área de
  superfície; quadro de resultados.
- Curvas de nível geradas e cotadas automaticamente (equidistância e mestras configuráveis).
- Mapas temáticos: declividade, elevação, inundação (cota de água), manchas de corte/aterro.
- Perfil longitudinal criar/editar, estaqueamento, seção tipo, colar seção ao longo do eixo.
- Exportar MDT de projeto.

## K. Loteamentos e urbano (P2)
- Novo projeto de loteamento a partir da gleba: definir ruas, frentes, fundos, esquinas, chanfros,
  vértices e edificações; numeração automática de lotes e quadras.
- Checar lotes (área mínima, testada mínima), editar e limpar lotes.
- Cotar lotes automaticamente.
- Tabelas: áreas de lotes, áreas por quadra, relatório de áreas, de curvas, de edificações,
  cadastro urbano.
- Memorial descritivo por lote e por quadra; planta individual de cada lote (PDF/DXF);
  documentos de lotes em lote; locação dos pontos de cada lote.

## L. Interface (P1)
- Abas por contexto (Início, Editar, Exibir, Pontos, Segmentos, Formas, Modificar, Topografia,
  GeoINCRA, Volumetria, Urbano) com ícones, e TODA função acessível também por comando digitado.
- Aliases curtos de comando em português e inglês (ex.: L/LINHA, PL, C, A, M, CO, E, O, TR, EX).
