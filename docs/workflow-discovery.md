# Workflow Discovery & Audit — #146

    runnerctl workflow discover . --json
    runnerctl workflow discover /path/to/project/.github/workflows/ci.yml --json

## Contrato

A descoberta local e somente leitura inspeciona até 100 arquivos YAML de
256 KiB cada em `.github/workflows` ou um arquivo explícito. O contrato
`WorkflowDiscovery` v1 preserva SHA-256 de conteúdo, fingerprint do conjunto,
eventos, jobs, dependências, rotas declaradas e diagnósticos por arquivo/job.
Links simbólicos de arquivos de workflow são rejeitados.

O PyYAML compõe a estrutura YAML com `BaseLoader`, preservando `on` como chave
de texto e as posições no arquivo. O extrator lê mapeamentos sem construir
objetos Python a partir de tags. Chaves duplicadas, aliases, merges, tags não
suportadas e documentos múltiplos deixam o inventário INCONCLUSIVE. A
alternativa ruamel.yaml oferece YAML 1.2 e round-trip, que este contrato de
leitura dispensa. O actionlint é útil para validar a semântica de Actions em
uma revisão de workflow. Extrair sua árvore exigiria integrar a API Go, pois o
CLI fornece diagnósticos. [PyYAML](https://pyyaml.org/wiki/PyYAMLDocumentation)
· [ruamel.yaml](https://yaml.dev/doc/ruamel.yaml/api/)
· [actionlint](https://github.com/rhysd/actionlint/blob/main/docs/api.md).

`complete` certifica a enumeração e a leitura da rota estática dentro do
contrato. Há suporte a chaves com aspas, indentação YAML válida, listas em
bloco ou inline, labels auto-hospedados explícitos e imagens padrão conhecidas.
Rotas por grupo ou mapeamento preservam labels e grupo literais como evidência.
Expressões, expansão de matrix, chamadas reutilizáveis e labels customizados
ficam com diagnóstico e sem conclusão de rota. A validade integral no GitHub,
a visibilidade do repositório, a permissão do grupo e o runner realmente usado
exigem evidência própria. [Sintaxe de Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)
· [Imagens padrão](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).

O interpretador `python3` usado pelo `runnerctl` deve ter PyYAML disponível
para discovery, plan e reconciliation. A dependência está fixada para CI em
`src/runnerops/workflows/requirements.txt`. A disponibilização do parser é explícita no ambiente Python escolhido. Sem o parser, o diagnóstico é
`YAML_PARSER_UNAVAILABLE` e o resultado fica INCONCLUSIVE.

| Exit | Resultado |
|---|---|
| 0 | `complete` para a descoberta estática suportada |
| 3 | `inconclusive` por estrutura, rota, parser ou evidência insuficiente |
| 2 | Erro de entrada ou de execução, por exemplo limite de arquivos excedido |

## Reconciliação da PR #150

O merge em `ccd55e6` fechou #146–#149 automaticamente. Um workflow com dois
jobs, incluindo `"second"`, retornava `complete` com apenas `first`. A
correção testa a enumeração de ambos e a propagação de descobertas inconclusivas.

| Issue | Decisão proposta | Aceite pendente |
|---|---|---|
| [#146](https://github.com/oalangomes/RunnerOps/issues/146) | Reabrir e qualificar a descoberta read-only. | Identidade e visibilidade sob demanda, necessidade real de rota por workload, distinção entre imagem padrão e rotas especializadas com evidência. |
| [#147](https://github.com/oalangomes/RunnerOps/issues/147) | Manter em avaliação própria com `--plan` e suspender `--apply`. | Provar repo/ref/job, autorização de labels e grupo, trust do código, completude, validação, concorrência e recuperação antes de reativar escrita. |
| [#148](https://github.com/oalangomes/RunnerOps/issues/148) | Manter comparação offline com origem explícita. Reavaliar aceite após #146 e #144. | Demonstrar identidade e revisão, idade, policy efetiva, acesso a grupos e elegibilidade de capacidade. |
| [#149](https://github.com/oalangomes/RunnerOps/issues/149) | Preservar replay e sinais observados. Reavaliar após prova de utilidade. | Comparar com report e histórico oficial em amostra por workflow/attempt. Demonstrar ganho no diagnóstico de runners com janela e proveniência explícitas. |

    python3 -B -m unittest discover -s tests/workflows -p 'test_*.py' -v
