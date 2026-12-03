# Railforge

Harness local, portatil e repo-native para desenvolvimento agêntico controlado por workflow.

![Diagrama do workflow Railforge](./workflow.png)

## O que e

Railforge e um sistema colocado dentro do proprio repositório para governar como uma IA ou outro agente de desenvolvimento trabalha.

Ele nao e:

- servidor
- SaaS
- API externa
- framework web

Ele e:

- um workflow deterministico
- uma maquina de estados explicita
- um conjunto de artefatos versionados no repositório
- uma CLI local para validar e transicionar estados

Ideia central:

> Agent proposes. Railforge validates.

Ou seja, a IA pode planejar, propor escopo, implementar, validar e revisar. Mas quem decide o que e permitido em cada momento e o Railforge.

## Objetivo

O objetivo do projeto e reduzir ao maximo decisoes autonomas do agente durante o desenvolvimento.

Em vez de depender de memoria da conversa ou do comportamento esperado da IA, o repositório passa a ter:

- estado atual persistido
- transicoes permitidas
- task ativa
- escopo autorizado
- quality gates
- regras para commit

## Principios

Os principios formais estao em [`.railforge/PRINCIPLES.md`](./.railforge/PRINCIPLES.md). Em resumo:

- requirements first
- no state skipping
- bid before build
- no silent scope expansion
- validation is mandatory
- git is controlled
- artifacts are truth
- fail closed

## Como funciona

Railforge usa uma maquina de estados para controlar o fluxo do trabalho.

Fluxo principal:

1. `IDLE`
2. `REQUIREMENTS_PENDING`
3. `REQUIREMENTS_VALIDATED`
4. `PLANNING`
5. `PLAN_READY`
6. `TASK_GRAPH_READY`
7. `BIDDING`
8. `BID_APPROVED`
9. `IMPLEMENTING`
10. `VALIDATING`
11. `REVIEWING`
12. `TASK_COMPLETED`
13. `READY_TO_COMMIT`
14. `COMMITTED`
15. `DONE`

Estados de falha:

- `BLOCKED`
- `VALIDATION_FAILED`
- `REVIEW_FAILED`

### Papel da IA

A IA faz:

- interpretar pedidos
- escrever requirements
- escrever cards
- propor task graph
- escrever bid
- implementar
- executar validacoes
- produzir review

### Papel do Railforge

O Railforge faz:

- validar o estado atual
- impedir transicoes invalidas
- escolher a proxima task de forma deterministica
- validar escopo
- detectar mudancas fora do bid
- rodar gates configurados
- bloquear commit fora da hora
- registrar auditoria

## Source of truth

No Railforge:

- conversa != estado
- memoria da IA != estado
- raciocinio da IA != estado

A fonte de verdade fica em:

- [`.railforge/runtime/`](./.railforge/runtime)
- [`.railforge/requirements/`](./.railforge/requirements)
- [`.railforge/cards/`](./.railforge/cards)
- [`.railforge/bids/`](./.railforge/bids)

## Estrutura do projeto

```text
.railforge/
├── bin/rf
├── config/
├── runtime/
├── rules/
├── templates/
├── requirements/
├── cards/
├── bids/
├── discoveries/
├── PRINCIPLES.md
├── WORKFLOW.md
└── README.md

.githooks/
├── pre-commit
└── pre-push

railforge/
└── core Python da CLI e do workflow
```

## Requirements para usar

Para usar o Railforge, voce precisa de:

- `git`
- `python3`
- um repositório local

O MVP foi desenhado para evitar dependencias externas. Ele nao requer:

- banco de dados
- Docker
- Redis
- cloud
- daemon
- servidor

## Instalacao

Depois de copiar o Railforge para dentro de um repositório:

```bash
./.railforge/bin/rf install
```

Esse comando:

- verifica Python e Git
- garante a estrutura do `.railforge/`
- inicializa runtime se necessario
- configura os hooks locais do Git
- executa `rf doctor`

Para remover o Railforge depois:

```bash
./.railforge/bin/rf uninstall
```

## Uso basico

Ver estado atual:

```bash
./.railforge/bin/rf status
```

Validar instalacao:

```bash
./.railforge/bin/rf doctor
```

Ver proxima task elegivel:

```bash
./.railforge/bin/rf next
```

Fazer transicao:

```bash
./.railforge/bin/rf transition <STATE>
```

## Workflow no dia a dia

### 1. Requirement

Primeiro cria-se um requirement em `.railforge/requirements/`.

Exemplo de conteudo:

- objetivo
- acceptance criteria
- constraints
- non-goals

Depois:

```bash
./.railforge/bin/rf requirement-check
./.railforge/bin/rf transition REQUIREMENTS_VALIDATED
```

### 2. Planning

Depois do requirement validado, entra o planejamento:

- criar card
- definir definition of done
- mapear riscos
- modelar o task graph

Validacao:

```bash
./.railforge/bin/rf graph-check
```

### 3. Bidding

Antes de mexer em codigo, a IA precisa produzir um bid com:

- arquivos que vao ser criados
- arquivos que vao ser alterados
- arquivos que vao ser removidos
- testes esperados
- risco

Checagem:

```bash
./.railforge/bin/rf bid-check
./.railforge/bin/rf bid-approve
```

### 4. Implementation

So depois do bid aprovado e permitido alterar codigo.

Durante essa fase:

- so arquivos do bid podem ser tocados
- escopo fora do bid e bloqueado
- se surgir necessidade nova, deve virar discovery e replanejamento

Checagem:

```bash
./.railforge/bin/rf scope-check
```

### 5. Validation

Depois da implementacao:

```bash
./.railforge/bin/rf transition VALIDATING
./.railforge/bin/rf validate
```

O Railforge roda, nessa ordem:

1. scope check
2. build
3. lint
4. unit tests
5. integration tests

Se falhar, o fluxo nao segue.

### 6. Review

Depois de validar, entra review.

Regra importante:

- review pode inspecionar
- review pode produzir `review.json`
- review nao pode implementar

### 7. Commit

Commit so e permitido quando o estado e:

```text
READY_TO_COMMIT
```

O hook `pre-commit` chama:

```bash
./.railforge/bin/rf commit-check
```

Se o workflow estiver inconsistente, o commit e bloqueado.

## Modo quick

Para mudancas pequenas, o modo quick gasta menos token: requisito, plano e bid viram uma unica etapa. Scope check, validacao, review e autorizacao de commit continuam obrigatorios.

```text
IDLE -> QUICK_PENDING -> BID_APPROVED -> IMPLEMENTING -> VALIDATING -> REVIEWING -> TASK_COMPLETED -> READY_TO_COMMIT
```

Passo a passo:

```bash
./.railforge/bin/rf transition QUICK_PENDING --requirement REQ-001
# escrever .railforge/requirements/REQ-001.md (so Objective e Acceptance Criteria)
# escrever .railforge/runtime/bid.json com task TASK-001
./.railforge/bin/rf quick-approve
./.railforge/bin/rf transition IMPLEMENTING
```

O resto do fluxo e igual ao completo (`VALIDATING`, `validate`, `review-check`, `complete-task`).

`rf quick-approve` cria o card `QUICK-<requirement>` e um grafo com uma unica task (`TASK-001`). Ele so aprova se:

- o bid lista no maximo `quick.max_files` arquivos (padrao 10, contando create, modify, delete e tests);
- nao ha discovery aberta em `.railforge/discoveries/`.

Durante a execucao, `rf scope-check` (e portanto `rf validate` e a transicao para `VALIDATING`) falha com `QUICK_LIMIT_EXCEEDED` se a arvore de trabalho mudar mais que `quick.max_lines` linhas (padrao 500, diffs rastreados mais arquivos novos, ignorando `.railforge/runtime`, `requirements`, `cards`, `bids` e `config`). Se estourar, bloqueie a run e use o fluxo completo.

Os limites ficam em `.railforge/config/project.json`:

```json
{
  "quick": { "max_files": 10, "max_lines": 500 }
}
```

Sem a chave `quick`, os padroes valem. Valores invalidos falham fechado.

## Comandos principais

Use `rf --help` para ver os comandos agrupados e `rf help <comando>` (ou `rf <comando> --help`) para detalhes.

- `rf install`
- `rf init`
- `rf uninstall`
- `rf status`
- `rf doctor`
- `rf next`
- `rf transition`
- `rf requirement-check`
- `rf graph-check`
- `rf bid-check`
- `rf bid-approve`
- `rf quick-approve`
- `rf scope-check`
- `rf validate`
- `rf review-check`
- `rf complete-task`
- `rf commit-check`
- `rf push-check`
- `rf audit`
- `rf audit-check`
- `rf reset-runtime`
- `rf repair`
- `rf help [comando]`

## Auditoria e integridade

Railforge registra eventos em:

- [`.railforge/runtime/events.jsonl`](./.railforge/runtime/events.jsonl)

Cada evento inclui:

- timestamp
- run id
- tipo do evento
- hash anterior
- hash atual

Isso ajuda a detectar corrupcao ou edicao acidental do historico.

## O que o projeto garante

O MVP busca impedir:

- state skipping
- scope creep acidental
- commit prematuro
- validacao ignorada
- workflow inconsistente
- perda de contexto operacional entre sessoes

## O que o projeto nao promete

Railforge nao e um sandbox hostil.

Ele nao promete defesa real contra um processo com acesso irrestrito ao filesystem. O foco aqui e governanca local de workflow, nao isolamento de seguranca.

## Documentacao complementar

- [AGENTS.md](./AGENTS.md)
- [`.railforge/README.md`](./.railforge/README.md)
- [`.railforge/WORKFLOW.md`](./.railforge/WORKFLOW.md)
- [`.railforge/PRINCIPLES.md`](./.railforge/PRINCIPLES.md)

## Resumo

Railforge transforma o repositório em um ambiente onde a IA pode trabalhar, mas nao pode improvisar o processo.

Se o agente propoe, o Railforge valida.
