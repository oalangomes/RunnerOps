# Changelog

Mudanças relevantes do RunnerOps e de sua CLI pública `runnerctl` são registradas aqui.

O projeto segue versionamento SemVer enquanto a API pública amadurece. Em versões `0.x`, mudanças incompatíveis continuam sendo evitadas e devem ser explicitadas quando inevitáveis.

## Unreleased

## v0.7.0 — 2026-12-14

### Added

- Inspeção, planejamento e aplicação de policy por repositório com revisão por fingerprint e atestação do scheduler.
- Recuperação explícita do lifecycle ephemeral por job oficial quando o BUSY ficou entre observações.

### Changed

- Publicação por PR protegida com tag anotada após a validação do SHA integrado.
- Persistência da evidência completa da fila no AuditStore v3. A investigação #105 manteve o coletor atual.

[Notas da release](docs/release-notes.md).

## v0.6.0 — 2026-10-15

### Changed

- Manual minor release requested for the governed ephemeral capacity and agent-native operations milestone.

## v0.5.0 — 2026-09-29

### Added

- `runnerctl report [owner/repo|.] --since DURATION [--json]` introduces **OperationalEvidence v1**, a bounded read-only report over current capacity plus available autoscale/audit history. Missing historical capabilities, runtime failures and truncation remain explicit as incomplete evidence instead of being filled in by inference.
- `runnerctl review` introduces **OperationalReview v1**, a read-only AI analysis layer over canonical OperationalEvidence. The command supports explicit Ollama and LiteLLM providers, frozen-evidence replay, bounded structured output, exact evidence references and deterministic RunnerOps-owned metadata.
- review privacy/grounding guards include explicit model/provider selection, remote opt-in, canonical evidence hashing, strict JSON Pointer validation, bounded findings/unknowns, fail-closed malformed output handling and secret-bearing-field checks.

### Changed

- RunnerOps runtime code is now organized under `src/runnerops/`, internal shell implementation under `scripts/`, and tests by subsystem under `tests/`. The stable public boundaries remain `runnerctl` and `install.sh`; existing runner registry/state locations, systemd identities and autoscale contracts are unchanged.
- the capacity collector keeps the safe performance work from #105: process-local canonical repository caching, bounded parallel jobs queries, one bounded retry, call/timing instrumentation and scheduler headroom visibility.
- project documentation and the public site now state the dual role explicitly: RunnerOps is both a working local GitHub Actions runner control plane and a public engineering lab for reproducible systems/AI/DevOps experiments.
- release publication is now automated after a merged PR reaches green master CI: PATCH by default, optional MINOR/MAJOR override, a second CI gate for the generated release commit, and tag/GitHub Release publication only after that exact release commit validates.

### Fixed

- persistent jobs-list caching introduced during #105 experimentation was removed after adversarial review showed that unchanged workflow-run metadata cannot safely prove an unchanged jobs collection. Every CapacitySnapshot again refreshes jobs for each discovered active run, preventing stale empty evidence from suppressing queued work.
- the new package runtime reasserts `<platform>/src` in `PYTHONPATH` after machine configuration is loaded, while preserving user paths and avoiding duplicate RunnerOps entries.
- self-hosted dogfood now qualifies the exact workflow checkout instead of relying on an installed CLI that may lag behind the branch under test, and accepts documented exit code 3 for valid read-only inconclusive evidence.

### Security

- OperationalReview remains outside the control plane: model output cannot start/stop/provision runners, call planner/controller actions, execute tools or write the autoscale audit store.
- LiteLLM and non-local Ollama use require explicit remote acknowledgement before evidence is sent; credentials and raw provider responses are not rendered as review output.

### Validation

- OperationalEvidence and OperationalReview are covered by focused contract suites plus the existing capacity/autoscale/runner contracts.
- OperationalReview was dogfooded with configured local Ollama using both frozen and live evidence.
- the repository-layout migration was qualified through hosted validation and read-only self-hosted dogfood against real host state using the current checkout, including package routing for capacity/autoscale/report commands.

## v0.4.0 — 2026-09-23

### Added

- `PROVISION_LOCAL` passa a ser uma mutação local governada e **opt-in**, executada por `runnerctl autoscale run-once` somente quando pressão qualificada, headroom do host, template explícito e limites de pool permitem crescimento. Cada execução cria no máximo um runner e reutiliza o caminho seguro existente de `runnerctl add`.
- provisioning local ganha policy própria: `RUNNER_AUTOSCALE_LOCAL_PROVISION_ENABLED`, `RUNNER_AUTOSCALE_MAX_LOCAL_RUNNERS` e template explícito de profile, group, labels, prefixo, versão e arquitetura. O tamanho total do pool fica separado de `RUNNER_AUTOSCALE_MAX_ACTIVE_LOCAL_RUNNERS` e participa do `policy_fingerprint`.
- o planner seleciona slots determinísticos pelo menor nome livre (`<prefix>-01`, `<prefix>-02`, …), registra evidência de tamanho/máximo do pool, scope qualificado, labels do template e target exato, e mantém `START_LOCAL` como preferência quando capacidade matching já está provisionada e ociosa.
- o controller persiste e reconcilia ações `PROVISION_LOCAL` com o mesmo lock/replan/audit boundary usado pelo autoscaler. Uma ação que já cruzou para `started` nunca repete `runnerctl add` às cegas após falha parcial, outcome inconclusivo ou restart do processo.
- contratos end-to-end cobrem `PROVISION_LOCAL -> provisioned_idle -> START_LOCAL`, delta maior que um com apenas uma criação por tick, restart sem duplicate add, isolamento de capability scopes e limites independentes de capacidade ativa/pool.

### Fixed

- autoscale exact provisioning não aceita o auto-incremento útil do fluxo humano de `runnerctl add`: apply usa target imutável, `configure-runner.sh` recusa colisão e reserva a pasta exata atomicamente. Uma corrida após o preview pode consumir um registration token de curta duração já emitido, mas não registra silenciosamente outro nome como `<target>-2`.
- reason code `LOCAL_POOL_AT_MAX` no caminho novo passa a representar o limite real de registros locais, em vez de ser usado como sinônimo do teto de runners ativos.

### Safety

- provisioning continua desabilitado por padrão e não executa `BURST_CLOUD`, scale-in, batch provisioning, `ensure .` ou escolha de template por LLM.
- o sucesso de `PROVISION_LOCAL` exige observação fresca do target exato como registro local saudável `provisioned_idle`; o start desse runner permanece uma ação posterior e independente.

## v0.3.0 — 2026-09-16

### Added

- `runnerctl autoscale run-once [owner/repo|.] [--json]` introduz a primeira mutação governada do autoscaler, opt-in via `RUNNER_AUTOSCALE_ENABLED=true` e limitada a um `START_LOCAL` exato. O controller persiste a decisão antes da seção mutante, serializa por host, revalida policy + evidência com um novo `CapacitySnapshot`, correlaciona a mesma registration identity e só considera sucesso após verificação estruturada local + GitHub; `PROVISION_LOCAL` e cloud continuam sem execução.
- `runnerctl autoscale plan [owner/repo|.] [--json]` adiciona um planner determinístico e read-only com `AutoscalePlan` v1, reason codes estáveis e decisões `WAIT`, `START_LOCAL`, `PROVISION_LOCAL`, `BURST_CLOUD`, `HOLD`, `BLOCKED` ou `INCONCLUSIVE`; a slice não inicia/provisiona runners, não chama provider e não grava decisões no audit store.
- política do planner usa configuração local/env para threshold observado de fila, limite local, headroom de memória/CPU, cooldown, burst e escopo de labels; o mesmo conjunto normalizado de evidência + policy produz o mesmo decision ID e JSON.
- audit store local e opcional de autoscale com SQLite via biblioteca padrão do Python, schema/migration v1, observações consecutivas de fila, decisões imutáveis, ações correlacionadas e transições idempotentes. Retention e limites de crescimento são configuráveis; registros não incluem snapshots brutos ou diagnósticos livres.
- `runnerctl autoscale history [--since DURATION] [--json]` e `runnerctl autoscale explain --decision ID [--json]` consultam o histórico sem criar ou modificar o banco em `RUNNER_STATE_ROOT/autoscale.db`.
- duração de fila observada pelo RunnerOps usa `first_seen_queued_at`/`last_seen_queued_at` e interrompe continuidade em lacunas, falhas de coleta e saída da fila; `job.created_at` permanece apenas evidência de origem.
- `runnerctl capacity [owner/repo|.] [--json]` e `runnerctl autoscale status` adicionam observabilidade read-only de fila e capacidade com `CapacitySnapshot` v1, preservando identidade canônica, labels, estados local/remoto e evidência inconclusiva sem mutação.
- `runnerctl overview [owner/repo|.]` adiciona uma visão read-only curta por repositório, compondo fila, capacidade, runners e decisão/reason do planner de autoscale sem nova semântica de planejamento.
- `runnerctl add [owner/repo|.] --plan` mostra a resolução de repositório, profile, grupo, labels, nome local, versão e arquitetura sem solicitar registration token e sem mutar filesystem, systemd ou registry.
- `runnerctl --help` passa a organizar comandos por categoria e `runnerctl help <command>` documenta exemplos/flags dos comandos públicos principais.
- `runnerctl logs <runner|group:<group>|all>` aceita `--lines N`, `--since DURATION` e `--follow`, preservando saída bounded por padrão e a distinção entre journal systemd e diagnostics legados.
- `runnerctl completion <bash|zsh|fish>` gera completion simples e `runnerctl completion install <bash|zsh|fish>` instala nos diretórios padrão do shell sem dependência externa.
- a capacidade opcional usa Python 3.8+ somente com biblioteca padrão; `platform-doctor` reporta essa capability sem torná-la requisito para os comandos tradicionais do RunnerOps.

### Fixed

- mensagem de primeiro uso de `runnerctl add` quando `sudo` não está disponível de forma não interativa agora orienta executar o cadastro em um terminal humano e explicita que `sudo -v` só vale na mesma sessão, mantendo a garantia de não solicitar registration token antes do preflight administrativo.
- leitura local de `.runner` em `CapacitySnapshot` aceita UTF-8 com ou sem BOM, alinhando a correlação de capacidade ao formato observado no GitHub Actions runner real.
- `runnerctl init` passa a proteger `RUNNER_STATE_ROOT` com modo `0700`, inclusive ao reaplicar a configuração sobre um diretório existente, garantindo compatibilidade entre o fluxo oficial de inicialização e o audit store privado.
- `runnerctl ensure .` deixa de chamar `systemctl start` para runners systemd já ativos; o caminho passa a ser idempotente e não solicita sudo quando nenhuma mutação é necessária.
- lifecycle runtime (`ensure/start/stop/restart`) deixa de abrir prompt interativo de sudo: mutações usam autorização one-time via `runnerctl platform-authorize` e falham rápido quando ela não existe.
- lifecycle systemd desconhecido/query-error continua fail-safe e não dispara mutação privilegiada.
- `runnerctl add`, `runnerctl start`, `runnerctl restart` e `runnerctl remove` passam a fechar com resumos humanos acionáveis de sucesso, parcialidade, inconclusão ou falha, incluindo próximo passo limitado quando há recuperação.
- `runnerctl init` e o fluxo mutável de `runnerctl add` exibem progresso curto por fases apenas em TTY humano, sem poluir `--plan`, JSON ou execução não interativa.

### Security

- novo helper root-owned restringe runtime privilegiado a `start|stop|restart` de units `actions.runner.*.service`; não há `NOPASSWD: ALL` nem acesso arbitrário a `systemctl`.

### Validation

- o controller governado de `START_LOCAL` foi validado em dogfood controlado de host real, incluindo persistência da decisão/ação, revalidação antes da mutação, verificação de postcondition e ausência de ativação duplicada.
- o workflow completo de validação do `master` passou após a entrega das melhorias de UX, incluindo contratos hosted, GitHub API smoke e RunnerOps self-hosted dogfood.
- `PROVISION_LOCAL` e `BURST_CLOUD` permanecem deliberadamente sem execução nesta release; a v0.3.0 fecha somente o boundary de capacidade já provisionada.

## v0.2.2 — 2026-09-08

### Fixed

- `runnerctl logs` do backend legado passa a mostrar conteúdo bounded do log local, sinalizar vazio/ausente e incluir automaticamente o `_diag` mais recente quando disponível.
- consultas de lifecycle systemd deixam de converter falha de observação em `STOP`, `idle=true` ou `OK`; estado não observável passa a ser explícito como unknown/query-error.
- o start do backend legado agora aguarda um settle curto, exige evidência do processo do runner (PID isolado não basta), limpa PID stale e retorna erro quando a ativação morre imediatamente.
- `runnerctl add` faz preflight de systemd/sudo antes de solicitar registration token, evitando registro remoto quando a instalação systemd já é sabidamente inviável.
- o cadastro preserva o `nameWithOwner` canônico do GitHub no registry, mantendo comparações de repositório case-insensitive.
- falhas pós-registro passam a expor estados `PARTIAL` / `INCONCLUSIVE` com recuperação explícita, evitando retries cegos de `runnerctl add`.

### Changed

- `runnerops-manage-runners` passa a distinguir capacidade provisionada/ociosa de capacidade disponível agora, exige status/health após start/restart, prefere operações repo-scoped/exatas e trata `PARTIAL`, `INCONCLUSIVE` e lifecycle unknown sem retries cegos.
- Agent Skills passam a usar namespace `runnerops-` para melhorar descoberta manual: `runnerops-manage-runners`, `runnerops-pr-validation` e `runnerops-ci-performance`.
- o installer migra somente os nomes legados conhecidos correspondentes ao instalar uma skill renomeada, evitando descoberta duplicada.

### Validation

- o release gate #64 passou no host real WSL2 + systemd: lifecycle truthfulness, start de runner exato com confirmação `online` no GitHub, preflight de sudo antes do registro remoto, persistência canônica de `nameWithOwner`, provisioning temporário e limpeza governada.
- `runnerctl ci watch` foi validado contra um workflow real e classificou corretamente uma falha de step como `kind=ci`, sem atribuí-la a runner/infraestrutura.
- diagnósticos do backend legado permaneceram cobertos por contratos focados; não havia runner legado no host do release gate.

## v0.2.1 — 2026-09-08

### Changed

- o produto e o repositório público passam a se chamar **RunnerOps**; a CLI pública permanece `runnerctl` para preservar o contrato existente.
- clone, README e portability guard passam a usar a URL canônica do RunnerOps.
- nenhum namespace XDG, contrato de runtime ou comando público foi renomeado.

## v0.2.0 — 2026-09-08

### Added

- `runnerctl ci watch` para correlacionar GitHub Actions por repositório + SHA ou PR, com saída humana/JSON e exit codes estáveis.
- diagnóstico de falha de CI separado de falha de infraestrutura/runner no CI feedback bridge.
- suporte a reruns/`run_attempt`, jobs, steps e identificação de runner/group/labels no feedback estruturado.
- Agent Skill `analyze-ci-workflow-performance`, read-only por padrão e baseada em evidências `STATIC`, `OBSERVED` e `ESTIMATED`.
- contratos automatizados para `runnerctl`, routing/lifecycle, runner package, CI watch e Agent Skills.
- smoke real do CI feedback bridge contra a API do GitHub Actions em pushes para `master`.
- `runnerctl --version` como identidade explícita da CLI instalada.

### Fixed

- `runnerctl ci watch` ignora runs históricos de um SHA reutilizado e mantém a decisão restrita à coorte de execução atual.

### Changed

- a skill pre-PR pode consumir `runnerctl ci watch` depois da publicação para devolver o estado conclusivo do CI ao agente.
- a skill de gerenciamento local passou a documentar e consumir o feedback estruturado do CI.
- documentação de instalação/upgrade agora deixa explícito que `install.sh` deve ser executado novamente após atualizar o checkout.
- validação de release passa a distinguir a evidência histórica da v0.1.0 da prova exigida para uma release nova.

## v0.1.0

Primeira release pública do `runnerctl`.

A tag `v0.1.0` permanece imutável no commit original da release.