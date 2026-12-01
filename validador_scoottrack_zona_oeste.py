#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ==========================================================================
# GERADO AUTOMATICAMENTE por gyu.py a partir de: frota.gyu
# NAO EDITE este arquivo: altere o .gyu e transpile novamente.
#
# Regras (definidas pelo PO no .gyu):
#   - Area permitida: poligono de 4 vertices (lat, lon)
#   - Patinete desativado apos 5 rodada(s) de captura sem movimentacao
#   - Tolerancia de movimento: 0.0 metro(s)
# ==========================================================================
import argparse
import csv
import json
import math
import sys
from collections import OrderedDict
from datetime import datetime

NOME_FROTA = 'ScootTrack Zona Oeste'
POLIGONO = [(-23.54, -46.74), (-23.54, -46.66), (-23.64, -46.66), (-23.64, -46.74)]  # lista de (lat, lon)
RODADAS_PARA_DESATIVAR = 5
TOLERANCIA_M = 0.0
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
