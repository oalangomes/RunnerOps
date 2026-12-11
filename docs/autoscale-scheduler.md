# Continuous autoscale scheduler — Issue #102

`runnerctl autoscale enable [owner/repo|.]` creates a deterministic pair of
**systemd user** units for the canonical GitHub repository. The timer contains no
autoscale policy or runner mutation logic. It only schedules the governed boundary:

```text
systemd --user timer
        -> runnerctl autoscale run-once owner/repo --json
        -> deterministic planner + governed controller
```

The service receives `RUNNER_AUTOSCALE_ENABLED=true`, the operator's HOME/XDG
paths, RunnerOps platform home, runtime configuration and GitHub CLI context. It
is never a root service.

Depending on explicit policy and fresh evidence, one scheduled invocation may:

- activate one exact existing runner with `START_LOCAL`;
- provision one exact bounded local runner with `PROVISION_LOCAL`;
- request one exact one-job local runner with opt-in `CREATE_EPHEMERAL`;
- make no mutation for `WAIT`, `HOLD`, `BLOCKED` or `INCONCLUSIVE`;
- plan `BURST_CLOUD` without executing it.

The timer also reconciles existing governed ephemeral actions. A terminal
lifecycle proceeds through the existing bounded cleanup to `CLEANED`; repeated
ticks preserve the same action ID and never infer job completion solely from a
process exit or remote disappearance. The scheduler policy file captures the
ephemeral opt-in, limit, cooldown, profile and labels at enable time.

## Operator flow

```bash
runnerctl autoscale enable .
runnerctl autoscale status .
runnerctl autoscale disable .
```

`enable` resolves `nameWithOwner`, updates the per-repository units in
`${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user`, reloads the user manager and
enables/starts the timer. It rejects root execution so scheduled work stays with
the normal RunnerOps operator user. Repeating it is safe. It schedules future
controller invocations; it does not itself start or register a runner.

`disable` stops and disables only that timer. It leaves runner registrations,
runner directories and `RUNNER_BOOT_POLICY` unchanged, and does not stop active
runner jobs. Repeating it is safe. Unit files are retained so a later `enable` can
reactivate the same deterministic scheduler identity.

`status` retains the CapacitySnapshot shape and adds scheduler state:

```json
{
  "scheduler": {
    "enabled": true,
    "active": true,
    "interval_seconds": 60,
    "service": "runnerops-autoscale-…service",
    "timer": "runnerops-autoscale-…timer",
    "next_run": "…"
  }
}
```

## Cadence and safety

The default `RUNNER_AUTOSCALE_INTERVAL_SECONDS` is 60 seconds. It must be a
positive integer strictly below `RUNNER_AUTOSCALE_QUEUE_GAP_SECONDS`, whose
default is 300 seconds. This keeps scheduled observations frequent enough to
maintain RunnerOps-owned queue/pressure continuity. GitHub `job.created_at`
remains provenance, not the autoscaling clock.

The scheduler does not duplicate:

- queue qualification;
- planner policy;
- host/pool limits;
- capability-scope matching;
- controller lock;
- fresh revalidation;
- exact target selection;
- provisioning/lifecycle recovery;
- verification or audit receipts.

Those remain controller responsibilities. One tick can perform at most one local
mutation, even when the planner reports `requested_capacity_delta > 1`.

## Provisioning through the timer

Local pool growth requires its own explicit policy in addition to the scheduler:

```properties
RUNNER_AUTOSCALE_LOCAL_PROVISION_ENABLED=true
RUNNER_AUTOSCALE_MAX_LOCAL_RUNNERS=4
RUNNER_AUTOSCALE_LOCAL_PROVISION_PROFILE=python
RUNNER_AUTOSCALE_LOCAL_PROVISION_GROUP=my-project
RUNNER_AUTOSCALE_LOCAL_PROVISION_LABELS=self-hosted,Linux,X64,python,local-runner
RUNNER_AUTOSCALE_LOCAL_PROVISION_NAME_PREFIX=my-project-auto
```

Without that policy, the timer cannot create local runner registrations.

When provisioning is justified, the controller creates at most one deterministic
pool slot through the existing safe `runnerctl add` boundary. The created runner
remains on-demand/idle. If pressure persists, a later tick may independently
produce `START_LOCAL` for that exact registration.

No automatic scale-in is implemented. `runnerctl ensure .` remains a separate
manual repository-wide activation override; continuous autoscale neither calls nor
requires it.

## Diagnostics

Use the service name reported by status:

```bash
runnerctl autoscale status .
runnerctl autoscale status . --json
journalctl --user -u runnerops-autoscale-<repository>-<id>.timer --since 30m
journalctl --user -u runnerops-autoscale-<repository>-<id>.service --since 30m
```

The scheduled controller's JSON result is written to the user journal. Durable
audit records remain the source of queue evidence, decisions and action outcomes.

## Inspeção somente leitura de policy

Use `runnerctl autoscale policy show [owner/repo|.] [--json]` para examinar uma
policy por repositório. O comando lê o origin Git, uma identidade já registrada
pelo scheduler ou os metadados de repositório no GitHub. Com identidade local
comprovada, toda a inspeção é local. O comando só consulta a API para resolver
uma identidade que ainda não pôde comprovar. A leitura funciona sem consultar
fila ou inventário de runners.

O resultado `AutoscalePolicyInspection` usa `schema_version: 1`:

| Campo | Evidência |
|---|---|
| `desired` | Reservado para uma fonte canônica de policy desejada por repo. Neste incremento, o RunnerOps ainda não possui essa fonte. |
| `persisted_snapshot` | Última captura feita por `autoscale enable` no arquivo do scheduler. A leitura valida a identidade e os campos escritos pelo scheduler. Arquivos legados com campos ausentes são sinalizados sem presumir defaults. |
| `shell_projection` | Policy normalizada do ambiente desta invocação, após a configuração geral e os overrides do chamador. As variáveis de um snapshot gerenciado são excluídas dessa projeção. |
| `effective` | Fingerprint da policy de decisão avaliada na invocação identificada pelo systemd. Se o serviço já liberou o ID, o comando busca o último resultado da mesma unidade no journal do boot atual. Valores normalizados só são exibidos se uma fonte inspecionada tiver o mesmo fingerprint. O timestamp indica quando essa invocação reportou a avaliação. |
| `scheduler` | Estado observado de habilitação e atividade do timer, atividade e identidade de execução do serviço e intervalo do timer quando o systemd o fornece em formato reconhecido. Estado indisponível usa `null`. |
| `drift` | Relações `match`, `different` ou `unknown` para as evidências comparáveis. A comparação entre snapshot e shell inclui configurações de agendamento e auditoria. O fingerprint observado só comprova os inputs normalizados do planner naquele tick. |
| `evidence_gaps` | Motivos estáveis para origens ausentes, identidade incerta, estado não comprovável ou cobertura parcial. |

`version` identifica o contrato usado para interpretar cada fonte. A versão da
captura em formato `scheduler_env` é reconhecida pelos campos emitidos pelo
scheduler. A CLI reutiliza o fingerprint do planner, com prefixo `sha256:`.
O journal fornece evidência histórica de uma invocação, mesmo se o timer estiver
inativo no momento da leitura. O campo `invocation_source` informa se o ID
veio do manager ou do último resultado do boot atribuído à unidade. Um tick ainda em andamento, um controller legado
ou uma invocação cujo journal foi perdido podem deixar `effective` desconhecida.

A saída usa código 0 quando a inspeção local está disponível, inclusive se não
há snapshot e os estados de timer e serviço são conhecidos. O código 2 sinaliza
policy ou settings inválidos. O código 3 sinaliza evidência inconclusiva, por
exemplo identidade não resolvida, snapshot legado/inacessível, estado do
systemd indisponível ou timer ativo sem avaliação atestada. Use os campos de
cada fonte e as lacunas para interpretar o resultado.

O comando lê o snapshot como dados, aceita somente os campos emitidos pelo
scheduler e mostra apenas valores normalizados. A resposta omite arquivos
brutos, mensagens de erro externas e dados de credencial identificados. Plan e
apply da família `autoscale policy` serão entregues em incrementos próprios.
