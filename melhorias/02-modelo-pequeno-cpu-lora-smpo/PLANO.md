# Plano 02: Modelo Pequeno PT-BR na CPU (CPO-SimPO em Estágio Único + GGUF)

## 1. Objetivo e Decisões de Arquitetura

Treinar `deslop-mini-ptbr`, modelo compacto de purificação e escrita em PT-BR que roda na CPU via `llama.cpp` (`llama-server`) ou Ollama, e plugá-lo como `--rival local` na etapa `3. PURIFICAR` de [`scripts/cleanse_ptbr.py`](../../scripts/cleanse_ptbr.py).

Decisões:
1. **Preferência, não só SFT.** O Panda-1 relata 28,6% com SFT puro e 92,7% a 95,8% com treino por preferência contra os próprios rascunhos. Aqui a perda é SimPO (TRL `CPOTrainer`), com termo de NLL sobre o texto humano para segurar formato e gramática.
2. **Estágio único.** Os negativos vêm do próprio modelo instruct de partida, que é a política inicial do treino. Isso dispensa o SFT prévio, o checkpoint intermediário e a pergunta sobre qual adaptador continua no segundo estágio. O termo `cpo_alpha` cumpre o papel de disciplina de formato que o warmup SFT teria.
3. **Contrato de prosa pura, congelado.** O modelo recebe um prompt curto e fixo (Fase 1) e devolve só o texto final, sem `<think>` e sem `<<<DESLOP-PTBR-NOTAS>>>`. O mesmo arquivo de prompt é usado na geração do dataset, no treino e no `cleanse_ptbr.py`. As notas no STDERR saem do diff do `detector_ptbr.py`.
4. **Código nunca passa pelo modelo.** O `cleanse_ptbr.py` divide o documento em segmentos e envia apenas prosa. Não haverá placeholders: `__DESLOP_CODE_BLOCK_0__` vira negrito em Markdown e nunca apareceu no treino, então o modelo pode apagar ou duplicar o marcador.

---

## 2. Hardware-Alvo (estimativas a confirmar na Fase 0)

- **CPU com 8 a 16 GB de RAM:** denso 4B em `Q4_K_M` (~2,6 GB em disco, ~3,5 GB de RAM com contexto 4096).
- **CPU com 16 GB ou mais:** denso 7B a 8B em `Q4_K_M` (~4,8 GB em disco, ~6 GB de RAM).
- **CPU com 24 GB livres:** MoE da classe `Qwen4-35B-A3B` em `Q4_K_M` (~20 GB de RAM), só como referência de bancada.

---

## 3. Estrutura de Diretórios

```text
treino/
  requirements.txt          # transformers, trl, peft, datasets, vllm, datasketch, bitsandbytes
  contrato.json             # sha256 de prompts/local_*.txt usado no dataset e no treino
  dados/manifesto_fontes.csv
  01_coletar.py             # corpus humano -> dados/humano.jsonl
  02_gerar_entradas.py      # entradas sujas -> dados/entradas.jsonl
  03_gerar_rejected.py      # negativos on-policy -> dados/triplas.jsonl
  04_treinar.py             # CPO-SimPO com LoRA
  05_exportar.sh            # merge, GGUF, quantização, Modelfile
prompts/
  local_cleanse.txt
  local_write.txt
resultados/
  fase0.json
  treino_varredura.json
  trilha02.json
```

`treino/` não entra em `tests/` nem em `scripts/`. O CI continua só com biblioteca padrão.

---

## 4. Fases de Execução

### Fase 0: Baseline na CPU (sem custo)

1. Candidatos em GGUF `Q4_K_M`:
   - `aicodeking2/panda-1-nano`. Se o repositório tiver só `safetensors`, converter com `convert_hf_to_gguf.py`. Se for apenas adaptador LoRA, fazer merge no modelo base antes. Se nada disso couber na máquina, registrar `"indisponivel"` em `fase0.json` e seguir.
   - Um denso 4B instruct e um denso 8B instruct com bom PT-BR e licença permissiva, ambos com suporte oficial no `llama.cpp` na data da execução.
2. M6: `llama-bench -m <arquivo>.gguf -p 512 -n 128 -t <núcleos físicos>`, registrar a média de `tg128`.
3. M7: pico de RAM do `llama-server` durante o benchmark (Linux: `/usr/bin/time -v`, campo *Maximum resident set size*; Windows: `(Get-Process llama-server).PeakWorkingSet64`).
4. Gerar `resultados/fase0_<modelo>.jsonl` para os 60 casos usando `prompts/local_cleanse.txt` e `prompts/local_write.txt` (Fase 1), avaliar com `ferramentas/avaliar_benchmark.py` e consolidar em `resultados/fase0.json`.
5. Aplicar o Portão 2 do [`README.md`](../README.md). O modelo base do treino é o candidato denso com maior M2 e, em empate, maior M5.

### Fase 1: Contrato de Prompt Congelado

`prompts/local_cleanse.txt` (o `{perfil}` é preenchido pelo `cleanse_ptbr.py`; padrão `voz_neutra`):

```text
Reescreva o texto do usuário em português do Brasil com voz humana natural.
Mantenha todos os fatos, números, nomes, datas, links e termos técnicos.
Não acrescente informação que não esteja no texto.
Corte aberturas genéricas, frases vazias e fechamentos de efeito.
Se o texto já estiver natural, devolva com o mínimo de mudanças.
Perfil de voz: {perfil}.
Responda apenas com o texto reescrito.
```

`prompts/local_write.txt`:

```text
Escreva em português do Brasil, com voz humana natural, o texto pedido pelo usuário.
Use apenas os fatos fornecidos no pedido.
Perfil de voz: {perfil}.
Responda apenas com o texto.
```

- Formato de chamada: mensagem `system` com o arquivo preenchido; mensagem `user` com o texto ou o pedido.
- `treino/contrato.json` guarda o sha256 dos dois arquivos. `04_treinar.py` aborta se o hash do arquivo atual divergir do usado em `02` e `03`.
- Se o modelo base tiver modo de raciocínio híbrido, aplicar o template com `enable_thinking=False` em todas as etapas.

### Fase 2: Corpus Humano Pré-2021

**Meta:** 12.000 a 18.000 textos de 60 a 500 palavras com data `< 2021-01-01`.

- **Fontes abertas (aptas para publicar o LoRA):** subcorpora de `carolina-c4ai/corpus-carolina` com licença `CC BY`, `CC BY-SA` ou domínio público e data `<= 2020`; respostas de `pt.stackoverflow.com` e `portuguese.stackexchange.com` dos dumps do Archive.org (`CC BY-SA 4.0`), com `PostTypeId = 2`, `CreationDate < '2021-01-01'`, `Score >= 3`, descartando respostas em que código passe de 40% dos caracteres; Wikipédia, Wikinotícias e Wikilivros PT pré-2021 até 20% do total.
- **Fontes só para experimento privado:** `BrWaC` e `BlogSet-BR`. Nunca entram em pesos publicados.
- **Higiene:** descartar registros sem data confiável, com `score > 10` no detector, com HTML residual, *mojibake* ou menos de 4 frases. Deduplicar por MinHash (`datasketch`, 5-gramas de palavras, limiar Jaccard 0,8).
- **Exclusão do benchmark:** remover qualquer texto cuja fonte esteja em `fonte_referencia` do benchmark ou que compartilhe um 8-grama de palavras com qualquer `referencia_humana_pre2021`.
- `dados/manifesto_fontes.csv`: `fonte,licenca,data_min,data_max,n_registros,uso` (`uso` = `publico` ou `privado`).

### Fase 3: Entradas Sujas e Triplas

**3.1 Divisão das tarefas:** 65% `cleanse`, 35% `write`.

**3.2 Submodos de `cleanse` (combatem *distribution shift* e excesso de edição):**

| Submodo | Fração | Entrada | Alvo `chosen` |
|---|---|---|---|
| `regeneracao` | 40% | LLM recebe só a lista de fatos extraída do texto humano e escreve um texto sobre o tema | texto humano |
| `corrupcao` | 40% | LLM reescreve o texto humano inserindo vícios de assistente | texto humano |
| `identidade` | 20% | o próprio texto humano, ou com no máximo 2 vícios inseridos | texto humano |

- A corrupção sozinha preserva a ordem das frases e a divisão de parágrafos do original. O modelo aprenderia a restaurar esse esqueleto e falharia em rascunhos reais, que têm outra estrutura. A regeneração produz rascunhos com estrutura de LLM.
- Sem o submodo `identidade`, toda entrada exige reescrita pesada, e o modelo passa a destruir textos que já estão bons (viola a Lei 2).
- **Geradores:** pelo menos 3 famílias (por exemplo Claude, GPT e um modelo aberto servido com vLLM), nenhuma acima de 40% das entradas, com temperaturas entre 0,7 e 1,0. Reserve uma família inteira (por exemplo Gemini) fora do treino para medir generalização no benchmark via `origem_entrada`.

**3.3 Portão de invariância (assimétrico):**
- Números, datas, URLs e trechos entre crases: o conjunto do texto humano deve estar contido na entrada, e a entrada não pode ter números novos (usar `normalizar` e `numeros` do avaliador).
- Nomes próprios (tokens capitalizados fora do início de frase): só a regra "não pode sumir". LLMs capitalizam termos genéricos e isso não é erro factual.
- Registrar a taxa de descarte por fonte e por gerador. Acima de 40%, ajustar o prompt do gerador antes de continuar: descarte alto concentra o dataset em textos com poucos números e nomes.
- **Portão de contraste:** `regeneracao` e `corrupcao` exigem `score >= 30` na entrada; `identidade` exige `score <= 15`.

**3.4 Negativos `rejected`:**
- Gerados pelo modelo base escolhido na Fase 0 (a política inicial), com vLLM, `temperature=0.7`, 2 amostras por prompt, usando o contrato da Fase 1.
- Escolher a amostra com maior `score` no detector. Em empate, a de menor `cv` se M3 existir; sem M3, a primeira.
- Em 20% das triplas `regeneracao` e `corrupcao`, usar a própria entrada como `rejected` para punir cópia sem edição.
- Descartar a tripla se `rejected` vier vazio, se `normalizar(rejected) == normalizar(chosen)` ou se `rejected` contiver `<think>`.

**3.5 Schema de `dados/triplas.jsonl` (formato conversacional aceito pelo TRL):**

```json
{
  "id": "so-pt-184233-reg",
  "modo": "cleanse",
  "submodo": "regeneracao",
  "gerador_entrada": "gpt",
  "fonte": "pt.stackoverflow.com/a/184233",
  "data_fonte": "2019-05-02",
  "licenca": "CC BY-SA 4.0",
  "prompt": [
    {"role": "system", "content": "<prompts/local_cleanse.txt preenchido>"},
    {"role": "user", "content": "<entrada suja>"}
  ],
  "chosen": [{"role": "assistant", "content": "<texto humano pré-2021>"}],
  "rejected": [{"role": "assistant", "content": "<saída do modelo base>"}]
}
```

**3.6 Limites de comprimento:** descartar triplas com prompt acima de 1.280 tokens ou resposta acima de 768 tokens no tokenizador do modelo base. Não deixar o TRL truncar: um `chosen` truncado ensina o modelo a parar no meio do texto.

**3.7 Divisão:** 95% treino, 5% validação, separando por fonte e por autor/thread. Auditoria manual de 100 triplas antes do treino.

### Fase 4: Treino CPO-SimPO com LoRA

**4.1 Configuração (`treino/04_treinar.py`):**

```python
peft_config = LoraConfig(
    r=32, lora_alpha=64, lora_dropout=0.05, task_type="CAUSAL_LM",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
)
args = CPOConfig(
    loss_type="simpo",
    beta=2.0,              # escala da recompensa normalizada por comprimento
    simpo_gamma=1.0,       # margem alvo (gamma/beta = 0.5)
    cpo_alpha=0.5,         # NLL no chosen; 0.0 seria SimPO puro, evitado em 4B
    learning_rate=LR,      # definido pela varredura 4.2
    num_train_epochs=1,
    per_device_train_batch_size=2,
    gradient_accumulation_steps=16,
    max_length=2048,
    max_prompt_length=1280,
    bf16=True,
    gradient_checkpointing=True,
    lr_scheduler_type="cosine",
    warmup_ratio=0.05,
    eval_strategy="steps", eval_steps=50,
    save_strategy="steps", save_steps=50,
    logging_steps=10,
)
```

- No TRL não existem `simpo_beta` nem `gamma_beta_ratio`; os nomes corretos são `beta` e `simpo_gamma`. O padrão de `cpo_alpha` é 1,0, que roda CPO-SimPO híbrido sem aviso. Por isso o valor fica sempre explícito.
- Modelo 4B: LoRA em `bf16`. Modelo 8B: QLoRA 4-bit (`bitsandbytes`, `nf4`).

**4.2 Varredura de LR (obrigatória):** os valores do artigo do SimPO são de ajuste completo e não se transferem para LoRA. Rodar 3 treinos curtos com `LR` em {3e-6, 6e-6, 1e-5} sobre 2.000 triplas, avaliar cada um pelo critério 4.4 e gravar em `resultados/treino_varredura.json`. O treino completo usa o melhor LR.

**4.3 O que monitorar:**
- `rewards/accuracies` começa baixo e não serve como indicador de saúde. O texto humano tem probabilidade menor sob o modelo do que as saídas do próprio modelo, então o treino começa invertido.
- `logps/chosen` (média por token): se cair mais de 0,5 nat abaixo do valor do passo 0 em qualquer avaliação, parar e reduzir o LR. Queda conjunta de `logps/chosen` e `logps/rejected` é o sinal de deslocamento de probabilidade que precede texto degenerado. O limiar de 0,5 é heurístico e deve ser revisto após a varredura.
- A cada 100 passos, gerar saídas para 40 prompts fixos da validação e medir: retenção de números (alvo 100%), taxa de saída vazia ou cortada (máximo 2%), M1 e score Binoculars médio.

**4.4 Escolha do checkpoint:** entre os checkpoints com retenção de números de 100% e saída vazia `<= 2%`, ficar com o de maior taxa Binoculars acima de τ nos 40 prompts. Sem M5 disponível, a Trilha 02 não deveria ter começado (Portão 1).

### Fase 5: Exportação para CPU

1. Merge do adaptador no modelo base em `bf16`.
2. `python convert_hf_to_gguf.py ./merged --outtype f16 --outfile deslop-mini-ptbr-f16.gguf`.
3. `llama-quantize deslop-mini-ptbr-f16.gguf deslop-mini-ptbr-Q4_K_M.gguf Q4_K_M` e o mesmo para `Q5_K_M`.
4. **`imatrix` é opcional e precisa provar ganho:** gerar com `llama-imatrix` sobre ~100 KB de prosa PT-BR fora do treino e do benchmark, quantizar de novo e comparar com `llama-perplexity --kl-divergence` contra o f16 em outro arquivo de prosa PT-BR. Manter a versão com `imatrix` só se a KLD média cair pelo menos 10%.
5. Conferir que o GGUF carrega o template de chat do modelo base. Para Ollama:

```text
FROM ./deslop-mini-ptbr-Q4_K_M.gguf
PARAMETER temperature 0.78
PARAMETER top_p 0.95
PARAMETER min_p 0.07
PARAMETER repeat_penalty 1.05
PARAMETER num_ctx 4096
```

6. Rodar o benchmark completo na CPU e gravar `resultados/trilha02.json`.

### Fase 6: Integração no `cleanse_ptbr.py`

**6.1 Flags novas:**
- `--rival {auto,codex,claude,local}`, padrão `auto`. O modo `auto` mantém o roteamento atual e nunca escolhe `local` sozinho.
- `--url-local`, padrão `http://127.0.0.1:11434/v1/chat/completions` (Ollama). Para `llama-server`, o padrão dele é a porta 8080: `http://127.0.0.1:8080/v1/chat/completions`.
- `--modelo-local`, padrão `DESLOP_MODELO_LOCAL` ou `deslop-mini-ptbr`.
- `--estrito`: falha com código 65 quando um segmento violar a invariância (ver 6.4).
- `--perfil` vem da Trilha 01 e preenche `{perfil}`.

**6.2 Funções:**

```python
def segmentar_markdown(texto: str) -> list[tuple[str, str]]:
    """Retorna [(tipo, conteudo)], tipo em {"prosa", "fixo"}.
    "fixo": cercas de código, front matter inicial, tabelas, blocos HTML, linhas em branco.
    Prosa agrupada em blocos de até ~400 palavras, cortando só entre parágrafos.
    Invariante: "".join(c for _, c in segmentos) == texto."""

def chamar_local(url: str, modelo: str, system: str, user: str, timeout: int,
                 temperature: float = 0.78) -> str:
    """POST via urllib.request. Corpo: model, messages, temperature, top_p=0.95, min_p=0.07,
    max_tokens=int(len(user.split()) * 2.2) + 64, stream=False.
    O Ollama ignora min_p no /v1 e usa o Modelfile; o llama-server respeita."""

def limpar_saida_local(texto: str) -> str:
    """Remove blocos <think>...</think> e um </think> órfão no início. Aplica strip."""

def invariantes_ok(entrada: str, saida: str) -> bool:
    """Trechos entre crases e URLs: conjuntos iguais. Números: os da saída contidos nos da entrada."""
```

**6.3 Fluxo do `--rival local`:** segmentar, enviar cada segmento de prosa, limpar a resposta, checar invariantes, remontar na ordem original e imprimir no STDOUT. `separar_corpo_e_notas()` não é chamada nesse modo, então o aviso de sentinela ausente não aparece. No STDERR, imprimir o resumo do detector antes e depois (`Score 48/100 -> 0/100 | Removidos: W4, W5, W15`) e a lista de segmentos mantidos sem edição.

**6.4 Falha de invariância em um segmento:** repetir uma vez com `temperature=0.3`. Se falhar de novo, manter o segmento original e avisar no STDERR. Com `--estrito`, sair com código 65 e STDOUT vazio.

**6.5 Códigos de saída do modo local:**

| Código | Situação | STDOUT |
|---|---|---|
| 0 | Sucesso | texto purificado |
| 2 | Prompt local ou perfil ausente | vazio |
| 65 | Invariância violada com `--estrito` | vazio |
| 66 | Entrada ausente ou vazia | vazio |
| 69 | Servidor inacessível (`URLError`, conexão recusada); mensagem orienta `ollama serve` ou `llama-server` | vazio |
| 124 | Timeout | vazio |

O modo local nunca imprime o prompt no STDOUT. O caminho atual de código 127, que imprime o prompt para colar em outra IA, continua só no modo `auto`.

**6.6 Testes em `tests/test_cleanse.py` (mock de `urllib.request.urlopen`):**
- Corpo do POST contém `model`, `messages` e o system preenchido com o perfil.
- Conteúdo de cercas de código nunca aparece em nenhum corpo enviado.
- `segmentar_markdown` preserva o texto byte a byte ao remontar sem edição.
- `<think>` removido da resposta.
- `URLError` gera código 69 e STDOUT vazio.
- Resposta com número novo mantém o segmento original; com `--estrito`, código 65.
- Sem `--rival`, o roteamento atual continua idêntico.

---

## 5. Critérios de Pronto

Medidos em `resultados/trilha02.json` contra `resultados/fase0.json`:
- M6 `>= 12` tokens/s e M7 `<= 4,5 GB` na variante 4B.
- M1 `>= 90%` e M2 = 100%.
- M5 pelo menos 15 pp acima do melhor candidato da Fase 0 e acima da v1.2.0 da Trilha 01.
- M5 calculado só nos casos da família reservada não cai mais de 10 pp em relação ao M5 geral (teste de generalização).
- M4 `>= 60%` contra o melhor candidato da Fase 0 nos 30 pares ABX.
- `python -m unittest discover tests/ -v` verde.

---

## 6. Riscos e Mitigações

- **Alucinação em `regeneracao`:** se o gerador omitir um fato da lista, o `chosen` passa a conter informação ausente da entrada e o modelo aprende a inventar. O portão 3.3 pega números e nomes; afirmações sem número ou nome escapam. Mitigação: M2 no benchmark e, se M2 < 100%, reduzir `regeneracao` para 25% e subir `corrupcao`.
- **Degradação gramatical:** monitoramento de `logps/chosen` (4.3), `cpo_alpha=0.5` e 1 época.
- **Contaminação pós-2021:** registro sem data confiável é descartado.
- **Custo:** a geração de ~10.000 entradas por API (~15 milhões de tokens somando entrada e saída) cabe em US\$ 5 a US\$ 30 com modelos baratos. A GPU (varredura, negativos com vLLM e treino completo) fica entre 8 e 15 horas de uma placa de 24 GB.

---

## 7. Checklist

- [ ] Fase 0: medir candidatos na CPU, gravar `resultados/fase0.json`, aplicar Portão 2.
- [ ] Criar `prompts/local_cleanse.txt`, `prompts/local_write.txt` e `treino/contrato.json`.
- [ ] Coletar e higienizar o corpus, com manifesto de licenças e exclusão do benchmark.
- [ ] Gerar entradas nos 3 submodos com 3 famílias, aplicando os portões de invariância e contraste.
- [ ] Gerar negativos com o modelo base e montar `dados/triplas.jsonl` no schema 3.5.
- [ ] Auditar 100 triplas.
- [ ] Rodar a varredura de LR e o treino completo com monitoramento.
- [ ] Exportar GGUF `Q4_K_M` e `Q5_K_M`; testar `imatrix` pela KLD.
- [ ] Implementar `--rival local` com segmentação, invariantes, códigos de saída e testes.
- [ ] Rodar o benchmark final e conferir os critérios de pronto.
