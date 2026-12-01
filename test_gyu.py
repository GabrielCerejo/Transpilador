# -*- coding: utf-8 -*-
import json, os, subprocess, sys, tempfile, unittest
import gyu

AQUI = os.path.dirname(os.path.abspath(__file__))
QUADRADO = "(0, 0) (0, 10) (10, 10) (10, 0)"


def fonte(area=QUADRADO, rodadas="3", extra=""):
    pts = "\n".join(f"        {p}" for p in area.replace(") (", ")|(").split("|"))
    return f'frota "Teste" {{\n    area {{\n{pts}\n    }}\n    desativar_apos {rodadas} rodadas_sem_movimento\n{extra}\n}}\n'


def carregar(src):
    codigo, modelo, avisos = gyu.compilar_fonte(src)
    ns = {"__name__": "gerado"}
    exec(compile(codigo, "<gerado>", "exec"), ns)
    return ns, modelo, avisos


def csv_gerar_py(linhas):
    """Escreve CSV no mesmo formato do gerar.py (espacos depois das virgulas)."""
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
    f.write("id_patinete, lat, lon, dh\n")
    for i, (pid, lat, lon) in enumerate(linhas):
        f.write(f"{pid}, {lat}, {lon}, 2026-01-01 12:{i // 60:02d}:{i % 60:02d} \n")
    f.close()
    return f.name


def rodar(ns, linhas):
    caminho = csv_gerar_py(linhas)
    try:
        caps, inv = ns["ler_capturas"](caminho)
        return ns["validar"](caps, inv)
    finally:
        os.unlink(caminho)


class TestLexicoSintatico(unittest.TestCase):
    def test_tokens_e_comentarios(self):
        toks = gyu.tokenizar('frota "x" { # comentario\n }')
        self.assertEqual([t.tipo for t in toks], ["ID", "STR", "LBRACE", "RBRACE", "EOF"])
        self.assertEqual(toks[3].linha, 2)

    def test_numero_negativo_e_decimal(self):
        toks = gyu.tokenizar("(-23.5, -46.7)")
        self.assertEqual([t.valor for t in toks if t.tipo == "NUM"], ["-23.5", "-46.7"])

    def test_caractere_invalido(self):
        with self.assertRaises(gyu.ErroGyu) as cm:
            gyu.tokenizar("frota @")
        self.assertEqual(cm.exception.fase, "léxico")
        self.assertEqual((cm.exception.linha, cm.exception.coluna), (1, 7))

    def test_string_sem_fechar(self):
        with self.assertRaises(gyu.ErroGyu):
            gyu.tokenizar('frota "abc')

    def test_parse_ok(self):
        ast = gyu.Parser(gyu.tokenizar(fonte(extra="    tolerancia 2 metros"))).parse()
        self.assertEqual(ast.nome, "Teste")
        self.assertEqual(len(ast.itens), 3)

    def test_chave_nao_fechada(self):
        with self.assertRaises(gyu.ErroGyu) as cm:
            gyu.Parser(gyu.tokenizar('frota "x" { area { (0,0) }')).parse()
        self.assertIn("'}'", cm.exception.msg)

    def test_item_desconhecido(self):
        with self.assertRaises(gyu.ErroGyu) as cm:
            gyu.Parser(gyu.tokenizar('frota "x" { velocidade 3 }')).parse()
        self.assertEqual(cm.exception.fase, "sintático")

    def test_ponto_sem_virgula(self):
        with self.assertRaises(gyu.ErroGyu):
            gyu.Parser(gyu.tokenizar('frota "x" { area { (1 2) } }')).parse()


class TestSemantica(unittest.TestCase):
    def erros(self, src):
        with self.assertRaises(gyu.FalhaCompilacao) as cm:
            gyu.compilar_fonte(src)
        return [e.msg for e in cm.exception.erros]

    def test_menos_de_3_vertices(self):
        self.assertTrue(any("3 vértices" in m for m in self.erros(fonte("(0, 0) (1, 1)"))))

    def test_latitude_fora_do_intervalo(self):
        self.assertTrue(any("latitude" in m for m in self.erros(fonte("(95, 0) (0, 10) (10, 10)"))))

    def test_auto_intersecao(self):
        self.assertTrue(any("auto-intersectante" in m for m in self.erros(fonte("(0, 0) (10, 10) (0, 10) (10, 0)"))))

    def test_area_nula(self):
        self.assertTrue(any("colineares" in m for m in self.erros(fonte("(0, 0) (1, 1) (2, 2)"))))

    def test_rodadas_decimal_e_zero(self):
        self.assertTrue(any("inteiro" in m for m in self.erros(fonte(rodadas="2.5"))))
        self.assertTrue(any(">= 1" in m for m in self.erros(fonte(rodadas="0"))))

    def test_itens_ausentes_e_duplicados(self):
        msgs = self.erros('frota "x" { }')
        self.assertEqual(len(msgs), 2)
        dup = self.erros(fonte(extra="    desativar_apos 4 rodadas_sem_movimento"))
        self.assertTrue(any("mais de uma vez" in m for m in dup))

    def test_varios_erros_de_uma_vez(self):
        self.assertGreaterEqual(len(self.erros(fonte("(95, 0) (0, 200)", rodadas="0"))), 3)

    def test_fechamento_explicito_vira_aviso(self):
        _, modelo, avisos = gyu.compilar_fonte(fonte("(0, 0) (0, 10) (10, 10) (10, 0) (0, 0)"))
        self.assertEqual(len(modelo.poligono), 4)
        self.assertEqual(len(avisos), 1)

    def test_tolerancia_negativa(self):
        self.assertTrue(any("negativa" in m for m in self.erros(fonte(extra="    tolerancia -1 metros"))))


class TestValidadorGerado(unittest.TestCase):
    def setUp(self):
        self.ns, _, _ = carregar(fonte())

    def test_codigo_gerado_e_python_valido(self):
        codigo, _, _ = gyu.compilar_fonte(fonte())
        compile(codigo, "x", "exec")
        self.assertIn("GERADO AUTOMATICAMENTE", codigo)

    def test_dentro_fora_borda_vertice(self):
        d = self.ns["dentro_da_area"]
        self.assertTrue(d(5, 5))
        self.assertFalse(d(11, 5))
        self.assertFalse(d(5, -0.001))
        self.assertTrue(d(0, 5))      # na borda
        self.assertTrue(d(10, 10))    # no vertice

    def test_poligono_concavo(self):
        ns, _, _ = carregar(fonte("(0, 0) (0, 10) (10, 10) (10, 6) (5, 6) (5, 4) (10, 4) (10, 0)"))
        self.assertTrue(ns["dentro_da_area"](2, 5))
        self.assertFalse(ns["dentro_da_area"](8, 5))   # dentro da "reentrancia"

    def test_violacoes_de_area(self):
        rel = rodar(self.ns, [("1", 5, 5), ("1", 5, 6), ("1", 12, 6), ("1", 12, 7), ("2", 1, 1)])
        self.assertEqual(rel["total_fora_da_area"], 2)
        self.assertEqual(rel["patinetes"]["1"]["maior_sequencia_fora"], 2)
        self.assertEqual(rel["patinetes"]["2"]["fora_da_area"], 0)
        self.assertEqual(rel["veredito"], "REPROVADO")
        self.assertEqual(rel["violacoes_area"][0]["rodada"], 3)

    def test_aprovado(self):
        rel = rodar(self.ns, [("1", 5, 5), ("1", 5, 6)])
        self.assertEqual(rel["veredito"], "APROVADO")

    def test_desativacao_conta_rodadas_sem_movimento(self):
        # N=3: precisa de 3 rodadas SEM movimento seguidas = 4 capturas na mesma posicao
        tres = rodar(self.ns, [("1", 5, 5)] * 3)
        self.assertEqual(tres["patinetes"]["1"]["desativacoes"], 0)
        self.assertEqual(tres["patinetes"]["1"]["maior_sequencia_parado"], 2)
        quatro = rodar(self.ns, [("1", 5, 5)] * 4)
        self.assertEqual(quatro["patinetes"]["1"]["desativacoes"], 1)
        self.assertEqual(quatro["patinetes"]["1"]["status_final"], "DESATIVADO")
        self.assertEqual(quatro["eventos"][0]["rodada"], 4)

    def test_desativa_uma_vez_so_e_reativa(self):
        linhas = [("1", 5, 5)] * 7 + [("1", 5, 6)] + [("1", 5, 6)] * 2
        rel = rodar(self.ns, linhas)
        r = rel["patinetes"]["1"]
        self.assertEqual((r["desativacoes"], r["reativacoes"]), (1, 1))
        self.assertEqual([e["tipo"] for e in rel["eventos"]], ["DESATIVADO", "REATIVADO"])
        self.assertEqual(r["status_final"], "ATIVO")

    def test_movimento_zera_contagem(self):
        linhas = [("1", 5, 5)] * 3 + [("1", 5, 6)] + [("1", 5, 6)] * 2
        rel = rodar(self.ns, linhas)
        self.assertEqual(rel["patinetes"]["1"]["desativacoes"], 0)

    def test_tolerancia(self):
        cinco_m = 5 / 111195.0
        linhas = [("1", 5, 5)] + [("1", 5 + cinco_m * i, 5) for i in range(1, 5)]
        zero, _, _ = carregar(fonte())
        self.assertEqual(rodar(zero, linhas)["patinetes"]["1"]["desativacoes"], 0)
        # com tolerancia de 10 m, passos de ~5 m contam como parado
        tol, _, _ = carregar(fonte(extra="    tolerancia 10 metros"))
        self.assertEqual(rodar(tol, linhas)["patinetes"]["1"]["desativacoes"], 1)

    def test_pacientes_intercalados_sao_independentes(self):
        linhas = [("1", 5, 5), ("2", 1, 1), ("1", 5, 5), ("2", 1, 2), ("1", 5, 5), ("1", 5, 5)]
        rel = rodar(self.ns, linhas)
        self.assertEqual(rel["patinetes"]["1"]["desativacoes"], 1)
        self.assertEqual(rel["patinetes"]["2"]["desativacoes"], 0)

    def test_ordena_por_dh(self):
        caminho = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        caminho.write("id_patinete, lat, lon, dh\n1, 5, 7, 2026-01-01 12:01:00 \n1, 5, 5, 2026-01-01 12:00:00 \n"
                      "1, 5, 5, 2026-01-01 12:00:30 \n")
        caminho.close()
        caps, inv = self.ns["ler_capturas"](caminho.name)
        os.unlink(caminho.name)
        rel = self.ns["validar"](caps, inv)
        self.assertEqual(rel["patinetes"]["1"]["maior_sequencia_parado"], 1)  # 5,5 -> 5,5 ; depois move

    def test_linhas_invalidas_nao_derrubam(self):
        caminho = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        caminho.write("id_patinete, lat, lon, dh\n1, 5, 5, 2026-01-01 12:00:00\n1, abc, 5, x\n1, 99999, 5, y\n1, 5\n")
        caminho.close()
        caps, inv = self.ns["ler_capturas"](caminho.name)
        os.unlink(caminho.name)
        self.assertEqual(len(caps), 1)
        self.assertEqual(len(inv), 3)

    def test_coluna_ausente(self):
        caminho = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        caminho.write("id, latitude, lon\n1,2,3\n")
        caminho.close()
        with self.assertRaises(ValueError):
            self.ns["ler_capturas"](caminho.name)
        os.unlink(caminho.name)


class TestCLI(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(AQUI, "gyu.py"), *args],
                              capture_output=True, text=True, cwd=tempfile.gettempdir())

    def test_compilar_validar_e_codigos_de_saida(self):
        d = tempfile.mkdtemp()
        gyu_ok = os.path.join(d, "ok.gyu")
        with open(gyu_ok, "w", encoding="utf-8") as fh: fh.write(fonte())
        saida = os.path.join(d, "val.py")
        r = self.cli("compilar", gyu_ok, "-o", saida)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(saida))
        bom = csv_gerar_py([("1", 5, 5), ("1", 5, 6)])
        ruim = csv_gerar_py([("1", 5, 5), ("1", 50, 6)])
        self.assertEqual(subprocess.run([sys.executable, saida, bom], capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run([sys.executable, saida, ruim], capture_output=True).returncode, 1)
        r = self.cli("validar", gyu_ok, ruim, "--json", os.path.join(d, "rel.json"))
        self.assertEqual(r.returncode, 1)
        with open(os.path.join(d, "rel.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["veredito"], "REPROVADO")
        gyu_ruim = os.path.join(d, "ruim.gyu")
        with open(gyu_ruim, "w", encoding="utf-8") as fh: fh.write(fonte(rodadas="0"))
        r = self.cli("compilar", gyu_ruim)
        self.assertEqual(r.returncode, 2)
        self.assertIn("semântico", r.stderr)
        self.assertIn("linha", r.stderr)

    def test_exemplo_do_po_compila(self):
        r = self.cli("fases", os.path.join(AQUI, "frota.gyu"))
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
