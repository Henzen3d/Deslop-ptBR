# Plano 01: Skill Contrastiva Pré-2021, Benchmark Compartilhado e Roteamento por Perfil

## 1. Diagnóstico do Estado Atual do Repositório

1. **`cleanse_ptbr.txt` só tem regras negativas:** [`prompts/cleanse_ptbr.txt`](../../prompts/cleanse_ptbr.txt) (43 linhas) não mostra nenhum exemplo de prosa humana. [`references/05-exemplos-antes-depois.md`](../../references/05-exemplos-antes-depois.md) tem 4 casos, mas nunca é carregado por [`scripts/cleanse_ptbr.py`](../../scripts/cleanse_ptbr.py), e os lados "Depois" são reescritas sintéticas, não textos humanos pré-2021.
2. **Os perfis de voz não chegam ao purificador:** [`references/04-perfis-de-voz.md`](../../references/04-perfis-de-voz.md) define 13 perfis; `cleanse_ptbr.py` aceita apenas `arquivo`, `--escritor`, `--timeout` e `--apenas-prompt`.
3. **O prompt mestre termina em `TEXTO A EDITAR:`:** o script monta `f"{prompt_mestre}\n\n{rascunho}"`. Qualquer bloco novo anexado depois do prompt mestre cai dentro da área de texto a editar, e o modelo passa a reescrever o exemplo junto com o rascunho.
4. **O linter não mede ritmo:** `detector_ptbr.py` só aplica regex (`W1`–`W38`, `W15`, `W21`). A segmentação usada no `W15` (`(?<=[.!?])\s+`) quebra em abreviações, e `markdown_prose()` transforma títulos, listas e células em pseudo-sentenças `" . "`. Teste real feito no repositório: um trecho com 1 título, 3 itens de lista e 4 frases gerou 12 "sentenças", 4 delas vazias, com CV de 0,93.

---

## 2. Objetivo e Restrições

Ganhar naturalidade sem treinar pesos, com exemplos contrastivos pré-2021 por perfil, um benchmark reprodutível e uma métrica de cadência que só entra no projeto se provar que separa texto humano de texto de LLM.

Restrições:
- **Três Leis Editoriais** de [`SKILL.md`](../../SKILL.md).
- **`scripts/`, `tests/` e `ferramentas/avaliar_benchmark.py` só com biblioteca padrão.**
- **Compatibilidade:** sem as flags novas, `detector_ptbr.py` e `cleanse_ptbr.py` produzem saída idêntica à atual (mesmo JSON, mesmo código de saída, mesmo prompt montado). Os 19 testes atuais continuam passando sem edição.

---

## 3. Arquivos Novos e Alterados

| Caminho | Tipo | Conteúdo |
|---|---|---|
| `tests/fixtures/benchmark_humanizacao.jsonl` | novo | 60 casos (schema na Fase 1) |
| `ferramentas/avaliar_benchmark.py` | novo, stdlib | Calcula M1 a M5 e gera planilha ABX |
| `ferramentas/ml/binoculars_score.py` | novo, com `torch` | Calcula M5 e a calibração de τ |
| `ferramentas/ml/requirements.txt` | novo | `torch`, `transformers` |
| `tests/test_avaliar_benchmark.py` | novo, stdlib | Normalização, fatos, números novos |
| `references/06-exemplos-contrastivos-pre2021.md` | novo | Fonte única dos blocos por perfil |
| `scripts/detector_ptbr.py` | alterado | `prose_paragraphs`, `split_sentences`, `analyze_cadence`, flag `--cadencia` |
| `scripts/cleanse_ptbr.py` | alterado | `PERFIS`, `normalizar_perfil`, `carregar_bloco_perfil`, `montar_prompt`, flag `--perfil` |
| `prompts/cleanse_ptbr.txt` | alterado | 1 micro-par universal antes de `TEXTO A EDITAR:` |
| `SKILL.md`, `dist/standalone-prompt.md`, `integrations/*` | alterados | Referência ao arquivo 06 e ao `--perfil` |

Não haverá diretório `prompts/perfis/`. Manter 13 arquivos de perfil ao lado de `04-perfis-de-voz.md` e do arquivo 06 criaria três fontes para a mesma regra.

---

## 4. Fases de Execução

### Fase 1: Benchmark e Avaliador (pré-requisito de todo o resto)

**1.1 Schema de cada linha de `tests/fixtures/benchmark_humanizacao.jsonl`:**

```json
{
  "id": "corporativo_informal-03",
  "perfil": "corporativo_informal",
  "modo": "cleanse",
  "origem_entrada": "claude",
  "entrada": "texto completo a ser purificado (cleanse) ou instrução (write)",
  "fatos_obrigatorios": ["22h", "USE_LEGACY_AUTH", "3 segundos"],
  "numeros_extras_permitidos": [],
  "referencia_humana_pre2021": "texto humano ou null",
  "fonte_referencia": "URL, licença e data, ou null",
  "abx": true
}
```

Regras de composição:
- 60 casos: 10 para cada perfil em `cronica`, `jornalistico`, `corporativo_informal`, `didatico`, `rede_social`, `juridico_esclarecido`.
- Por perfil: 7 casos `cleanse` e 3 casos `write`.
- Nos casos `cleanse`, `entrada` é um rascunho real gerado por Claude, GPT ou Gemini a partir de uma lista de fatos (mínimo de 12 casos por família). Nunca use texto humano corrompido como entrada do benchmark: isso mediria só a capacidade de desfazer a corrupção.
- `origem_entrada` aceita `claude`, `gpt`, `gemini` ou `instrucao` (casos `write`).
- `referencia_humana_pre2021` preenchida em pelo menos 30 casos (necessária para calibrar τ).
- `abx: true` em exatamente 30 casos, 5 por perfil.
- Registre em `fonte_referencia` a URL ou identificador de cada texto humano. A Trilha 02 usa essa lista para excluir esses textos do corpus de treino.

**1.2 Regras de comparação factual (implementadas em `ferramentas/avaliar_benchmark.py`):**

```python
def normalizar(s: str) -> str:
    # NFC, minúsculas, espaços colapsados, separador de milhar removido entre dígitos
    s = unicodedata.normalize("NFC", s).lower()
    s = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s).strip()

def numeros(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:,\d+)?", normalizar(s)))
```

- Um fato está presente se `normalizar(fato)` é substring de `normalizar(saida)`.
- Número novo: elemento de `numeros(saida)` ausente de `numeros(entrada) | set(numeros_extras_permitidos)`.
- M2 conta o caso como aprovado só com todos os fatos presentes e nenhum número novo.

**1.3 Contrato da CLI do avaliador:**

```text
python ferramentas/avaliar_benchmark.py \
  --benchmark tests/fixtures/benchmark_humanizacao.jsonl \
  --saidas resultados/v1.2.0.jsonl \
  [--binoculars resultados/v1.2.0.binoculars.jsonl] \
  [--calibracao-m5 resultados/calibracao_m5.json] \
  [--abx resultados/abx_v1.1.0_vs_v1.2.0.csv --abx-chave resultados/abx_chave.json] \
  --rotulo v1.2.0 --saida-json resultados/v1.2.0.metricas.json

python ferramentas/avaliar_benchmark.py --gerar-abx \
  --benchmark tests/fixtures/benchmark_humanizacao.jsonl \
  --a resultados/v1.1.0.jsonl --b resultados/v1.2.0.jsonl --semente 42 \
  --planilha resultados/abx_v1.1.0_vs_v1.2.0.csv --abx-chave resultados/abx_chave.json
```

- Arquivo de saídas: uma linha por caso, `{"id": "...", "saida": "..."}`. IDs ausentes contam como reprovados em todas as métricas.
- Planilha ABX: colunas `id,texto_1,texto_2,escolha`. O avaliador humano preenche `escolha` com `1` ou `2`. A chave sorteada fica em arquivo separado para não contaminar a avaliação.
- JSON de saída: `{"rotulo", "n", "M1", "M2", "M3", "M4", "M5", "por_caso": [{"id", "score", "fatos_ok", "numeros_novos", "cv", "binoculars"}]}`. Métrica indisponível vale `null`.
- Códigos de saída: `0` em sucesso, `2` em arquivo ausente ou JSONL malformado (com número da linha no STDERR).

**1.4 M5 com Binoculars (`ferramentas/ml/binoculars_score.py`):**
- Par padrão: `Qwen/Qwen2.5-1.5B` (observador) e `Qwen/Qwen2.5-1.5B-Instruct` (executor). Pode trocar por par mais novo desde que os dois compartilhem o tokenizador.
- `score` em `<texto>` → JSONL `{"id", "binoculars"}`. Valor maior indica texto mais provável de ser humano.
- `calibrar` → lê o benchmark, pontua as `referencia_humana_pre2021` e as `entrada` dos casos `cleanse`, grava `resultados/calibracao_m5.json` com `{"tau": <percentil 10 dos humanos>, "auroc": ..., "n_humanos": ..., "n_llm": ...}`.
- Se `auroc < 0.80`, M5 fica `null` em todas as avaliações. A eficácia do Binoculars com modelos de 1,5B em PT-BR não está comprovada, e é essa calibração que decide.

**1.5 Testes:** `tests/test_avaliar_benchmark.py` cobre `normalizar("R$ 1.500,00") == "r$ 1500,00"`, fato com acento e caixa diferentes, número novo detectado, ID ausente reprovado.

### Fase 2: Métrica de Cadência com Calibração Obrigatória

**2.1 Assinaturas em `scripts/detector_ptbr.py`:**

```python
ABREVIACOES = {"sr", "sra", "srta", "dr", "dra", "prof", "profa", "art", "arts", "inc",
               "pág", "pag", "p", "pp", "ex", "etc", "nº", "n", "vol", "cap", "fig",
               "obs", "av", "ltda", "cia", "jan", "fev", "mar", "abr", "jun", "jul",
               "ago", "set", "out", "nov", "dez", "vs", "e.g", "i.e", "s.a"}

def prose_paragraphs(text: str, is_markdown: bool = False) -> list[str]: ...
def split_sentences(paragraph: str) -> list[str]: ...
def analyze_cadence(text: str, is_markdown: bool = False) -> dict: ...
```

- `prose_paragraphs` trabalha sobre o texto bruto, sem passar por `markdown_prose()`. Descarta cercas de código, front matter, linhas que começam com `#`, `-`, `*`, `+`, `\d+\.`, `>` ou `|`, e linhas só com HTML. Junta linhas consecutivas restantes em um parágrafo.
- `split_sentences`: protege abreviações de `ABREVIACOES` seguidas de ponto, números com `.` ou `,` entre dígitos e URLs/e-mails (sem incluir a pontuação final da frase). Divide em `(?<=[.!?…])["'”)\]]*\s+(?=[A-ZÀ-Ú0-9"“(])`. Conta palavras por espaço e descarta frases com menos de 3 palavras do cálculo.
- `analyze_cadence` retorna sempre as mesmas chaves:

```json
{"aplicavel": false, "n_sentencas": 0, "media": null, "desvio": null, "cv": null, "frase_curta_apos_longa": null}
```

- `aplicavel` só vira `true` com `n_sentencas >= 8`. Com 5 frases o CV oscila demais para servir de critério.

**2.2 Calibração (decide se a métrica existe):**
- Montar `resultados/calibracao_cadencia_corpus.jsonl` com pelo menos 200 parágrafos humanos pré-2021 e 200 respostas reais de LLM sobre temas equivalentes, fora do benchmark, cada um com `n_sentencas >= 8`.
- Calcular a AUROC do `cv` (humano como classe positiva). Gravar em `resultados/calibracao_cadencia.json`: `{"auroc", "cv_humano_p25", "cv_llm_p75", "n_humanos", "n_llm"}`.
- **AUROC `>= 0.70`:** manter a métrica, gravar `CV_HUMANO_P25` como constante no detector com comentário apontando para o JSON, e M3 passa a valer.
- **AUROC `< 0.70`:** reverter o código da Fase 2, M3 fica `null` e nenhum portão usa cadência.

**2.3 CLI:** uma única flag nova, `--cadencia`. Ela acrescenta a seção de cadência ao relatório e a chave `"cadencia"` ao JSON. Nunca altera `score`, `nivel` nem código de saída. Sem a flag, o JSON não ganha chave nova. Não haverá `--check-cadencia`.

**2.4 Isenções por perfil:** o detector não conhece perfil. A isenção de `portugues_simplificado`, `resumo_status` e `enxuto` é aplicada pelo `avaliar_benchmark.py` usando o campo `perfil` do benchmark.

**2.5 Testes em `tests/test_detector.py`:**

```text
Entrada (markdown):
## Resultado do sprint

- Corrigido o login
- Deploy feito

O Sr. Silva aprovou a mudança no art. 14 do contrato. Custou R$ 1.500,00 no total. Veja https://exemplo.com.br/a. Pronto.

Esperado:
prose_paragraphs -> 1 parágrafo
split_sentences  -> 4 frases, a primeira inteira: "O Sr. Silva aprovou a mudança no art. 14 do contrato."
analyze_cadence  -> aplicavel == False (2 frases com 3+ palavras)
```

Mais dois casos: 10 frases de 15 a 17 palavras (CV baixo) e 10 frases alternando 4 e 25 palavras (CV alto). Os 19 testes atuais não podem mudar.

### Fase 3: Curadoria dos Pares Contrastivos

- **12 pares iniciais**, 2 por perfil prioritário.
- **Lado humano:** textos do próprio mantenedor escritos antes de 2021 (fonte preferida, sem atrito com a licença MIT), ou textos `CC BY`/`CC BY-SA` com atribuição registrada. Jornalismo comercial fica de fora.
- **Lado ruim:** dê a lista de fatos do texto humano a Claude, GPT ou Gemini e peça um texto sobre o tema. Use corrupção direta do texto humano só quando a geração livre não produzir vícios suficientes.
- **Portões do par:** lado ruim com `score >= 30`; lado humano com `score == 0`. Se a Fase 2 aprovou a métrica, exigir também `cv >= CV_HUMANO_P25` no lado humano.
- **Formato no arquivo 06:** cada perfil fica entre marcadores, com no máximo 350 tokens por seção (3 a 5 regras resumidas de `04-perfis-de-voz.md` e 1 par).

~~~markdown
<!-- perfil: corporativo_informal -->
### corporativo_informal

Regras: frase curta com verbo de ação; termos tech sem tradução forçada; sem gerundismo.

Rascunho com vícios (não imitar):
```text
[versão gerada por LLM com os mesmos fatos]
```

Referência humana pré-2021 (imitar só o ritmo, nunca os fatos):
```text
[texto humano original]
```
Fonte: [autor, data, licença]
<!-- /perfil -->
~~~

### Fase 4: Integração no Prompt e no `cleanse_ptbr.py`

**4.1 `prompts/cleanse_ptbr.txt`:** inserir antes da linha `TEXTO A EDITAR:` um micro-par universal (40 a 60 palavras por lado) dentro de `<exemplo_apenas_ritmo>...</exemplo_apenas_ritmo>`, com a instrução: "Use o exemplo só como referência de ritmo. Não copie palavras nem fatos dele." As strings verificadas por `test_prompt_mestre_loads_successfully` continuam no arquivo.

**4.2 `scripts/cleanse_ptbr.py`:**

```python
PERFIS = ("cronica", "jornalistico", "academico", "corporativo_informal", "rede_social",
          "whatsapp", "juridico_esclarecido", "didatico", "portugues_simplificado",
          "assertivo", "enxuto", "resumo_status", "voz_neutra")

def normalizar_perfil(valor: str) -> str:
    """Remove acentos (NFKD), troca '-' por '_', minúsculas. Erro se não estiver em PERFIS."""

def carregar_bloco_perfil(slug: str) -> str | None:
    """Extrai o texto entre <!-- perfil: slug --> e <!-- /perfil --> do arquivo 06.
    Retorna None se o perfil ainda não tiver seção."""

def montar_prompt(prompt_mestre: str, rascunho: str, bloco_perfil: str | None = None) -> str:
    """Sem bloco: retorna exatamente f"{prompt_mestre}\n\n{rascunho}".
    Com bloco: insere o bloco antes da última ocorrência de 'TEXTO A EDITAR:'."""
```

- Flag `--perfil` aceita slug ASCII ou nome acentuado (`crônica`, `jurídico_esclarecido`), sempre convertido por `normalizar_perfil`.
- Perfil desconhecido: mensagem no STDERR listando `PERFIS` e saída com código `2`.
- Perfil válido sem seção no arquivo 06: aviso no STDERR e execução sem bloco.
- `--apenas-prompt` imprime o prompt já com o bloco.

**4.3 Testes em `tests/test_cleanse.py`:** `montar_prompt` sem bloco igual ao formato legado; bloco inserido antes de `TEXTO A EDITAR:`; `normalizar_perfil("crônica") == "cronica"`; perfil inválido gera `SystemExit` com código 2.

**4.4 Sincronização:** atualizar `SKILL.md` (Seções 5 e 6), `dist/standalone-prompt.md` e `integrations/*` com a referência ao arquivo 06 e ao `--perfil`.

### Fase 5: Guia de Amostragem por Plataforma

- **CLIs comerciais (`claude -p`, `codex exec`):** não expõem `min_p`. Modelos com raciocínio costumam fixar `temperature`. Aqui o ganho vem só do prompt e da troca de família.
- **APIs comerciais:** `temperature` entre 0,75 e 0,90 quando o modelo aceitar (a Anthropic exige `temperature=1.0` com *extended thinking* ligado). `frequency_penalty` no máximo 0,2: valores altos empurram o modelo para sinônimos rebuscados.
- **Ollama e `llama.cpp`:** `temperature 0.80`, `min_p 0.06` a `0.10`, `top_p 0.95`, `repeat_penalty 1.05`. No Ollama, o endpoint `/v1/chat/completions` ignora `min_p`; defina no `Modelfile` ou use `/api/chat` com `options`.

### Fase 6: Avaliação A/B

1. Gerar `resultados/v1.1.0.jsonl` (código atual) e `resultados/v1.2.0.jsonl` (com Fases 2 a 4) para os 60 casos, com a mesma família rival e o mesmo `--timeout`. Casos `write` usam o `modo_criacao` da Skill.
2. Rodar Binoculars nas duas saídas, gerar a planilha ABX e preencher.
3. Rodar o avaliador nos dois rótulos e consolidar em `resultados/trilha01.json`.
4. Aplicar o Portão 1 do [`README.md`](../README.md).

---

## 5. Critérios de Pronto

- Benchmark com 60 casos válidos no schema e `tests/test_avaliar_benchmark.py` passando.
- Calibração de cadência registrada com decisão explícita (métrica mantida ou revertida).
- Calibração M5 registrada (`auroc` e `tau`).
- `--perfil` funcionando com os 6 perfis prioritários presentes no arquivo 06.
- v1.2.0 contra v1.1.0: M2 = 100%, M1 sem queda, M4 `>= 70%`.
- `python -m unittest discover tests/ -v` verde e os arquivos novos de `references/` com 0/100 no detector.

---

## 6. Riscos e Mitigações

- **Vazamento do exemplo para a saída:** auditar no benchmark se termos do arquivo 06 aparecem em saídas onde não estavam na entrada. Qualquer ocorrência reprova a v1.2.0.
- **Seleção circular:** filtrar textos humanos com o próprio detector tende a guardar só o que o detector já considera humano. O benchmark registra quantos textos humanos foram descartados pelo filtro; acima de 30% de descarte, revisar as regras do detector antes de seguir.
- **Licença:** só textos do mantenedor, domínio público ou licenças CC compatíveis, com atribuição no próprio arquivo 06.

---

## 7. Checklist

- [x] Montar os 60 casos do benchmark com rascunhos reais de Claude, GPT e Gemini.
- [x] Implementar `ferramentas/avaliar_benchmark.py` e `tests/test_avaliar_benchmark.py`.
- [x] Implementar `ferramentas/ml/binoculars_score.py` e rodar `calibrar`.
- [x] Implementar `prose_paragraphs`, `split_sentences`, `analyze_cadence` e `--cadencia` com testes.
- [x] Rodar a calibração de cadência e decidir manter ou reverter.
- [x] Curar 12 pares e criar `references/06-exemplos-contrastivos-pre2021.md`.
- [x] Implementar `--perfil` e `montar_prompt` no `cleanse_ptbr.py` com testes.
- [x] Inserir o micro-par em `prompts/cleanse_ptbr.txt` antes de `TEXTO A EDITAR:`.
- [x] Sincronizar `SKILL.md`, `dist/standalone-prompt.md` e `integrations/*`.
- [x] Rodar a avaliação A/B e aplicar o Portão 1.
