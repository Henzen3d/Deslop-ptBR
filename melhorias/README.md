# Melhorias Futuras: Arquitetura Inspirada no Panda-1 para o Deslop PT-BR

Este diretório documenta duas trilhas de evolução para o **Deslop PT-BR**, inspiradas no modelo [Panda-1](https://bambooed.ai/write) (`aicodeking2/panda-1`, adaptador LoRA sobre `Qwen4-35B-A3B`).

---

## O Que se Sabe do Panda-1 e o Que Ainda é Hipótese

Fatos publicados pelo autor em bambooed.ai:

1. Corpus-alvo humano pré-2021 com ~23.600 perguntas e respostas (StackExchange, comunidades *ask* do Reddit e *WritingPrompts*).
2. SFT puro obteve 28,6% de textos julgados humanos pelo Pangram em um conjunto pareado pequeno.
3. Treino por preferência (SMPO) recompensando a resposta humana contra os rascunhos do próprio modelo e de modelos anteriores chegou a 92,7% (*Think off*) e 95,8% (*Think on*) no Pangram 4.1, com limiar de 50% humano por resposta.

Hipóteses deste projeto, sem confirmação na fonte:

- Que o SMPO normalize a recompensa pelo comprimento da resposta. A Trilha 02 usa a perda SimPO do TRL por essa propriedade, sem alegar equivalência com o SMPO.
- O número exato de parâmetros ativos do `Qwen4-35B-A3B` (as fontes divergem entre ~3,3B e ~3,8B).
- Que o ganho medido em inglês se repita em PT-BR.

---

## As Duas Trilhas

### Trilha 01: [`01-skill-contrastiva-pre-2021/PLANO.md`](01-skill-contrastiva-pre-2021/PLANO.md)
- Sem treino de pesos. Entrega o benchmark compartilhado, a ferramenta de avaliação, a métrica de cadência (se aprovada na calibração) e o `--perfil` no [`cleanse_ptbr.py`](../scripts/cleanse_ptbr.py).
- Custo: zero de infraestrutura. Prazo estimado: 2 a 4 dias.
- Teto: melhora a leitura humana. Não altera a assinatura estatística dos modelos comerciais.

### Trilha 02: [`02-modelo-pequeno-cpu-lora-smpo/PLANO.md`](02-modelo-pequeno-cpu-lora-smpo/PLANO.md)
- Modelo denso de 4B a 8B treinado com CPO-SimPO em estágio único (LoRA), exportado em GGUF para CPU e plugado como `--rival local`.
- Custo estimado: US\$ 0 na Fase 0; US\$ 15 a US\$ 60 nas fases de dados e treino (GPU alugada mais API para gerar entradas).
- Justificativa: mudar a assinatura estatística da saída e operar offline. Sem a métrica M5 disponível, a Trilha 02 não tem como provar ganho e não deve começar.

---

## Métricas do Benchmark (Definição Única)

Todas as métricas são calculadas por `ferramentas/avaliar_benchmark.py` sobre `tests/fixtures/benchmark_humanizacao.jsonl`. Schema, regras de normalização e comandos estão no Plano 01, Fase 1.

| ID | Métrica | Definição operacional |
|---|---|---|
| M1 | Aprovação lexical em 1ª passagem | % de saídas com `score == 0` em `analyze_text(saida, is_markdown=True)`, sem reexecutar o loop |
| M2 | Retenção factual | % de casos com 100% dos `fatos_obrigatorios` presentes e zero números novos |
| M3 | Cadência | Mediana de `cv` nos casos com perfil fora da lista de isenção. Só existe se a métrica passar na calibração (Plano 01, Fase 2) |
| M4 | Preferência cega (ABX) | % dos 30 pares marcados `abx: true` em que o avaliador escolhe a versão candidata |
| M5 | Taxa humana estatística | % de saídas com score Binoculars `>= τ`. Disponível apenas se a calibração der AUROC `>= 0.80` |
| M6 | Velocidade em CPU | tokens/s de geração medidos com `llama-bench -p 512 -n 128` no hardware-alvo |
| M7 | Memória | Pico de RAM do processo durante o benchmark |

Com 60 casos, o intervalo de confiança de 95% de uma proporção fica perto de ±12 pontos percentuais. Por isso nenhum portão aceita diferença menor que 15 pp em M1 ou M5.

---

## Portões de Decisão

```text
[Passo 1] Trilha 01 completa (Fases 1 a 6)
          Saída: resultados/trilha01.json com M1..M5 para v1.1.0 e v1.2.0
                 resultados/calibracao_m5.json com τ e AUROC
          │
          ▼
[Portão 1]
  Se M2(v1.2.0) < 100%            -> corrigir prompts da Trilha 01. Não seguir.
  Se M5 indisponível (AUROC < 0.80)
     e não houver requisito offline -> ENCERRAR. Trilha 02 sem critério de sucesso.
  Se M1 >= 90%, M4 >= 70% (21 de 30) e não houver requisito offline
     e M5(v1.2.0) >= 60%            -> ENCERRAR na Trilha 01.
  Caso contrário                    -> Trilha 02, Fase 0.
          │
          ▼
[Passo 2] Trilha 02, Fase 0 (sem custo): candidatos GGUF prontos na CPU
          Saída: resultados/fase0.json
          │
          ▼
[Portão 2] Usar GGUF pronto e pular o treino se algum candidato tiver, ao mesmo tempo:
  M6 >= 12 tokens/s, M7 <= 4,5 GB (ou <= 8 GB se aceitar 8B),
  M1 >= 80%, M2 = 100% e M5 >= M5(v1.2.0) + 15 pp
  -> ir direto para a Fase 6 da Trilha 02 (integração).
  Caso contrário -> Fases 1 a 6 da Trilha 02.
```

"Requisito offline" é uma decisão do mantenedor registrada em `resultados/requisitos.json` (`{"offline": true|false, "motivo": "..."}`) antes do Portão 1, para que o portão não dependa de julgamento posterior.

---

## Regras de Convivência com o CI (`deslop-gate.yml`)

- Documentos em `melhorias/` e `references/` devem tirar **0/100** em `python scripts/detector_ptbr.py <arquivo> --markdown --fail-if-slop`.
- Exemplos propositais de texto ruim ficam em `.jsonl` dentro de `tests/fixtures/` ou em blocos cercados de três crases, que `markdown_prose()` descarta. Nunca aninhe blocos de três crases: o regex do detector pareia cercas em sequência e expõe o conteúdo interno como prosa. Para mostrar um modelo que contém blocos, use cerca externa com `~~~`.
- `scripts/` e `tests/` continuam só com biblioteca padrão (o CI usa Python 3.11 sem `pip install`). Código com `torch`, `transformers`, `trl` ou `vllm` fica em `treino/` e `ferramentas/ml/`, cada um com `requirements.txt` próprio e fora de `tests/`.
