#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Avaliador de Benchmark para Humanizacao PT-BR (Deslop PT-BR)
Calcula M1 a M5 sobre tests/fixtures/benchmark_humanizacao.jsonl e gera/apura planilhas ABX.
Apenas biblioteca padrao do Python.
"""

import argparse
import csv
import json
import random
import re
import statistics
import sys
import unicodedata
from pathlib import Path

# Adiciona scripts/ ao path para reutilizar o detector oficial
ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detector_ptbr  # noqa: E402

ISENTOS_CADENCIA = {"portugues_simplificado", "resumo_status", "enxuto"}


def normalizar(s: str) -> str:
    """NFC, minusculas, espacos colapsados, separador de milhar removido entre digitos."""
    s = unicodedata.normalize("NFC", s).lower()
    s = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def numeros(s: str) -> set[str]:
    """Extrai conjunto de numeros (inteiros ou decimais com virgula) apos normalizacao."""
    return set(re.findall(r"\d+(?:,\d+)?", normalizar(s)))


def verificar_fatos(
    entrada: str,
    saida: str,
    fatos_obrigatorios: list[str],
    numeros_extras_permitidos: list | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Verifica presenca de fatos obrigatorios e ausencia de numeros novos."""
    norm_saida = normalizar(saida)
    fatos_ausentes = [
        fato for fato in fatos_obrigatorios if normalizar(str(fato)) not in norm_saida
    ]

    permitidos = numeros(entrada)
    if numeros_extras_permitidos:
        extras_str = " ".join(str(x) for x in numeros_extras_permitidos)
        permitidos = permitidos | numeros(extras_str)

    numeros_novos = sorted(numeros(saida) - permitidos)
    fatos_ok = (not fatos_ausentes) and (not numeros_novos)
    return fatos_ok, fatos_ausentes, numeros_novos


def carregar_jsonl(caminho: Path, descricao: str = "arquivo") -> list[dict]:
    """Carrega um arquivo JSONL, saindo com codigo 2 e numero da linha em caso de erro."""
    if not caminho.is_file():
        sys.stderr.write(f"avaliar_benchmark: erro — {descricao} '{caminho}' nao encontrado.\n")
        sys.exit(2)

    registros = []
    try:
        conteudo = caminho.read_text(encoding="utf-8")
    except Exception as exc:
        sys.stderr.write(f"avaliar_benchmark: erro ao ler '{caminho}': {exc}\n")
        sys.exit(2)

    for num_linha, linha in enumerate(conteudo.splitlines(), start=1):
        trecho = linha.strip()
        if not trecho:
            continue
        try:
            obj = json.loads(trecho)
        except json.JSONDecodeError as exc:
            sys.stderr.write(
                f"avaliar_benchmark: erro — JSONL malformado em '{caminho}' linha {num_linha}: {exc}\n"
            )
            sys.exit(2)
        if not isinstance(obj, dict):
            sys.stderr.write(
                f"avaliar_benchmark: erro — linha {num_linha} de '{caminho}' nao e um objeto JSON.\n"
            )
            sys.exit(2)
        registros.append(obj)
    return registros


def carregar_json(caminho: Path, descricao: str = "arquivo JSON") -> dict:
    """Carrega um arquivo JSON simples, saindo com codigo 2 se ausente ou invalido."""
    if not caminho.is_file():
        sys.stderr.write(f"avaliar_benchmark: erro — {descricao} '{caminho}' nao encontrado.\n")
        sys.exit(2)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.stderr.write(
            f"avaliar_benchmark: erro — JSON malformado em '{caminho}' linha {exc.lineno}: {exc.msg}\n"
        )
        sys.exit(2)
    except Exception as exc:
        sys.stderr.write(f"avaliar_benchmark: erro ao ler '{caminho}': {exc}\n")
        sys.exit(2)
    if not isinstance(dados, dict):
        sys.stderr.write(f"avaliar_benchmark: erro — '{caminho}' nao contem um objeto JSON.\n")
        sys.exit(2)
    return dados


def gerar_abx(
    benchmark_path: Path,
    a_path: Path,
    b_path: Path,
    semente: int,
    planilha_path: Path,
    chave_path: Path,
) -> None:
    """Gera planilha ABX cega e arquivo de chave separado para os casos abx=True."""
    casos = carregar_jsonl(benchmark_path, "benchmark")
    saidas_a = {r["id"]: r.get("saida", "") for r in carregar_jsonl(a_path, "saidas A") if "id" in r}
    saidas_b = {r["id"]: r.get("saida", "") for r in carregar_jsonl(b_path, "saidas B") if "id" in r}

    rng = random.Random(semente)
    linhas_csv = []
    pares_chave = {}

    for caso in casos:
        if not caso.get("abx"):
            continue
        cid = caso["id"]
        txt_a = saidas_a.get(cid, "")
        txt_b = saidas_b.get(cid, "")
        if rng.random() < 0.5:
            texto_1, texto_2 = txt_a, txt_b
            mapa = {"1": "a", "2": "b"}
        else:
            texto_1, texto_2 = txt_b, txt_a
            mapa = {"1": "b", "2": "a"}
        linhas_csv.append({"id": cid, "texto_1": texto_1, "texto_2": texto_2, "escolha": ""})
        pares_chave[cid] = mapa

    planilha_path.parent.mkdir(parents=True, exist_ok=True)
    with planilha_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["id", "texto_1", "texto_2", "escolha"])
        writer.writeheader()
        writer.writerows(linhas_csv)

    chave_obj = {
        "semente": semente,
        "rotulo_a": a_path.stem,
        "rotulo_b": b_path.stem,
        "n_pares": len(linhas_csv),
        "pares": pares_chave,
    }
    chave_path.parent.mkdir(parents=True, exist_ok=True)
    chave_path.write_text(json.dumps(chave_obj, ensure_ascii=False, indent=2), encoding="utf-8")


def calcular_m4(abx_path: Path, chave_path: Path, rotulo: str) -> float | None:
    """Calcula M4 (%) a partir da planilha preenchida e da chave separada."""
    if not abx_path.is_file():
        sys.stderr.write(f"avaliar_benchmark: erro — planilha ABX '{abx_path}' nao encontrada.\n")
        sys.exit(2)
    chave = carregar_json(chave_path, "chave ABX")
    pares = chave.get("pares", {})
    rotulo_a = chave.get("rotulo_a")
    rotulo_b = chave.get("rotulo_b")

    if rotulo == rotulo_a:
        alvo = "a"
    elif rotulo == rotulo_b:
        alvo = "b"
    else:
        alvo = "b"

    with abx_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        linhas = list(reader)

    if not linhas:
        return None

    votos_alvo = 0
    total = 0
    for row in linhas:
        cid = (row.get("id") or "").strip()
        escolha = (row.get("escolha") or "").strip()
        if escolha not in ("1", "2"):
            sys.stderr.write(
                f"avaliar_benchmark: aviso — escolha ABX pendente ou invalida no caso '{cid}'; M4 = null.\n"
            )
            return None
        mapa = pares.get(cid)
        if not mapa:
            sys.stderr.write(f"avaliar_benchmark: aviso — id '{cid}' ausente na chave ABX.\n")
            return None
        total += 1
        if mapa.get(escolha) == alvo:
            votos_alvo += 1

    if total == 0:
        return None
    return round(100.0 * votos_alvo / total, 2)


def avaliar(
    benchmark_path: Path,
    saidas_path: Path,
    rotulo: str,
    binoculars_path: Path | None = None,
    calibracao_m5_path: Path | None = None,
    calibracao_cadencia_path: Path | None = None,
    abx_path: Path | None = None,
    abx_chave_path: Path | None = None,
) -> dict:
    """Executa a avaliacao completa do benchmark e retorna o dicionario de metricas."""
    casos = carregar_jsonl(benchmark_path, "benchmark")
    registros_saidas = carregar_jsonl(saidas_path, "arquivo de saidas")
    mapa_saidas = {}
    for reg in registros_saidas:
        if "id" not in reg:
            sys.stderr.write("avaliar_benchmark: erro — registro em saidas sem campo 'id'.\n")
            sys.exit(2)
        mapa_saidas[reg["id"]] = reg.get("saida")

    mapa_bino = {}
    if binoculars_path is not None:
        for reg in carregar_jsonl(binoculars_path, "arquivo Binoculars"):
            if "id" in reg:
                mapa_bino[reg["id"]] = reg.get("binoculars")

    tau = None
    m5_disponivel = False
    if binoculars_path is not None and calibracao_m5_path is not None:
        cal_m5 = carregar_json(calibracao_m5_path, "calibracao M5")
        auroc_m5 = cal_m5.get("auroc")
        if auroc_m5 is not None and float(auroc_m5) >= 0.80 and cal_m5.get("tau") is not None:
            tau = float(cal_m5["tau"])
            m5_disponivel = True

    analyze_cadence_fn = getattr(detector_ptbr, "analyze_cadence", None)
    cadencia_habilitada = callable(analyze_cadence_fn)
    if cadencia_habilitada and calibracao_cadencia_path is not None:
        cal_cad = carregar_json(calibracao_cadencia_path, "calibracao de cadencia")
        auroc_cad = cal_cad.get("auroc")
        if auroc_cad is None or float(auroc_cad) < 0.70:
            cadencia_habilitada = False

    n = len(casos)
    m1_ok = 0
    m2_ok = 0
    m5_ok = 0
    cvs_validos = []
    por_caso = []

    for caso in casos:
        cid = caso["id"]
        perfil = caso.get("perfil", "")
        entrada = caso.get("entrada", "")
        fatos_obrig = caso.get("fatos_obrigatorios", [])
        extras = caso.get("numeros_extras_permitidos", [])

        presente = cid in mapa_saidas and isinstance(mapa_saidas[cid], str) and bool(mapa_saidas[cid].strip())
        bino_val = mapa_bino.get(cid) if binoculars_path is not None else None

        if not presente:
            por_caso.append({
                "id": cid,
                "score": None,
                "fatos_ok": False,
                "numeros_novos": [],
                "cv": None,
                "binoculars": bino_val,
            })
            continue

        saida = mapa_saidas[cid]
        res_det = detector_ptbr.analyze_text(saida, is_markdown=True)
        score = res_det["score"]
        if score == 0:
            m1_ok += 1

        fatos_ok, _ausentes, numeros_novos = verificar_fatos(
            entrada, saida, fatos_obrig, extras
        )
        if fatos_ok:
            m2_ok += 1

        cv_val = None
        if cadencia_habilitada and perfil not in ISENTOS_CADENCIA:
            cad = analyze_cadence_fn(saida, is_markdown=True)
            if cad.get("aplicavel") and cad.get("cv") is not None:
                cv_val = cad["cv"]
                cvs_validos.append(cv_val)

        if m5_disponivel and bino_val is not None and float(bino_val) >= tau:
            m5_ok += 1

        por_caso.append({
            "id": cid,
            "score": score,
            "fatos_ok": fatos_ok,
            "numeros_novos": numeros_novos,
            "cv": cv_val,
            "binoculars": bino_val,
        })

    m1 = round(100.0 * m1_ok / n, 2) if n > 0 else None
    m2 = round(100.0 * m2_ok / n, 2) if n > 0 else None
    m3 = round(statistics.median(cvs_validos), 4) if (cadencia_habilitada and cvs_validos) else None
    m4 = calcular_m4(abx_path, abx_chave_path, rotulo) if (abx_path and abx_chave_path) else None
    m5 = round(100.0 * m5_ok / n, 2) if (m5_disponivel and n > 0) else None

    return {
        "rotulo": rotulo,
        "n": n,
        "M1": m1,
        "M2": m2,
        "M3": m3,
        "M4": m4,
        "M5": m5,
        "por_caso": por_caso,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Avaliador do benchmark Deslop PT-BR")
    parser.add_argument("--benchmark", required=True, help="Caminho para benchmark_humanizacao.jsonl")
    parser.add_argument("--gerar-abx", action="store_true", help="Gera planilha ABX cega e chave separada")
    parser.add_argument("--a", help="JSONL de saidas A (modo --gerar-abx)")
    parser.add_argument("--b", help="JSONL de saidas B (modo --gerar-abx)")
    parser.add_argument("--semente", type=int, default=42, help="Semente aleatoria do sorteio ABX")
    parser.add_argument("--planilha", help="CSV de saida da planilha ABX")
    parser.add_argument("--abx-chave", help="JSON da chave ABX")

    parser.add_argument("--saidas", help="JSONL de saidas a avaliar")
    parser.add_argument("--binoculars", help="JSONL de scores Binoculars")
    parser.add_argument("--calibracao-m5", help="JSON de calibracao M5 (tau e auroc)")
    parser.add_argument("--calibracao-cadencia", help="JSON de calibracao de cadencia (opcional)")
    parser.add_argument("--abx", help="CSV da planilha ABX preenchida")
    parser.add_argument("--rotulo", default="candidato", help="Rotulo da versao avaliada")
    parser.add_argument("--saida-json", help="Caminho do JSON de metricas de saida")

    args = parser.parse_args()

    if args.gerar_abx:
        if not (args.a and args.b and args.planilha and args.abx_chave):
            sys.stderr.write(
                "avaliar_benchmark: erro — --gerar-abx exige --a, --b, --planilha e --abx-chave.\n"
            )
            sys.exit(2)
        gerar_abx(
            Path(args.benchmark),
            Path(args.a),
            Path(args.b),
            args.semente,
            Path(args.planilha),
            Path(args.abx_chave),
        )
        sys.exit(0)

    if not args.saidas:
        sys.stderr.write("avaliar_benchmark: erro — informe --saidas ou use --gerar-abx.\n")
        sys.exit(2)

    if (args.abx and not args.abx_chave) or (args.abx_chave and not args.abx):
        sys.stderr.write("avaliar_benchmark: erro — --abx e --abx-chave devem ser usados juntos.\n")
        sys.exit(2)

    resultado = avaliar(
        benchmark_path=Path(args.benchmark),
        saidas_path=Path(args.saidas),
        rotulo=args.rotulo,
        binoculars_path=Path(args.binoculars) if args.binoculars else None,
        calibracao_m5_path=Path(args.calibracao_m5) if args.calibracao_m5 else None,
        calibracao_cadencia_path=Path(args.calibracao_cadencia) if args.calibracao_cadencia else None,
        abx_path=Path(args.abx) if args.abx else None,
        abx_chave_path=Path(args.abx_chave) if args.abx_chave else None,
    )

    texto_json = json.dumps(resultado, ensure_ascii=False, indent=2)
    if args.saida_json:
        out = Path(args.saida_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(texto_json, encoding="utf-8")
    else:
        print(texto_json)


if __name__ == "__main__":
    main()
