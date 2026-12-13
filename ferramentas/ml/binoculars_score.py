#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Calculo de M5 via Binoculars (Hans et al., 2024) e calibracao de tau/AUROC.
Usa par padrao Qwen/Qwen2.5-1.5B (observador) e Qwen/Qwen2.5-1.5B-Instruct (executor).
"""

import argparse
import gc
import json
import math
import sys
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModelForCausalLM, AutoTokenizer

DEFAULT_OBSERVADOR = "Qwen/Qwen2.5-1.5B"
DEFAULT_EXECUTOR = "Qwen/Qwen2.5-1.5B-Instruct"


def verificar_tokenizadores_compativeis(tok_obs, tok_exec) -> None:
    """Garante que observador e executor compartilham o mesmo tokenizador."""
    if tok_obs.vocab_size != tok_exec.vocab_size:
        raise ValueError(
            f"Tokenizadores incompativeis: vocab_size {tok_obs.vocab_size} vs {tok_exec.vocab_size}"
        )
    amostra = "O sistema respondeu em 3 segundos no servidor."
    ids_obs = tok_obs.encode(amostra, add_special_tokens=False)
    ids_exec = tok_exec.encode(amostra, add_special_tokens=False)
    if ids_obs != ids_exec:
        raise ValueError("Tokenizadores produzem IDs diferentes para o mesmo texto de teste.")


def carregar_modelos(observador_id: str, executor_id: str):
    """Carrega tokenizador e os dois modelos em GPU (float16) com fallback seguro para CPU."""
    tok_obs = AutoTokenizer.from_pretrained(observador_id)
    tok_exec = AutoTokenizer.from_pretrained(executor_id)
    verificar_tokenizadores_compativeis(tok_obs, tok_exec)

    if torch.cuda.is_available():
        device = torch.device("cuda")
        dtype = torch.float16
    else:
        device = torch.device("cpu")
        dtype = torch.float32

    try:
        obs = AutoModelForCausalLM.from_pretrained(observador_id, dtype=dtype).to(device).eval()
        exe = AutoModelForCausalLM.from_pretrained(executor_id, dtype=dtype).to(device).eval()
        return tok_obs, obs, exe, device
    except torch.cuda.OutOfMemoryError:
        sys.stderr.write("binoculars: VRAM insuficiente para ambos na GPU; usando CPU em float32.\n")
        gc.collect()
        torch.cuda.empty_cache()
        device = torch.device("cpu")
        obs = AutoModelForCausalLM.from_pretrained(observador_id, dtype=torch.float32).to(device).eval()
        exe = AutoModelForCausalLM.from_pretrained(executor_id, dtype=torch.float32).to(device).eval()
        return tok_obs, obs, exe, device


@torch.inference_mode()
def pontuar_texto(
    texto: str,
    tok,
    obs,
    exe,
    device: torch.device,
    max_length: int = 512,
    chunk_size: int = 64,
) -> float | None:
    """Calcula score Binoculars = ppl_obs / cross_entropy(exe, obs). Maior = mais humano."""
    if not texto or not texto.strip():
        return None

    enc = tok(
        texto,
        return_tensors="pt",
        truncation=True,
        max_length=max_length,
        add_special_tokens=True,
    )
    input_ids = enc["input_ids"].to(device)
    seq_len = input_ids.shape[1]
    if seq_len < 3:
        return None

    obs_logits = obs(input_ids=input_ids, use_cache=False).logits[0, :-1, :]
    exe_logits = exe(input_ids=input_ids, use_cache=False).logits[0, :-1, :]
    labels = input_ids[0, 1:]

    n_tokens = labels.shape[0]
    total_ce = 0.0
    total_xce = 0.0

    for start in range(0, n_tokens, chunk_size):
        end = min(start + chunk_size, n_tokens)
        o_chunk = obs_logits[start:end].float()
        e_chunk = exe_logits[start:end].float()
        y_chunk = labels[start:end]

        log_p_obs = F.log_softmax(o_chunk, dim=-1)
        p_exe = F.softmax(e_chunk, dim=-1)

        ce_chunk = F.nll_loss(log_p_obs, y_chunk, reduction="sum")
        xce_chunk = -(p_exe * log_p_obs).sum()

        total_ce += float(ce_chunk.item())
        total_xce += float(xce_chunk.item())

    del obs_logits, exe_logits
    if total_xce <= 0.0:
        return None

    ppl_obs = total_ce / n_tokens
    x_ce = total_xce / n_tokens
    score = ppl_obs / x_ce
    if math.isnan(score) or math.isinf(score):
        return None
    return round(score, 6)


def calcular_auroc(humanos: list[float], llms: list[float]) -> float:
    """Calcula AUROC exata via estatistica U de Mann-Whitney (humano = classe positiva)."""
    if not humanos or not llms:
        raise ValueError("Listas de scores humanos e LLM devem ser nao vazias.")
    wins = 0.0
    for h in humanos:
        for m in llms:
            if h > m:
                wins += 1.0
            elif h == m:
                wins += 0.5
    return wins / (len(humanos) * len(llms))


def percentil(valores: list[float], q: float) -> float:
    """Percentil linear (q entre 0 e 100)."""
    s = sorted(valores)
    if len(s) == 1:
        return s[0]
    pos = (q / 100.0) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def carregar_jsonl(caminho: Path) -> list[dict]:
    itens = []
    for num, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), start=1):
        t = linha.strip()
        if not t:
            continue
        try:
            itens.append(json.loads(t))
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"binoculars: erro JSONL em '{caminho}' linha {num}: {exc}\n")
            sys.exit(2)
    return itens


def cmd_score(args) -> None:
    tok, obs, exe, device = carregar_modelos(args.observador, args.executor)

    if args.texto is not None:
        sc = pontuar_texto(args.texto, tok, obs, exe, device, max_length=args.max_length)
        print(json.dumps({"binoculars": sc}, ensure_ascii=False))
        return

    entrada_path = Path(args.entrada)
    if not entrada_path.is_file():
        sys.stderr.write(f"binoculars: erro — arquivo '{entrada_path}' nao encontrado.\n")
        sys.exit(2)

    registros = carregar_jsonl(entrada_path)
    linhas_out = []
    for idx, reg in enumerate(registros, start=1):
        cid = reg.get("id", f"row-{idx}")
        txt = reg.get(args.campo, "")
        sc = pontuar_texto(txt, tok, obs, exe, device, max_length=args.max_length) if isinstance(txt, str) else None
        linhas_out.append(json.dumps({"id": cid, "binoculars": sc}, ensure_ascii=False))
        if idx % 15 == 0:
            sys.stderr.write(f"binoculars: pontuados {idx}/{len(registros)} textos...\n")

    saida_path = Path(args.saida)
    saida_path.parent.mkdir(parents=True, exist_ok=True)
    saida_path.write_text("\n".join(linhas_out) + ("\n" if linhas_out else ""), encoding="utf-8")


def cmd_calibrar(args) -> None:
    bench_path = Path(args.benchmark)
    if not bench_path.is_file():
        sys.stderr.write(f"binoculars: erro — benchmark '{bench_path}' nao encontrado.\n")
        sys.exit(2)

    casos = carregar_jsonl(bench_path)
    humanos_txt = [
        c["referencia_humana_pre2021"]
        for c in casos
        if isinstance(c.get("referencia_humana_pre2021"), str) and c["referencia_humana_pre2021"].strip()
    ]
    llm_txt = [
        c["entrada"]
        for c in casos
        if c.get("modo") == "cleanse" and isinstance(c.get("entrada"), str) and c["entrada"].strip()
    ]

    if not humanos_txt or not llm_txt:
        sys.stderr.write("binoculars: erro — benchmark precisa de referencias humanas e casos cleanse.\n")
        sys.exit(2)

    tok, obs, exe, device = carregar_modelos(args.observador, args.executor)

    scores_h = []
    for t in humanos_txt:
        sc = pontuar_texto(t, tok, obs, exe, device, max_length=args.max_length)
        if sc is not None:
            scores_h.append(sc)

    scores_m = []
    for t in llm_txt:
        sc = pontuar_texto(t, tok, obs, exe, device, max_length=args.max_length)
        if sc is not None:
            scores_m.append(sc)

    auroc = round(calcular_auroc(scores_h, scores_m), 4)
    tau = round(percentil(scores_h, 10.0), 6)

    relatorio = {
        "observador": args.observador,
        "executor": args.executor,
        "tau": tau,
        "auroc": auroc,
        "disponivel": auroc >= 0.80,
        "n_humanos": len(scores_h),
        "n_llm": len(scores_m),
        "media_humanos": round(sum(scores_h) / len(scores_h), 6),
        "media_llm": round(sum(scores_m) / len(scores_m), 6),
    }

    saida_path = Path(args.saida)
    saida_path.parent.mkdir(parents=True, exist_ok=True)
    saida_path.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Score e calibracao M5 (Binoculars)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_score = sub.add_parser("score", help="Pontua um texto ou JSONL")
    p_score.add_argument("--entrada", help="JSONL de entrada")
    p_score.add_argument("--campo", default="saida", help="Campo de texto no JSONL (default: saida)")
    p_score.add_argument("--saida", help="JSONL de saida")
    p_score.add_argument("--texto", help="Texto avulso para pontuar no stdout")
    p_score.add_argument("--observador", default=DEFAULT_OBSERVADOR)
    p_score.add_argument("--executor", default=DEFAULT_EXECUTOR)
    p_score.add_argument("--max-length", type=int, default=512)

    p_cal = sub.add_parser("calibrar", help="Calibra tau e AUROC no benchmark")
    p_cal.add_argument("--benchmark", required=True)
    p_cal.add_argument("--saida", default="resultados/calibracao_m5.json")
    p_cal.add_argument("--observador", default=DEFAULT_OBSERVADOR)
    p_cal.add_argument("--executor", default=DEFAULT_EXECUTOR)
    p_cal.add_argument("--max-length", type=int, default=512)

    args = parser.parse_args()
    if args.cmd == "score":
        if args.texto is None and not (args.entrada and args.saida):
            sys.stderr.write("binoculars: erro — informe --texto ou (--entrada e --saida).\n")
            sys.exit(2)
        cmd_score(args)
    else:
        cmd_calibrar(args)


if __name__ == "__main__":
    main()
