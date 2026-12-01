#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gyu.py - Transpilador da linguagem .gyu (ScootTrack)

O Product Owner descreve, em um arquivo .gyu, a area permitida para o trafego de
patinetes e quantas rodadas de captura sem movimentacao desativam um patinete.
Este programa le o .gyu e GERA um validador em Python (codigo-alvo) que confere se
as coordenadas capturadas (output.csv do gerar.py) respeitam essas regras.

Fases do transpilador:
    1. Lexica      texto  -> tokens
    2. Sintatica   tokens -> AST (arvore sintatica)
    3. Semantica   AST    -> modelo validado (poligono, rodadas, tolerancia)
    4. Geracao     modelo -> codigo Python do validador

Uso:
    python gyu.py compilar frota.gyu [-o validador_frota.py]
    python gyu.py validar  frota.gyu output.csv [--json relatorio.json]
    python gyu.py fases    frota.gyu        (mostra tokens, AST e modelo)
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Tuple, Union


# ====================================================================== erros
class ErroGyu(Exception):
    def __init__(self, msg, linha=None, coluna=None, fase="erro"):
        self.msg, self.linha, self.coluna, self.fase = msg, linha, coluna, fase
        super().__init__(self.formatar())

    def formatar(self):
        loc = f" (linha {self.linha}, coluna {self.coluna})" if self.linha else ""
        return f"[{self.fase}]{loc} {self.msg}"


class FalhaCompilacao(Exception):
    """Reune um ou mais ErroGyu."""
    def __init__(self, erros):
        self.erros = list(erros)
        super().__init__("; ".join(e.formatar() for e in self.erros))


# =================================================================== 1. lexica
@dataclass(frozen=True)
class Token:
    tipo: str
    valor: str
    linha: int
    coluna: int


_ESPEC = [
    ("COMENTARIO", r"\#[^\n]*"),
    ("ESPACO", r"[ \t\r]+"),
    ("NL", r"\n"),
    ("NUM", r"[+-]?\d+(?:\.\d+)?"),
    ("STR", r'"[^"\n]*"'),
    ("ID", r"[A-Za-z_][A-Za-z_0-9]*"),
    ("LBRACE", r"\{"),
    ("RBRACE", r"\}"),
    ("LPAREN", r"\("),
    ("RPAREN", r"\)"),
    ("VIRGULA", r","),
]
_MESTRE = re.compile("|".join(f"(?P<{n}>{p})" for n, p in _ESPEC))


def tokenizar(texto: str) -> List[Token]:
    tokens, pos, linha, inicio_linha = [], 0, 1, 0
    while pos < len(texto):
        m = _MESTRE.match(texto, pos)
        coluna = pos - inicio_linha + 1
        if not m:
            ch = texto[pos]
            if ch == '"':
                raise ErroGyu("texto sem aspas de fechamento", linha, coluna, "léxico")
            raise ErroGyu(f"caractere inesperado {ch!r}", linha, coluna, "léxico")
        tipo = m.lastgroup
        if tipo == "NL":
            linha += 1
            inicio_linha = m.end()
        elif tipo not in ("ESPACO", "COMENTARIO"):
            tokens.append(Token(tipo, m.group(), linha, coluna))
        pos = m.end()
    tokens.append(Token("EOF", "", linha, pos - inicio_linha + 1))
    return tokens


# ============================================================== 2. sintatica
@dataclass
class Ponto:
    lat: float
    lon: float
    linha: int
    coluna: int


@dataclass
class Area:
    pontos: List[Ponto]
    linha: int
    coluna: int


@dataclass
class Desativacao:
    rodadas: Union[int, float]
    linha: int
    coluna: int


@dataclass
class Tolerancia:
    metros: float
    linha: int
    coluna: int


@dataclass
class Frota:
    nome: str
    itens: list
    linha: int
    coluna: int


class Parser:
    """
    Gramatica (EBNF):
        frota      := 'frota' STRING '{' { item } '}'
        item       := area | desativacao | tolerancia
        area       := 'area' '{' { ponto } '}'
        ponto      := '(' NUMERO ',' NUMERO ')'                 # (lat, lon)
        desativacao:= 'desativar_apos' NUMERO 'rodadas_sem_movimento'
        tolerancia := 'tolerancia' NUMERO 'metros'              # opcional
    """

    def __init__(self, tokens: List[Token]):
        self.t, self.i = tokens, 0

    @property
    def atual(self) -> Token:
        return self.t[self.i]

    def _erro(self, esperado: str):
        tk = self.atual
        achado = "fim do arquivo" if tk.tipo == "EOF" else repr(tk.valor)
        raise ErroGyu(f"esperado {esperado}, encontrado {achado}", tk.linha, tk.coluna, "sintático")

    def _consumir(self, tipo: str, esperado: str, valor: Optional[str] = None) -> Token:
        tk = self.atual
        if tk.tipo != tipo or (valor is not None and tk.valor != valor):
            self._erro(esperado)
        self.i += 1
        return tk

    @staticmethod
    def _numero(texto: str) -> Union[int, float]:
        return float(texto) if "." in texto else int(texto)

    def parse(self) -> Frota:
        ini = self._consumir("ID", "a palavra 'frota'", "frota")
        nome = self._consumir("STR", "o nome da frota entre aspas").valor.strip('"')
        self._consumir("LBRACE", "'{'")
        itens = []
        while self.atual.tipo != "RBRACE":
            if self.atual.tipo == "EOF":
                self._erro("'}' para fechar a frota")
            itens.append(self._item())
        self._consumir("RBRACE", "'}'")
        self._consumir("EOF", "fim do arquivo")
        return Frota(nome, itens, ini.linha, ini.coluna)

    def _item(self):
        tk = self.atual
        if tk.tipo == "ID" and tk.valor == "area":
            self.i += 1
            self._consumir("LBRACE", "'{' depois de 'area'")
            pontos = []
            while self.atual.tipo == "LPAREN":
                pontos.append(self._ponto())
            self._consumir("RBRACE", "'(' (outro ponto) ou '}'")
            return Area(pontos, tk.linha, tk.coluna)
        if tk.tipo == "ID" and tk.valor == "desativar_apos":
            self.i += 1
            n = self._consumir("NUM", "um número de rodadas")
            self._consumir("ID", "'rodadas_sem_movimento'", "rodadas_sem_movimento")
            return Desativacao(self._numero(n.valor), tk.linha, tk.coluna)
        if tk.tipo == "ID" and tk.valor == "tolerancia":
            self.i += 1
            n = self._consumir("NUM", "um valor em metros")
            self._consumir("ID", "'metros'", "metros")
            return Tolerancia(float(n.valor), tk.linha, tk.coluna)
        self._erro("'area', 'desativar_apos' ou 'tolerancia'")

    def _ponto(self) -> Ponto:
        ab = self._consumir("LPAREN", "'('")
        lat = self._consumir("NUM", "a latitude").valor
        self._consumir("VIRGULA", "',' entre latitude e longitude")
        lon = self._consumir("NUM", "a longitude").valor
        self._consumir("RPAREN", "')'")
        return Ponto(float(lat), float(lon), ab.linha, ab.coluna)


# ============================================================== 3. semantica
@dataclass
class Modelo:
    nome: str
    poligono: List[Tuple[float, float]]   # (lat, lon)
    rodadas: int
    tolerancia_m: float


def _orient(a, b, c) -> int:
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return 0 if abs(v) < 1e-15 else (1 if v > 0 else -1)


def _no_seg(a, b, p) -> bool:
    return (min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]))


def _segmentos_se_cruzam(p1, p2, p3, p4) -> bool:
    o1, o2, o3, o4 = _orient(p1, p2, p3), _orient(p1, p2, p4), _orient(p3, p4, p1), _orient(p3, p4, p2)
    if o1 != o2 and o3 != o4:
        return True
    return ((o1 == 0 and _no_seg(p1, p2, p3)) or (o2 == 0 and _no_seg(p1, p2, p4))
            or (o3 == 0 and _no_seg(p3, p4, p1)) or (o4 == 0 and _no_seg(p3, p4, p2)))


def _area_assinada(pts) -> float:
    return sum(pts[i][1] * pts[(i + 1) % len(pts)][0] - pts[(i + 1) % len(pts)][1] * pts[i][0]
               for i in range(len(pts))) / 2.0


def analisar(frota: Frota):
    """Devolve (modelo | None, erros, avisos). Coleta TODOS os erros, nao so o primeiro."""
    erros, avisos = [], []
    areas = [i for i in frota.itens if isinstance(i, Area)]
    deses = [i for i in frota.itens if isinstance(i, Desativacao)]
    tols = [i for i in frota.itens if isinstance(i, Tolerancia)]

    def e(msg, no):
        erros.append(ErroGyu(msg, no.linha, no.coluna, "semântico"))

    if not areas:
        erros.append(ErroGyu("falta o bloco 'area { ... }' com os vértices permitidos", frota.linha, frota.coluna, "semântico"))
    if not deses:
        erros.append(ErroGyu("falta 'desativar_apos N rodadas_sem_movimento'", frota.linha, frota.coluna, "semântico"))
    for lista, nome in ((areas, "area"), (deses, "desativar_apos"), (tols, "tolerancia")):
        for extra in lista[1:]:
            e(f"'{nome}' foi declarado mais de uma vez", extra)

    poligono = []
    if areas:
        a = areas[0]
        pts = list(a.pontos)
        for p in pts:
            if not -90 <= p.lat <= 90:
                e(f"latitude {p.lat} fora do intervalo [-90, 90]", p)
            if not -180 <= p.lon <= 180:
                e(f"longitude {p.lon} fora do intervalo [-180, 180]", p)
        if len(pts) > 1 and (pts[0].lat, pts[0].lon) == (pts[-1].lat, pts[-1].lon):
            avisos.append(f"linha {pts[-1].linha}: o último ponto repete o primeiro; o polígono já fecha sozinho, ponto ignorado")
            pts = pts[:-1]
        if len(pts) < 3:
            e(f"a área precisa de pelo menos 3 vértices (encontrados {len(pts)})", a)
        else:
            poligono = [(p.lat, p.lon) for p in pts]
            n = len(poligono)
            for i in range(n):
                if poligono[i] == poligono[(i + 1) % n]:
                    e(f"vértices consecutivos repetidos {poligono[i]}", pts[i])
            cruzou = False
            for i in range(n):
                for j in range(i + 1, n):
                    if j == i + 1 or (i == 0 and j == n - 1):
                        continue
                    if _segmentos_se_cruzam(poligono[i], poligono[(i + 1) % n], poligono[j], poligono[(j + 1) % n]):
                        e(f"a borda entre os vértices {i + 1}-{(i + 1) % n + 1} cruza a borda {j + 1}-{(j + 1) % n + 1} (polígono auto-intersectante)", a)
                        cruzou = True
                        break
                if cruzou:
                    break
            # polígono em "gravata" tem área assinada 0; por isso o cruzamento é checado ANTES
            if not cruzou and abs(_area_assinada(poligono)) < 1e-12:
                e("os vértices são colineares: a área é nula", a)

    rodadas = 0
    if deses:
        d = deses[0]
        if isinstance(d.rodadas, float):
            e(f"o número de rodadas deve ser inteiro (encontrado {d.rodadas})", d)
        elif d.rodadas < 1:
            e(f"o número de rodadas deve ser >= 1 (encontrado {d.rodadas})", d)
        else:
            rodadas = int(d.rodadas)

    tolerancia = 0.0
    if tols:
        if tols[0].metros < 0:
            e("a tolerância não pode ser negativa", tols[0])
        else:
            tolerancia = float(tols[0].metros)

    if erros:
        return None, erros, avisos
    return Modelo(frota.nome, poligono, rodadas, tolerancia), erros, avisos


# ================================================================ 4. geracao
_TEMPLATE = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ==========================================================================
# GERADO AUTOMATICAMENTE por gyu.py a partir de: __ORIGEM__
# NAO EDITE este arquivo: altere o .gyu e transpile novamente.
#
# Regras (definidas pelo PO no .gyu):
#   - Area permitida: poligono de __NVERT__ vertices (lat, lon)
#   - Patinete desativado apos __RODADAS__ rodada(s) de captura sem movimentacao
#   - Tolerancia de movimento: __TOLERANCIA__ metro(s)
# ==========================================================================
import argparse
import csv
import json
import math
import sys
from collections import OrderedDict
from datetime import datetime

NOME_FROTA = __NOME__
POLIGONO = __POLIGONO__  # lista de (lat, lon)
RODADAS_PARA_DESATIVAR = __RODADAS__
TOLERANCIA_M = __TOLERANCIA__
COLUNAS = ("id_patinete", "lat", "lon", "dh")
EPS = 1e-12


def distancia_m(lat1, lon1, lat2, lon2):
    if lat1 == lat2 and lon1 == lon2:
        return 0.0
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def _no_segmento(px, py, ax, ay, bx, by):
    cruz = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if abs(cruz) > EPS:
        return False
    return (min(ax, bx) - EPS <= px <= max(ax, bx) + EPS
            and min(ay, by) - EPS <= py <= max(ay, by) + EPS)


def dentro_da_area(lat, lon):
    """Ray casting. Ponto exatamente na borda ou no vertice conta como DENTRO."""
    x, y = lon, lat
    n, dentro = len(POLIGONO), False
    for i in range(n):
        ay, ax = POLIGONO[i]
        by, bx = POLIGONO[(i + 1) % n]
        if _no_segmento(x, y, ax, ay, bx, by):
            return True
        if (ay > y) != (by > y):
            if x < ax + (y - ay) * (bx - ax) / (by - ay):
                dentro = not dentro
    return dentro


def _abrir_texto(caminho):
    with open(caminho, "rb") as f:
        bruto = f.read()
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("latin-1")


def ler_capturas(caminho):
    """Le o CSV do gerar.py (cabecalho 'id_patinete, lat, lon, dh', com espacos)."""
    linhas = list(csv.reader(_abrir_texto(caminho).splitlines(), skipinitialspace=True))
    cab = next((l for l in linhas if any(c.strip() for c in l)), None)
    if cab is None:
        raise ValueError("arquivo vazio")
    nomes = [c.strip().lower() for c in cab]
    faltando = [c for c in COLUNAS if c not in nomes]
    if faltando:
        raise ValueError("colunas ausentes no CSV: " + ", ".join(faltando))
    idx = {c: nomes.index(c) for c in COLUNAS}
    capturas, invalidas = [], []
    for n, row in enumerate(linhas, start=1):
        if row is cab or not any(c.strip() for c in row):
            continue
        try:
            pid = row[idx["id_patinete"]].strip()
            lat = float(row[idx["lat"]])
            lon = float(row[idx["lon"]])
            dh = row[idx["dh"]].strip()
            if not pid or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("valor fora do intervalo ou id vazio")
            capturas.append({"patinete": pid, "lat": lat, "lon": lon, "dh": dh, "linha_csv": n})
        except (ValueError, IndexError) as exc:
            invalidas.append({"linha_csv": n, "motivo": str(exc)})
    return capturas, invalidas


def _ordenar_por_dh(caps):
    try:
        chaves = [datetime.fromisoformat(c["dh"]) for c in caps]
    except ValueError:
        return caps, False
    ordem = sorted(range(len(caps)), key=lambda i: chaves[i])  # estavel
    return [caps[i] for i in ordem], True


def _chave_id(pid):
    return (0, int(pid), pid) if pid.isdigit() else (1, 0, pid)


def validar(capturas, invalidas=()):
    por_patinete = OrderedDict()
    for c in capturas:
        por_patinete.setdefault(c["patinete"], []).append(c)

    violacoes, eventos, resumo, sem_dh = [], [], OrderedDict(), []
    for pid in sorted(por_patinete, key=_chave_id):
        caps, ordenado = _ordenar_por_dh(por_patinete[pid])
        if not ordenado:
            sem_dh.append(pid)
        r = {"capturas": len(caps), "fora_da_area": 0, "maior_sequencia_fora": 0,
             "maior_sequencia_parado": 0, "desativacoes": 0, "reativacoes": 0, "status_final": "ATIVO"}
        seq_fora = parados = 0
        desativado, anterior = False, None
        for rodada, c in enumerate(caps, start=1):
            if not dentro_da_area(c["lat"], c["lon"]):
                r["fora_da_area"] += 1
                seq_fora += 1
                r["maior_sequencia_fora"] = max(r["maior_sequencia_fora"], seq_fora)
                violacoes.append({"patinete": pid, "rodada": rodada, "linha_csv": c["linha_csv"],
                                  "dh": c["dh"], "lat": c["lat"], "lon": c["lon"]})
            else:
                seq_fora = 0
            if anterior is not None:
                moveu = distancia_m(anterior["lat"], anterior["lon"], c["lat"], c["lon"]) > TOLERANCIA_M
                if moveu:
                    if desativado:
                        desativado = False
                        r["reativacoes"] += 1
                        eventos.append({"tipo": "REATIVADO", "patinete": pid, "rodada": rodada,
                                        "dh": c["dh"], "lat": c["lat"], "lon": c["lon"]})
                    parados = 0
                else:
                    parados += 1
                    r["maior_sequencia_parado"] = max(r["maior_sequencia_parado"], parados)
                    if parados >= RODADAS_PARA_DESATIVAR and not desativado:
                        desativado = True
                        r["desativacoes"] += 1
                        eventos.append({"tipo": "DESATIVADO", "patinete": pid, "rodada": rodada,
                                        "dh": c["dh"], "lat": c["lat"], "lon": c["lon"]})
            anterior = c
        r["status_final"] = "DESATIVADO" if desativado else "ATIVO"
        resumo[pid] = r

    total_fora = len(violacoes)
    return {
        "frota": NOME_FROTA,
        "parametros": {"vertices": len(POLIGONO), "rodadas_para_desativar": RODADAS_PARA_DESATIVAR,
                       "tolerancia_m": TOLERANCIA_M},
        "total_capturas": len(capturas),
        "linhas_invalidas": list(invalidas),
        "patinetes_sem_ordenacao_por_dh": sem_dh,
        "total_fora_da_area": total_fora,
        "patinetes": resumo,
        "violacoes_area": violacoes,
        "eventos": eventos,
        "veredito": "REPROVADO" if total_fora else "APROVADO",
    }


def imprimir(rel, max_violacoes=15):
    p = rel["parametros"]
    print("=" * 78)
    print(f"VALIDACAO DE COORDENADAS - {rel['frota']}")
    print("=" * 78)
    print(f"Regras: area de {p['vertices']} vertices | desativa apos {p['rodadas_para_desativar']} "
          f"rodada(s) sem movimento | tolerancia {p['tolerancia_m']} m")
    print(f"Capturas lidas: {rel['total_capturas']} | linhas invalidas: {len(rel['linhas_invalidas'])}")
    if rel["patinetes_sem_ordenacao_por_dh"]:
        print("Aviso: 'dh' nao interpretavel em " + ", ".join(rel["patinetes_sem_ordenacao_por_dh"])
              + " (usada a ordem do arquivo)")
    print()
    print(f"{'Patinete':<10}{'Capturas':>9}{'Fora area':>11}{'Seq.fora':>10}{'Maior parada':>14}"
          f"{'Desativ.':>10}{'Reativ.':>9}  Status final")
    print("-" * 90)
    for pid, r in rel["patinetes"].items():
        print(f"{pid:<10}{r['capturas']:>9}{r['fora_da_area']:>11}{r['maior_sequencia_fora']:>10}"
              f"{r['maior_sequencia_parado']:>14}{r['desativacoes']:>10}{r['reativacoes']:>9}  {r['status_final']}")
    print()
    deslig = sum(r["desativacoes"] for r in rel["patinetes"].values())
    reativ = sum(r["reativacoes"] for r in rel["patinetes"].values())
    print(f"Desativacoes (informativo): {deslig} | Reativacoes: {reativ}")
    print(f"Capturas FORA da area: {rel['total_fora_da_area']}")
    for v in rel["violacoes_area"][:max_violacoes]:
        print(f"  - patinete {v['patinete']} rodada {v['rodada']} (linha {v['linha_csv']} do CSV) "
              f"{v['dh']}: ({v['lat']}, {v['lon']})")
    resto = rel["total_fora_da_area"] - max_violacoes
    if resto > 0:
        print(f"  ... e mais {resto} (veja o --json para a lista completa)")
    print()
    print("VEREDITO: " + rel["veredito"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validador gerado pelo gyu.py")
    ap.add_argument("csv", help="CSV de capturas (id_patinete, lat, lon, dh)")
    ap.add_argument("--json", help="grava o relatorio completo neste arquivo")
    ap.add_argument("--max-violacoes", type=int, default=15)
    args = ap.parse_args(argv)
    try:
        capturas, invalidas = ler_capturas(args.csv)
    except (OSError, ValueError) as exc:
        print(f"erro ao ler {args.csv}: {exc}", file=sys.stderr)
        return 2
    rel = validar(capturas, invalidas)
    imprimir(rel, args.max_violacoes)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rel, f, ensure_ascii=False, indent=2)
        print(f"Relatorio JSON: {args.json}")
    return 1 if rel["total_fora_da_area"] else 0


if __name__ == "__main__":
    sys.exit(main())
'''


def gerar_python(m: Modelo, origem: str) -> str:
    poligono = "[" + ", ".join(f"({lat!r}, {lon!r})" for lat, lon in m.poligono) + "]"
    return (_TEMPLATE.replace("__ORIGEM__", origem)
            .replace("__NVERT__", str(len(m.poligono)))
            .replace("__NOME__", repr(m.nome))
            .replace("__POLIGONO__", poligono)
            .replace("__RODADAS__", str(m.rodadas))
            .replace("__TOLERANCIA__", repr(m.tolerancia_m)))


# ==================================================================== pipeline
def compilar_fonte(texto: str, origem: str = "<memória>"):
    """Executa as 4 fases. Devolve (codigo_python, modelo, avisos) ou levanta FalhaCompilacao."""
    try:
        ast = Parser(tokenizar(texto)).parse()
    except ErroGyu as exc:
        raise FalhaCompilacao([exc])
    modelo, erros, avisos = analisar(ast)
    if erros:
        raise FalhaCompilacao(erros)
    return gerar_python(modelo, origem), modelo, avisos


def _slug(nome: str) -> str:
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "frota"


def _ler_gyu(caminho):
    try:
        with open(caminho, encoding="utf-8-sig") as f:
            return f.read()
    except OSError as exc:
        print(f"erro: não foi possível ler {caminho}: {exc}", file=sys.stderr)
        sys.exit(2)


def _compilar_ou_sair(caminho):
    texto = _ler_gyu(caminho)
    try:
        return compilar_fonte(texto, os.path.basename(caminho))
    except FalhaCompilacao as falha:
        for erro in falha.erros:
            print(f"{os.path.basename(caminho)}: {erro.formatar()}", file=sys.stderr)
        print(f"{len(falha.erros)} erro(s). Nada foi gerado.", file=sys.stderr)
        sys.exit(2)


def cmd_compilar(args):
    codigo, modelo, avisos = _compilar_ou_sair(args.arquivo)
    saida = args.saida or f"validador_{_slug(modelo.nome)}.py"
    with open(saida, "w", encoding="utf-8", newline="\n") as f:
        f.write(codigo)
    for a in avisos:
        print(f"aviso: {a}")
    print(f"Gerado: {saida}  ({len(modelo.poligono)} vértices, {modelo.rodadas} rodada(s), "
          f"tolerância {modelo.tolerancia_m} m)")
    print(f"Uso:    python {saida} output.csv")
    return 0


def cmd_validar(args):
    codigo, _, avisos = _compilar_ou_sair(args.arquivo)
    for a in avisos:
        print(f"aviso: {a}")
    ns = {"__name__": "gyu_gerado"}
    exec(compile(codigo, "<validador gerado>", "exec"), ns)
    argv = [args.csv, "--max-violacoes", str(args.max_violacoes)]
    if args.json:
        argv += ["--json", args.json]
    return ns["main"](argv)


def cmd_fases(args):
    texto = _ler_gyu(args.arquivo)
    try:
        tokens = tokenizar(texto)
        print("== 1. LÉXICA: tokens ==")
        for t in tokens:
            print(f"  {t.linha:>3}:{t.coluna:<3} {t.tipo:<7} {t.valor!r}")
        ast = Parser(tokens).parse()
    except ErroGyu as exc:
        print(f"{os.path.basename(args.arquivo)}: {exc.formatar()}", file=sys.stderr)
        return 2
    print("\n== 2. SINTÁTICA: AST ==")
    print(f"  Frota(nome={ast.nome!r})")
    for it in ast.itens:
        if isinstance(it, Area):
            print(f"    Area({len(it.pontos)} pontos)")
            for p in it.pontos:
                print(f"      Ponto(lat={p.lat}, lon={p.lon})")
        else:
            print(f"    {it}")
    modelo, erros, avisos = analisar(ast)
    print("\n== 3. SEMÂNTICA ==")
    for a in avisos:
        print(f"  aviso: {a}")
    if erros:
        for e in erros:
            print(f"  ERRO {e.formatar()}")
        return 2
    print(f"  OK: {modelo}")
    print("\n== 4. GERAÇÃO ==\n  use o comando 'compilar' para gravar o validador em Python.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gyu", description="Transpilador .gyu -> validador Python")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compilar", help="gera o validador em Python")
    c.add_argument("arquivo")
    c.add_argument("-o", "--saida")
    c.set_defaults(fn=cmd_compilar)
    v = sub.add_parser("validar", help="compila e já valida um CSV de capturas")
    v.add_argument("arquivo")
    v.add_argument("csv")
    v.add_argument("--json")
    v.add_argument("--max-violacoes", type=int, default=15)
    v.set_defaults(fn=cmd_validar)
    f = sub.add_parser("fases", help="mostra tokens, AST e modelo")
    f.add_argument("arquivo")
    f.set_defaults(fn=cmd_fases)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
