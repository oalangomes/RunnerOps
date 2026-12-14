# Agent Skills portáveis

Estas são as skills canônicas para operação de runners self-hosted deste repositório.

Elas usam o formato portável `SKILL.md` de Agent Skills para que o mesmo fluxo não precise de uma implementação diferente para cada coding agent.

## Convenção de nomes

Todas as skills oficiais do produto usam o prefixo `runnerops-`. Isso mantém as skills agrupadas e fáceis de localizar manualmente em diretórios como `~/.agents/skills`, `~/.codex/skills`, `~/.copilot/skills` e `~/.claude/skills`.

Exemplo:

```bash
ls ~/.agents/skills | grep '^runnerops-'
```

## Skills incluídas

| Skill | Finalidade |
|---|---|
| `runnerops-pr-validation` | Validar PRs sem acordar capacidade repository-wide preventivamente; inspecionar capacity/autoscale e consumir `runnerctl ci watch` após a publicação. |
| `runnerops-manage-runners` | Operar capacidade com escopo seguro: inventário, lifecycle exato, autoscale governado, cadastro/recovery, ephemeral one-job e recuperação por job oficial, remoção e feedback de CI. |
| `runnerops-ci-performance` | Analisar DAG, critical path, repetição, cache, artifacts, triggers, fila e capacidade/autoscale usando evidência STATIC / OBSERVED / ESTIMATED; read-only por padrão. |
| `runnerops-workflow-adoption` | Descobrir workflows, simular adoção e analisar evidências de rota e execução com `runnerctl workflow`. |

A [matriz de capacidades](../docs/capabilities.md) reúne autoridade, maturidade,
interface pública, rubrica de qualificação e critérios para avaliar a rota de
cada job. As skills usam `runnerctl version --json` quando disponível para
identificar divergência entre o wrapper instalado e a plataforma selecionada.
Quando `platform_revision` for `null`, preserve a revisão como UNKNOWN, mesmo com `status: match`.

## Semântica operacional da skill de gestão

As skills seguem uma política **capacity-first**: primeiro observam `overview`, `capacity` e o estado do autoscale; depois deixam o planner/controller governado agir ou operam um runner exato quando isso é realmente necessário.

A `runnerops-manage-runners` trata grupos como agrupamentos operacionais, não como boundary de repositório. `runnerctl ensure .` é um override manual amplo para ativar todos os runners habilitados daquele repositório e não é a preferência padrão.

Ela também distingue:

- **provisionado/ocioso** — `inactive + boot disabled + on-demand`;
- **disponível agora** — runner ativo e, quando necessário para o objetivo, confirmado online no GitHub;
- **inconclusivo** — lifecycle unknown/query-error ou provisioning marcado como `INCONCLUSIVE`.

Após `start` ou `restart` explícito, a skill exige `status` + `health`. Após `PARTIAL` / `INCONCLUSIVE` em cadastro, não repete `runnerctl add` automaticamente.

Para inspecionar as fontes de policy, use `runnerctl autoscale policy show . --json`. Confira a evidência por repositório e os campos `effective`, `drift` e `evidence_gaps` antes de afirmar qual policy foi observada em execução. [Contrato de policy](../docs/autoscale-scheduler.md#inspeção-somente-leitura-de-policy).

Planeje mudanças com `runnerctl autoscale policy plan . --file policy.json --json`.
Depois da autorização, aplique o plano revisado com
`runnerctl autoscale policy apply . --file policy.json --expect <plan-fingerprint> --json`.
Confira a policy persistida e o fingerprint da próxima execução do scheduler
quando ele estiver ativo. [Contrato](../docs/autoscale-scheduler.md#alteração-explícita-por-repositório).

O autoscale contínuo continua sendo determinístico e governado por RunnerOps; a skill não substitui decisões do planner por “ligar tudo”. Com policy explícita e limites, o planner pode escolher `CREATE_EPHEMERAL` e o controller reconcilia a identidade exata pelo lifecycle one-job existente. `ephemeral create` continua disponível como primitive explícito, mas a skill não o escolhe por conta própria diante de fila.

Para investigar uma decisão persistida, use `runnerctl autoscale explain --decision <decision-id> --json`. O comando recupera a evidência da decisão original enquanto ela estiver retida. Falha de integridade ou de persistência bloqueia ação. [Audit store](../docs/autoscale-audit-store.md)

## Workflow adoption

A skill `runnerops-workflow-adoption` usa a família pública `runnerctl workflow` para as quatro etapas separadas: discovery/audit, adoption com plano e fingerprint somente leitura, reconciliation com evidências e intelligence com OperationalEvidence/review. `workflow adopt --apply` está suspenso. Descoberta inconclusiva permanece visível nos comandos dependentes. O `runnerops-operator` compõe essa skill globalmente; não existem agentes por workflow ou heurísticas novas de autoscale.

## Distribuição gerenciada

Use o plano para conferir o que será instalado e quais destinos precisam de
revisão antes de escrever.

```bash
runnerctl skills plan codex --json
runnerctl skills plan copilot --scope project --project-dir . --skill runnerops-manage-runners --json
runnerctl skills install all --dry-run
```

O contrato `AgentSkillsDistributionPlan` v1 inclui provider, escopo, versão e
revisão do checkout, origem, destino exato e fingerprints SHA-256. Para uma
skill, o fingerprint cobre a árvore de caminhos e bytes. Para o Operator,
cobre os bytes da projeção. Revisão `null` significa UNKNOWN. O fingerprint
do plano vincula a seleção, os hashes, o estado de ownership e as identidades
dos diretórios observados. O plano é somente leitura e retorna 3 se houver
conflito.

| Ação | Condição |
|---|---|
| `ADD` | O destino está livre. Inclui reparo de artefato gerenciado ausente. |
| `KEEP` | O conteúdo gerenciado confere com o registro e com a origem selecionada. |
| `UPDATE` | O destino ainda confere com o registro e há novos bytes na origem. |
| `REMOVE` | Há remoção explícita, alias declarado ou artefato gerenciado que saiu do catálogo. |
| `CONFLICT` | Há conteúdo sem ownership, edição posterior, symlink, redirecionamento, colisão ou estado inconclusivo. |

Escolha o provider e, se desejar, uma única skill ou a projeção
`runnerops-operator`. O catálogo descobre `skills/<name>/SKILL.md` e valida
o nome declarado. O alvo `all` inclui Codex, Copilot e Claude. Solicite
`agents` explicitamente para instalar no destino genérico.

```bash
runnerctl skills install all
runnerctl skills install claude --skill runnerops-manage-runners
runnerctl skills install codex --skill runnerops-operator
```

Uma instalação seletiva pode reconciliar os aliases gerenciados do artefato que
foi selecionado. A reconciliação dos demais artefatos fica para uma instalação
completa. A CLI e o instalador direto usam as mesmas proteções.

### Adoção, remoção e recuperação

Adoção é uma declaração explícita de ownership do snapshot observado. Revise
os arquivos, registre quais edições pertencem ao usuário e obtenha aprovação
para o destino exato. Mesmo quando o conteúdo está igual ao catálogo, o plano
mostra ownership UNKNOWN até haver registro. Adoção grava só o registro.
Versão e revisão do conteúdo adotado ficam desconhecidas.

```bash
runnerctl skills plan copilot --skill runnerops-pr-validation --json
runnerctl skills adopt copilot --skill runnerops-pr-validation   --destination "$HOME/.copilot/skills/runnerops-pr-validation"   --expect "$FINGERPRINT_DO_PLANO"
```

Replaneje depois de adotar. Quando o novo plano mostrar `UPDATE`, revise
a diferença e use o novo fingerprint com `skills install --expect`.
Para remoção explícita, use `skills plan --remove --skill NAME` seguido de
`skills remove --skill NAME --expect SHA256`. Repita provider, escopo e
diretório de projeto em todas as etapas. Um plano desatualizado retorna 3.

Se aparecer `RECOVERY_REQUIRED`, use `runnerctl skills recover <provider>`
com o mesmo escopo e diretório de projeto. O comando verifica os dois lados da
troca e restaura o estado anterior quando a evidência confere. Veja o
[procedimento operacional e a qualificação por cliente](../docs/skills-distribution.md).

## Destinos no nível do usuário

| Destino | Caminho |
|---|---|
| Codex | `~/.codex/skills/<skill>/SKILL.md` |
| GitHub Copilot CLI | `~/.copilot/skills/<skill>/SKILL.md` |
| Claude Code | `~/.claude/skills/<skill>/SKILL.md` |
| Agent Skills genéricas | `~/.agents/skills/<skill>/SKILL.md` |

O destino genérico `~/.agents/skills` é útil para ferramentas compatíveis com a convenção compartilhada de Agent Skills. Ele só é instalado quando `--tool agents` é solicitado, evitando descoberta duplicada em clientes que também examinam seu próprio diretório específico.

## Instalação local por projeto

Para instalar dentro de outro repositório em vez do diretório home:

```bash
./scripts/setup/install-agent-skills.sh \
  --tool copilot \
  --scope project \
  --project-dir ~/projects/example
```

`--tool all` é rejeitado de propósito com `--scope project`, pois alguns agentes descobrem mais de um diretório de skills no nível do projeto. Escolha um destino explícito para evitar descoberta duplicada.

Destinos por projeto:

| Destino | Caminho |
|---|---|
| Codex | `<repo>/.codex/skills` |
| GitHub Copilot | `<repo>/.github/skills` |
| Claude Code | `<repo>/.claude/skills` |
| Agent Skills genéricas | `<repo>/.agents/skills` |

## Contrato de configuração

As skills não contêm inventário de runners específico da máquina.

Elas esperam que a plataforma resolva seu estado local usando:

```bash
RUNNERS_CONFIG=~/.config/actions-runners/runners.conf
RUNNER_DATA_ROOT=~/.local/share/actions-runners/runners
RUNNER_CACHE_ROOT=~/.cache/actions-runners
RUNNER_STATE_ROOT=~/.local/state/actions-runners
RUNNER_BOOT_POLICY=on-demand
```

As skills dependem apenas do comando instalado `runnerctl`; elas não precisam conhecer o diretório onde a plataforma foi clonada.

Para feedback de CI, as skills usam somente a interface pública (`runnerctl ci watch`) e preservam a distinção entre falha de workflow e falha de runner/infraestrutura.

As skills nunca embutem nem persistem registration tokens do GitHub Runner.

## Migração de nomes anteriores

Um alias conhecido sem ownership bloqueia a migração. Adote o alias pelo
caminho exato após revisar seu conteúdo ou mova-o manualmente para fora da
descoberta. O plano de migração remove somente o alias com registro válido e
preserva o conteúdo anterior no backup da transação.

| Nome anterior | Nome atual |
|---|---|
| `start-project-runners-before-pr` | `runnerops-pr-validation` |
| `manage-local-github-runners` | `runnerops-manage-runners` |
| `analyze-ci-workflow-performance` | `runnerops-ci-performance` |

## Compatibilidade

As Agent Skills canônicas vivem somente em `skills/` e devem ser instaladas por `runnerctl skills install ...` ou pelo helper interno `scripts/setup/install-agent-skills.sh`.

Adaptadores específicos de provedor só devem ser introduzidos quando uma ferramenta exigir comportamento que não possa ser expresso pelo `SKILL.md` compartilhado.
