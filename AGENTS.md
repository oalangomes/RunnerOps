# Orientações para contribuidores e agentes

RunnerOps é o produto deste repositório. `runnerctl` é sua interface pública para gerenciar runners locais self-hosted do GitHub Actions.

## Invariantes arquiteturais

- O repositório Git contém o código da plataforma, não o inventário da máquina.
- Configuração, dados, cache e estado específicos da máquina pertencem a `RUNNERS_CONFIG`, `RUNNER_DATA_ROOT`, `RUNNER_CACHE_ROOT` e `RUNNER_STATE_ROOT`; a operação normal não deve gravar no checkout Git.
- Nunca faça commit de registration tokens, conteúdo do registry local da máquina ou credenciais de runners.
- systemd é a autoridade de ciclo de vida para runners migrados.
- systemd também é a autoridade local do lifecycle ephemeral; PID observado nunca é autoridade de mutação.
- `RUNNER_BOOT_POLICY=on-demand` é o padrão, e um runner inativo/com boot desabilitado pode representar capacidade ociosa saudável.
- `runnerctl` é a CLI pública e estável; scripts internos são detalhes de implementação.
- Planejamento de autoscale permanece separado de mutação: `autoscale plan` é read-only; controller/provisioning precisam de slices explícitas.
- `job.created_at`/`queue_age_seconds` são evidência de origem, não relógio de autoscaling; decisões de threshold usam continuidade observada pelo RunnerOps.
- Prefira Agent Skills neutras de provedor em `skills/<nome>/SKILL.md`.
- Não introduza cópias específicas de provedor, a menos que um cliente não consiga expressar o comportamento pela skill compartilhada.

## Sincronização obrigatória das Agent Skills

As Agent Skills fazem parte da interface operacional do RunnerOps e devem evoluir junto com o produto.

- Nenhuma mudança funcional está completa até que o impacto em `skills/` tenha sido revisado.
- Toda nova capacidade, comando público, mudança de lifecycle, semântica de autoscale/capacity, policy, safety boundary, recovery flow, exit code, feedback de CI ou preferência operacional deve atualizar, na mesma entrega, as skills afetadas e seus contratos.
- Revise explicitamente `skills/README.md`, todos os `skills/*/SKILL.md` relevantes e `tests/skills/test-agent-skills-contracts.sh`.
- Não preserve instruções legadas nas skills quando elas contradisserem o comportamento atual do produto.
- Skills devem consumir as interfaces públicas atuais do `runnerctl`; não devem reproduzir lógica interna do planner/controller nem substituir decisões determinísticas por heurística de LLM.
- Capacidades que ainda sejam primitives explícitos não podem ser descritas nas skills como automação já entregue. O boundary atual deve ficar explícito.
- Quando uma mudança realmente não tiver impacto em comportamento consumível por agentes, registre explicitamente na PR/relatório: `Agent Skills impact: none`, com justificativa concreta.
- Alterações em Agent Skills devem atualizar os contratos correspondentes e executar a validação de skills.
- Em review, trate skill drift como regressão de produto, não como dívida opcional de documentação.

Regra de conclusão:

```text
feature/runtime semantics changed
        ↓
review affected Agent Skills
        ↓
update SKILL.md + skills/README.md when applicable
        ↓
update tests/skills contracts
        ↓
validate
        ↓
only then consider the change complete
```

## Governança de Workflow Adoption

- Use os quatro contratos `runnerctl workflow discover|adopt|reconcile|intelligence`; atualize suas quatro documentações e a skill `runnerops-workflow-adoption` quando esses contratos mudarem.
- Discovery, adoption plan e reconciliation são read-only. `workflow adopt --apply` está suspenso. Preserve os bloqueios de rota e de evidência inconclusiva.
- Em estado UNKNOWN/INCONCLUSIVE, não infira que um runner atenderá à fila, nem remova o bloqueio usando `ensure .`.
- Policy mutation continua sob o contrato público separado da issue #144; jamais editar scheduler snapshots ou env internos em nome de reconciliação.
- Intelligence usa OperationalEvidence/review com permissões de provider explícitas e sem decisão de escala por IA.

## Disciplina de mudança

- Mantenha exemplos públicos genéricos; não adicione nomes de usuário, hostnames ou projetos do mantenedor.
- Prefira o slug do repositório como grupo padrão; agrupamentos específicos de projeto pertencem à configuração local da máquina.
- Não expanda o ciclo de vida legado baseado em PID. Novas capacidades operacionais devem usar systemd/journal/Cockpit.
- Preserve registrations existentes e diretórios locais de runners, a menos que a mudança trate explicitamente de migração ou remoção.

## Validação

Para mudanças em shell:

```bash
mapfile -d '' shell_files < <(find scripts tests -type f -name '*.sh' -print0)
bash -n runnerctl install.sh scripts/systemd/runnerops-systemctl "${shell_files[@]}"
```

Para mudanças em capacity/autoscale:

```bash
python3 -B -m py_compile $(find src/runnerops -type f -name '*.py' -print)
python3 -B tests/capacity/test-capacity-contracts.py
python3 -B tests/capacity/test-capacity-bom-contract.py
python3 -B tests/autoscale/test-autoscale-audit-contracts.py
python3 -B tests/autoscale/test-autoscale-planner-contracts.py
```

Para mudanças de autoscale:

```bash
python3 -B tests/capacity/test-capacity-contracts.py
python3 -B tests/autoscale/test-autoscale-audit-contracts.py
python3 -B tests/autoscale/test-autoscale-planner-contracts.py
python3 -B tests/autoscale/test-autoscale-controller-contracts.py
python3 -B tests/autoscale/test-autoscale-scheduler-contracts.py
```

Para mudanças de lifecycle ephemeral:

```bash
python3 -B -m py_compile $(find src/runnerops/ephemeral -type f -name '*.py' -print)
for test_file in tests/ephemeral/*.py; do python3 -B "$test_file"; done
for test_file in tests/ephemeral/*.sh; do bash "$test_file"; done
```

Para Workflow Adoption & Intelligence:

```bash
python3 -B -m unittest discover -s tests/workflows -p 'test_*.py' -v
runnerctl workflow discover .github/workflows/pages.yml --json
runnerctl workflow adopt .github/workflows/pages.yml --profile hosted --plan --json
runnerctl workflow reconcile .github/workflows/pages.yml --json
```

Para Agent Skills:

```bash
bash tests/skills/test-agent-skills-contracts.sh
./scripts/setup/install-agent-skills.sh --list
./scripts/setup/install-agent-skills.sh --tool all --dry-run
```

Ferramentas locais opcionais de navegação de código podem ser usadas quando instaladas, mas não são pré-requisitos para contribuir com este repositório.
