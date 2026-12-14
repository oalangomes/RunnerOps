# Matriz de capacidades do RunnerOps

RunnerOps é um laboratório e gestor de runners do GitHub Actions para coding agents. O GitHub encaminha jobs. Os agentes interpretam evidências e usam a interface pública `runnerctl`. O planner e o controller governam autoscale. O systemd governa o lifecycle local migrado e ephemeral.

## Versão e disponibilidade

| Recorte | Superfície verificada |
|---|---|
| Release `v0.6.0` (`5a72fa1`) | `runnerctl --version`, três skills canônicas e a persona Operator. A família `runnerctl workflow` e o diagnóstico `version --json` estão ausentes. |
| Base integrada de `master` em 11/12/2026 (`fd49959`) | Inclui a quarta skill e os comandos de workflow da #150, com descoberta corrigida e `adopt --apply` suspenso pela [PR #159](https://github.com/oalangomes/RunnerOps/pull/159). A [PR #158](https://github.com/oalangomes/RunnerOps/pull/158) acrescenta `version --json` à plataforma pós-release. |
| Instalação observada em 11/12/2026 | Wrapper no PATH declarou `0.6.0` e selecionou um checkout em `5a72fa1`, verificado independentemente. A CLI rejeitou `version --json` e `help workflow`. `skills list` mostrou três skills disponíveis na plataforma selecionada. A instalação e o carregamento das skills nos clientes ficaram UNKNOWN. O Python do PATH tinha PyYAML 6.0.1 na inspeção. A presença do parser por si só não acrescenta comandos ao wrapper instalado. |

`runnerctl --version` identifica o wrapper encontrado no PATH. `runnerctl version --json` compara esse wrapper com a declaração de versão da plataforma efetivamente selecionada, seguindo a mesma resolução usada pela CLI. O comando é local e somente leitura. Ele não carrega configuração da máquina, não executa o wrapper da plataforma e não expõe caminhos no JSON.

| Campo v1 | Significado |
|---|---|
| `wrapper_version` | Versão declarada pelo processo invocado |
| `platform_version` | Versão declarada pela plataforma selecionada, ou `null` |
| `platform_revision` | HEAD Git da raiz física da plataforma selecionada. `null` representa revisão UNKNOWN, inclusive em exportações sem `.git` e quando a raiz Git é outra |
| `status`, `reason` | `match` / `VERSIONS_MATCH`, `mismatch` / `VERSIONS_DIFFER`, ou `unknown` / `PLATFORM_UNAVAILABLE` ou `PLATFORM_VERSION_UNAVAILABLE` |

Exit 0 indica comparação concluída, inclusive divergência. Exit 3 indica versão da plataforma desconhecida. Igualdade de versão não verifica arquivos locais, configuração, dependências, permissões, processo do coder ou saúde. O diagnóstico ignora o ambiente Git herdado e requer uma raiz Git idêntica à plataforma selecionada. Worktrees vinculadas com metadados recíprocos e caminhos simbólicos para a raiz são aceitos. HEAD identifica a revisão declarada pelo checkout, mesmo com arquivos locais modificados. `match` com revisão `null` confirma somente as versões declaradas. Em wrappers anteriores use `runnerctl --version` e preserve UNKNOWN para a versão da plataforma quando não houver prova independente. Uma divergência deve ser investigada antes de operar um contrato que depende de versão. Atualização da instalação exige uma ação explícita.

## Capacidades e autoridade

As versões indicam disponibilidade em código publicado quando houve release. A publicação de uma versão e a qualificação operacional da instalação são verificações independentes. Comandos e limites específicos estão em `runnerctl help` e nos contratos ligados abaixo.

| Capacidade | Interface pública e escopo | Maturidade e evidência | Autoridade, permissão e skill |
|---|---|---|---|
| Diagnóstico de versão | `version --json`, local | Implementado no checkout que contém este documento, com teste de contrato. Release instalada depende de verificação local. | Apenas leitura. Todas as skills. |
| Inventário e lifecycle | `repo`, `overview`, `list`, `status`, `health`, `logs`, `start/stop/restart`, `add/remove` | Disponível em v0.6.0. [Contratos](../tests/runner/) e [migração](systemd-cockpit-migration.md). | Systemd para lifecycle migrado. Mutação exige intenção e permissões runtime. Gestão. |
| Capacidade e pressão | `capacity`, `autoscale plan/status/history/explain`, observação de um repo ou decisão | Disponível em v0.6.0. [Snapshot](capacity-snapshot.md), [planner](autoscale-planner.md) e [pressão](autoscale-pressure-evidence.md). | Leitura. GitHub e evidência local podem estar incompletos. Gestão, preflight e performance. |
| Inspeção pública de policy | `autoscale policy show [OWNER/REPO\|.] --json` | Implementada no primeiro incremento de [#144](https://github.com/oalangomes/RunnerOps/issues/144). [Contrato](autoscale-scheduler.md#inspeção-somente-leitura-de-policy). | Leitura local quando há identidade comprovada. Snapshot, projeção do shell e execução observada têm proveniências distintas. |
| Autoscale persistente | `autoscale run-once/enable/disable`, repo exato | Disponível em v0.6.0. Dogfood histórico de [START_LOCAL](dogfood-v0.3.md) e [PROVISION_LOCAL](https://github.com/oalangomes/RunnerOps/issues/73). | Controller com policy e autorização. Scheduler opt-in. Systemd verifica lifecycle. Gestão. |
| Ephemeral one-job | `ephemeral create/status/reconcile/cleanup`, `CREATE_EPHEMERAL` pelo controller | Disponível em v0.6.0. [Prova #120](issue-120-final-real-host-qualification.md) e [prova #138](issue-138-real-host-qualification.md). | Um action ID exato. Registro GitHub e systemd. Primitiva mutável só com intenção explícita. Gestão. |
| Evidência durável de decisão | `autoscale history/explain`, contrato JSON v1 | [Audit store v3](autoscale-audit-store.md#schema-v3) guarda a fila avaliada até o limite do planner, inclusive quando o registro lógico excede 32 KiB. | Evidência vinculada à decisão e independente da retenção das observações. Falha de auditoria bloqueia ação. |
| Status do CI | `ci watch`, repo e SHA ou PR | Disponível em v0.6.0. [Contratos](../tests/runner/test-ci-watch-contracts.sh). | Leitura com acesso GitHub. Correlação por execução/tentativa. PR validation e performance. |
| Relatório e review | `report`, `review`, janela ou artefato | Disponível em v0.6.0. [OperationalEvidence](operational-evidence.md), [review](operational-review.md). | Relatório read-only. Provider de review explícito e envio remoto opt-in. Qualificação usa a rubrica abaixo. |
| Skills e Operator | `skills list/plan/install/adopt/remove/recover`, projeções por cliente | Três skills e a persona em v0.6.0. Quarta skill, `runnerops-workflow-adoption`, em `master` desde `ccd55e6`. [Catálogo](../skills/README.md) e [contratos](../tests/skills/test-agent-skills-contracts.sh). | O [plano somente leitura e a distribuição gerenciada](skills-distribution.md) verificam ownership por artefato, guardam os bytes anteriores e expõem adoção e recuperação explícitas. A qualificação de clientes em [#98](https://github.com/oalangomes/RunnerOps/issues/98) distingue escrita e descoberta. |
| Policy pública por repositório | `autoscale policy plan/apply` | Plano read-only e aplicação com fingerprint no snapshot canônico. [Contrato](autoscale-scheduler.md#alteração-explícita-por-repositório). | O scheduler conserva o enablement. A próxima execução atesta a policy efetiva. |
| Hooks nativos e Scale Sets | Piloto futuro Codex, reavaliação [#156](https://github.com/oalangomes/RunnerOps/issues/156) | Hooks previstos para fase posterior. Scale Sets em DEFER. | Hooks somente leitura, seletivos e opt-in. Autoridade de lifecycle fica no RunnerOps. |

## Comandos de workflow em `master`

As interfaces abaixo refletem a mitigação em `fd49959`. Discovery, adoption plan
e reconciliation dependem de PyYAML no `python3` efetivamente usado pelo
`runnerctl`. O CI valida PyYAML 6.0.3 em ambiente isolado. Sem o parser, a
descoberta retorna INCONCLUSIVE com `YAML_PARSER_UNAVAILABLE`; o plano bloqueia
e a reconciliação preserva o estado inconclusivo. A instalação da dependência
é explícita. [Contrato de descoberta](workflow-discovery.md).

| Interface pública | Evidência disponível e limite de qualificação |
|---|---|
| `workflow discover [PATH] --json` | Descoberta estática local com enumeração de chaves entre aspas e indentação YAML válida. Estruturas e rotas sem evidência suficiente permanecem INCONCLUSIVE. Identidade, visibilidade e necessidade da rota ainda exigem qualificação ([#146](https://github.com/oalangomes/RunnerOps/issues/146)). |
| `workflow adopt [PATH] --profile hosted\|local-first\|hybrid --plan --json` | Simulação local com fingerprint. Descoberta inconclusiva bloqueia o plano, inclusive para seleção explícita de jobs. Rota autorizada e trust exigem prova própria. |
| `workflow adopt [PATH] --profile PROFILE --apply --expect-fingerprint SHA --yes --json` | Suspenso. Retorna exit 2 com `ADOPTION_APPLY_SUSPENDED`, inclusive com fingerprint atual e consentimento. Reativação exige identidade repo/ref/job, rota autorizada, trust, completude e recuperação qualificados ([#147](https://github.com/oalangomes/RunnerOps/issues/147)). |
| `workflow reconcile [PATH] --policy-evidence FILE --repository OWNER/REPO --json` | Comparação somente leitura com evidência fornecida pelo operador. Preserva UNKNOWN para jobs afetados por descoberta inconclusiva. Proveniência, idade, acesso a grupos e policy efetiva dependem de qualificação própria ([#148](https://github.com/oalangomes/RunnerOps/issues/148)). |
| `workflow intelligence [OWNER/REPO] --since DURATION --json` ou `workflow intelligence --evidence FILE [--jobs-evidence FILE] --json` | Diagnóstico com coleta delimitada ou replay offline. No modo local preserva a descoberta inconclusiva no diagnóstico e no replay. A estrutura por revisão fica UNKNOWN sem prova. Review por modelo é opt-in. Proveniência por workflow/tentativa e ganho para diagnóstico de runners ainda exigem prova ([#149](https://github.com/oalangomes/RunnerOps/issues/149)). |

## Rubrica de qualificação

Declare requisito ou pós-condição, repo/host/ação, revisão e versão, janela, origem e lacunas. Use `runnerctl report . --since 24h --json` quando a análise cruza CI, capacidade e autoscale. Confirme identidade, janela, estado da coleta e lacunas antes de usar o artefato. Consulte comandos focados para completar ou contestar a evidência. Em CI, vincule PR/SHA e `run_attempt` e separe código/workflow, acesso e infraestrutura de runner. Registre STATIC, OBSERVED e ESTIMATED como classes de evidência.

| Veredito | Condição |
|---|---|
| PASS | Cada requisito aplicável tem prova suficiente e compatível com o escopo, revisão e janela declarados. |
| PARTIAL | Parte dos requisitos tem prova suficiente. Os itens ausentes ou inconclusivos aparecem individualmente. |
| INCONCLUSIVE | Não há prova suficiente para decidir. Registre a lacuna, inclusive cancelamento, timeout, ausência de runs, permissão ou dados incompatíveis. |
| FAIL | Existe evidência incompatível com requisito aplicável. Identifique o requisito e a evidência que o contradiz. |

Preserve os resultados por repo e ação. Uma falha observada permanece visível no agregado. CI verde, versão correspondente ou job concluído não bastam sozinhos para qualificar lifecycle, cleanup ou estado instalado.

## Avaliação de rota por job

1. Identifique repo canônico e a revisão ou tentativa. Use `gh repo view OWNER/REPO --json nameWithOwner,visibility,owner` para obter **PUBLIC**, **PRIVATE** ou **INTERNAL**. Use **UNKNOWN** quando faltar acesso, o valor não for reconhecido ou a identidade não estiver confirmada.
2. Leia workflow e evidência do job. Distinga GitHub-hosted padrão, larger runners e self-hosted. Para expressão, grupo ou workflow reutilizável sem prova de rota, preserve UNKNOWN. Separe configuração atual da necessidade real de self-hosted. Considere dependências do ambiente, hardware, persistência, isolamento, labels/grupos e policy. Um runner especializado pode ser necessário em repo público.
3. Compare rotas compatíveis por segurança, custo, capacidade, políticas e requisitos do workload. Quando billing puder mudar a recomendação, consulte somente a conta e janela necessárias com `gh` e APIs oficiais. Separe conta de faturamento, consumo, franquia e limites efetivos. O owner do repo não comprova o pagador. Se faltar permissão ou dados, preserve UNKNOWN/INCONCLUSIVE com motivo. Consulte a [API de billing](https://docs.github.com/en/rest/billing/usage), [uso incluído](https://docs.github.com/en/billing/reference/product-usage-included) e [limites de Actions](https://docs.github.com/en/actions/reference/limits).
4. A recomendação é somente leitura, sem alteração automática de `runs-on`. Nenhuma consulta recorrente de billing em hooks ou autoscale local. Use `workflow discover` somente após verificar suporte na plataforma selecionada. Preserve UNKNOWN quando a estrutura ou a rota forem inconclusivas.
