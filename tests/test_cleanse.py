#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Testes unitários para o script de purificação scripts/cleanse_ptbr.py
Valida a separação entre texto limpo (STDOUT) e notas de edição (STDERR),
e o carregamento do prompt mestre.
"""

import subprocess
import sys
import unittest
from pathlib import Path

# Adiciona scripts ao path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from cleanse_ptbr import (
    PERFIS,
    SENTINELA_NOTAS,
    carregar_bloco_perfil,
    carregar_prompt_mestre,
    montar_prompt,
    normalizar_perfil,
    separar_corpo_e_notas,
)


class TestCleansePTBR(unittest.TestCase):

    def test_prompt_mestre_loads_successfully(self):
        prompt = carregar_prompt_mestre()
        self.assertIn("Você é um editor sênior humano", prompt)
        self.assertIn("<<<DESLOP-PTBR-NOTAS>>>", prompt)
        self.assertIn("ETAPA 1 — Vocabulário", prompt)

    def test_sentinel_splitting_standard(self):
        resposta_modelo = (
            "Lançamos o novo painel de controle direto no navegador.\n"
            "Ele cruza os dados das faturas em dez segundos.\n"
            f"{SENTINELA_NOTAS}\n"
            "• Cortada a abertura genérica 'No cenário atual'.\n"
            "• Removido o gerundismo 'estaremos enviando'.\n"
        )
        corpo, notas = separar_corpo_e_notas(resposta_modelo)
        self.assertIn("Lançamos o novo painel", corpo)
        self.assertNotIn("Cortada a abertura", corpo)
        self.assertNotIn(SENTINELA_NOTAS, corpo)

        self.assertIn("Cortada a abertura genérica", notas)
        self.assertIn("Removido o gerundismo", notas)

    def test_sentinel_missing_fallback(self):
        resposta_sem_sentinela = (
            "Aqui está o texto perfeitamente reescrito sem nenhum sentinela incluído."
        )
        corpo, notas = separar_corpo_e_notas(resposta_sem_sentinela)
        self.assertEqual(corpo, resposta_sem_sentinela)
        self.assertEqual(notas, "")

    def test_montar_prompt_sem_bloco_formato_legado(self):
        prompt = "INSTRUCOES\nTEXTO A EDITAR:"
        rascunho = "Meu rascunho."
        self.assertEqual(montar_prompt(prompt, rascunho), f"{prompt}\n\n{rascunho}")
        self.assertEqual(montar_prompt(prompt, rascunho, None), f"{prompt}\n\n{rascunho}")

    def test_montar_prompt_insere_bloco_antes_de_texto_a_editar(self):
        prompt = "INSTRUCOES\nTEXTO A EDITAR:"
        rascunho = "Rascunho."
        bloco = "### cronica\nRegras: curtas."
        montado = montar_prompt(prompt, rascunho, bloco_perfil=bloco)
        pos_bloco = montado.index("### cronica")
        pos_marcador = montado.index("TEXTO A EDITAR:")
        pos_rascunho = montado.index("Rascunho.")
        self.assertLess(pos_bloco, pos_marcador)
        self.assertLess(pos_marcador, pos_rascunho)

    def test_normalizar_perfil_acentos_hifen_e_invalido(self):
        self.assertEqual(normalizar_perfil("crônica"), "cronica")
        self.assertEqual(normalizar_perfil("jurídico-esclarecido"), "juridico_esclarecido")
        self.assertEqual(normalizar_perfil("português_simplificado"), "portugues_simplificado")
        self.assertEqual(len(PERFIS), 13)
        with self.assertRaises(SystemExit) as ctx:
            normalizar_perfil("perfil_inexistente")
        self.assertEqual(ctx.exception.code, 2)

    def test_carregar_bloco_perfil_e_cli_apenas_prompt(self):
        for slug in ("cronica", "jornalistico", "corporativo_informal", "didatico", "rede_social", "juridico_esclarecido"):
            bloco = carregar_bloco_perfil(slug)
            self.assertIsNotNone(bloco, f"Bloco ausente para {slug}")
        self.assertIsNone(carregar_bloco_perfil("whatsapp"))

        script_path = Path(__file__).parent.parent / "scripts" / "cleanse_ptbr.py"
        r = subprocess.run(
            [sys.executable, str(script_path), "--perfil", "crônica", "--apenas-prompt"],
            input="Texto de teste.",
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(r.returncode, 0)
        self.assertLess(r.stdout.index("<!-- /perfil -->") if "<!-- /perfil -->" in r.stdout else r.stdout.index("### cronica"), r.stdout.index("TEXTO A EDITAR:"))
        self.assertLess(r.stdout.index("TEXTO A EDITAR:"), r.stdout.index("Texto de teste."))

        r_bad = subprocess.run(
            [sys.executable, str(script_path), "--perfil", "nao_existe", "--apenas-prompt"],
            input="Texto de teste.",
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(r_bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
