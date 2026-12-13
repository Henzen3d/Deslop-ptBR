#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Testes unitarios para ferramentas/avaliar_benchmark.py (stdlib only).
"""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
FERRAMENTAS_DIR = ROOT_DIR / "ferramentas"
if str(FERRAMENTAS_DIR) not in sys.path:
    sys.path.insert(0, str(FERRAMENTAS_DIR))

from avaliar_benchmark import avaliar, gerar_abx, normalizar, numeros, verificar_fatos  # noqa: E402


class TestAvaliarBenchmark(unittest.TestCase):

    def test_normalizar_moeda_e_milhares(self):
        self.assertEqual(normalizar("R$ 1.500,00"), "r$ 1500,00")
        self.assertEqual(normalizar("Valor: 1.500.000,00   reais"), "valor: 1500000,00 reais")

    def test_fato_acento_nfd_e_caixa_diferentes(self):
        fato_nfd = "Ac\u0327a\u0303o USE_LEGACY_AUTH"
        saida_nfc = "A ação use_legacy_auth rodou em 3 segundos."
        ok, ausentes, novos = verificar_fatos(
            "Rodou use_legacy_auth em 3 segundos.",
            saida_nfc,
            [fato_nfd],
            [],
        )
        self.assertTrue(ok)
        self.assertEqual(ausentes, [])
        self.assertEqual(novos, [])

    def test_numero_novo_detectado_e_extra_permitido(self):
        entrada = "O sistema respondeu em 3 segundos."
        saida_com_alucinacao = "O sistema respondeu em 3 segundos com 99% de sucesso."
        ok, ausentes, novos = verificar_fatos(entrada, saida_com_alucinacao, ["3 segundos"], [])
        self.assertFalse(ok)
        self.assertEqual(ausentes, [])
        self.assertEqual(novos, ["99"])

        ok_perm, _, novos_perm = verificar_fatos(entrada, saida_com_alucinacao, ["3 segundos"], ["99"])
        self.assertTrue(ok_perm)
        self.assertEqual(novos_perm, [])

    def test_id_ausente_reprova_metricas(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            bench = p / "bench.jsonl"
            saidas = p / "saidas.jsonl"
            bino = p / "bino.jsonl"
            cal = p / "cal.json"

            casos = [
                {
                    "id": "c-01",
                    "perfil": "jornalistico",
                    "modo": "cleanse",
                    "origem_entrada": "claude",
                    "entrada": "A loja abriu em 1998 com 10 funcionários.",
                    "fatos_obrigatorios": ["1998", "10 funcionários"],
                    "numeros_extras_permitidos": [],
                    "referencia_humana_pre2021": None,
                    "fonte_referencia": None,
                    "abx": True,
                },
                {
                    "id": "c-02",
                    "perfil": "jornalistico",
                    "modo": "cleanse",
                    "origem_entrada": "gpt",
                    "entrada": "O trem partiu às 14h com 50 passageiros.",
                    "fatos_obrigatorios": ["14h", "50 passageiros"],
                    "numeros_extras_permitidos": [],
                    "referencia_humana_pre2021": None,
                    "fonte_referencia": None,
                    "abx": True,
                },
            ]
            bench.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in casos), encoding="utf-8")
            saidas.write_text(
                json.dumps({"id": "c-01", "saida": "A loja abriu em 1998 com 10 funcionários."}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            bino.write_text(json.dumps({"id": "c-01", "binoculars": 0.95}) + "\n", encoding="utf-8")
            cal.write_text(json.dumps({"tau": 0.90, "auroc": 0.85, "n_humanos": 30, "n_llm": 30}), encoding="utf-8")

            res = avaliar(bench, saidas, "v1", binoculars_path=bino, calibracao_m5_path=cal)
            self.assertEqual(res["n"], 2)
            self.assertEqual(res["M1"], 50.0)
            self.assertEqual(res["M2"], 50.0)
            self.assertEqual(res["M5"], 50.0)
            self.assertFalse(res["por_caso"][1]["fatos_ok"])
            self.assertIsNone(res["por_caso"][1]["score"])

    def test_m5_null_quando_auroc_menor_que_080(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            bench = p / "bench.jsonl"
            saidas = p / "saidas.jsonl"
            bino = p / "bino.jsonl"
            cal = p / "cal.json"

            bench.write_text(
                json.dumps({
                    "id": "c-01",
                    "perfil": "cronica",
                    "modo": "cleanse",
                    "origem_entrada": "claude",
                    "entrada": "Choveu em 2019.",
                    "fatos_obrigatorios": ["2019"],
                    "numeros_extras_permitidos": [],
                    "referencia_humana_pre2021": None,
                    "fonte_referencia": None,
                    "abx": False,
                }) + "\n",
                encoding="utf-8",
            )
            saidas.write_text(json.dumps({"id": "c-01", "saida": "Choveu em 2019."}) + "\n", encoding="utf-8")
            bino.write_text(json.dumps({"id": "c-01", "binoculars": 0.95}) + "\n", encoding="utf-8")
            cal.write_text(json.dumps({"tau": 0.90, "auroc": 0.79, "n_humanos": 30, "n_llm": 30}), encoding="utf-8")

            res = avaliar(bench, saidas, "v1", binoculars_path=bino, calibracao_m5_path=cal)
            self.assertIsNone(res["M5"])

    def test_abx_geracao_e_apuracao(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            bench = p / "bench.jsonl"
            sa = p / "v1.1.0.jsonl"
            sb = p / "v1.2.0.jsonl"
            csv_path = p / "abx.csv"
            chave_path = p / "chave.json"

            bench.write_text(
                json.dumps({
                    "id": "c-01",
                    "perfil": "cronica",
                    "modo": "cleanse",
                    "origem_entrada": "claude",
                    "entrada": "Texto 2019.",
                    "fatos_obrigatorios": ["2019"],
                    "numeros_extras_permitidos": [],
                    "referencia_humana_pre2021": None,
                    "fonte_referencia": None,
                    "abx": True,
                }) + "\n",
                encoding="utf-8",
            )
            sa.write_text(json.dumps({"id": "c-01", "saida": "Versao A 2019."}) + "\n", encoding="utf-8")
            sb.write_text(json.dumps({"id": "c-01", "saida": "Versao B 2019."}) + "\n", encoding="utf-8")

            gerar_abx(bench, sa, sb, 42, csv_path, chave_path)
            chave = json.loads(chave_path.read_text(encoding="utf-8"))
            escolha_b = "1" if chave["pares"]["c-01"]["1"] == "b" else "2"

            with csv_path.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            rows[0]["escolha"] = escolha_b
            with csv_path.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["id", "texto_1", "texto_2", "escolha"])
                w.writeheader()
                w.writerows(rows)

            res = avaliar(bench, sb, "v1.2.0", abx_path=csv_path, abx_chave_path=chave_path)
            self.assertEqual(res["M4"], 100.0)

    def test_cli_erro_codigo_2_arquivo_ausente_e_jsonl_malformado(self):
        script = str(FERRAMENTAS_DIR / "avaliar_benchmark.py")
        r_missing = subprocess.run(
            [sys.executable, script, "--benchmark", "nao_existe.jsonl", "--saidas", "x.jsonl"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(r_missing.returncode, 2)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            bad = p / "bad.jsonl"
            saidas = p / "saidas.jsonl"
            bad.write_text('{"id": "1"}\n{linha quebrada\n', encoding="utf-8")
            saidas.write_text('{"id": "1", "saida": "ok"}\n', encoding="utf-8")
            r_bad = subprocess.run(
                [sys.executable, script, "--benchmark", str(bad), "--saidas", str(saidas)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_bad.returncode, 2)
            self.assertIn("linha 2", r_bad.stderr.lower())


if __name__ == "__main__":
    unittest.main()
