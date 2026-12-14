# RunnerOps

<p align="center">
  <img src="docs/images/runnerops-banner-green.jpg" alt="RunnerOps — lightweight control for on-demand GitHub Actions runners" width="700">
</p>

**Website:** https://oalangomes.github.io/RunnerOps/

**Release estável atual:** [GitHub Releases](https://github.com/oalangomes/RunnerOps/releases/latest)

**CLI pública:** `runnerctl`

RunnerOps é uma central Linux leve para operar múltiplos runners self-hosted do GitHub Actions com **systemd**, configuração local por máquina e execução **on-demand**.

O repositório contém a plataforma de gerenciamento. O inventário real de runners, caminhos locais e credenciais ficam fora do Git.

## Por que este projeto existe

RunnerOps é duas coisas ao mesmo tempo:

- uma ferramenta open source funcional para operar capacidade local do GitHub Actions;
- um **laboratório público de engenharia** para estudar DevOps, CI/CD, performance, automação e AI Engineering em um sistema real.

O objetivo não é reivindicar originalidade para cada mecanismo. O projeto é usado para **construir, medir, quebrar, corrigir e documentar** problemas reais de infraestrutura e automação, com espaço para explorar:

- lifecycle, systemd e operação de hosts Linux;
- filas, capacidade, concorrência e performance de CI;
- uso de hardware local, custo, energia e trade-offs contra compute hospedado;
- observabilidade, evidência estruturada, recuperação e idempotência;
- automação para pessoas, scripts e coding agents;
- Agent Skills, tool use e análise assistida por IA;
- comparação de modelos locais e remotos quando houver um experimento reproduzível que justifique isso.

Nem todo experimento precisa virar feature. As capacidades efetivamente entregues permanecem descritas no catálogo abaixo e nas releases; ideias de estudo não são apresentadas como funcionalidades existentes.

O control plane também preserva uma fronteira importante: decisões de autoscaling continuam **determinísticas e governadas**. Modelos generativos podem consumir evidência, explicar estado e ajudar na análise, mas não substituem silenciosamente policy, planner ou limites operacionais.

> **Build → measure → explain → improve → document.**

## O que este projeto oferece

- múltiplos runners por repositório;
- ciclo de vida orientado por systemd;
- política on-demand por padrão;
- registro local por máquina;
- cache persistente fora de `_work`;
- operação por runner, grupo ou frota;
- health, doctor, logs e planejamento de migração;
- observabilidade read-only de fila/capacidade e planejamento determinístico de autoscale;
- ativação e provisionamento local governados e opt-in, com crescimento limitado do pool;
- primitive explícito e autoscale governado opt-in para runner ephemeral one-job, com reconciliation e cleanup idempotente;
- audit store local opcional para continuidade de fila e decisões/ações persistidas internamente;
- Cockpit opcional para interface administrativa do host;
- Agent Skills portáveis para Codex, GitHub Copilot CLI, Claude Code e clientes compatíveis.

## Estrutura do repositório

RunnerOps mantém somente as interfaces públicas e os arquivos de projeto na raiz:

```text
runnerops/
├── runnerctl                    # CLI pública estável
├── install.sh                   # bootstrap do checkout
├── src/runnerops/               # runtime Python
│   ├── autoscale/
│   ├── ephemeral/
│   └── operational/
├── scripts/                     # implementação shell por domínio
│   ├── runner/
│   ├── cache/
│   ├── ci/
│   ├── setup/
│   └── systemd/
├── tests/                       # contratos por domínio
├── docs/
├── skills/
├── templates/
└── site/
```

RunnerOps é o produto. `runnerctl` e `install.sh` são as fronteiras públicas;
arquivos sob `src/` e `scripts/` são detalhes de implementação e podem mudar de
local sem alterar os comandos públicos nem o estado da máquina.

## Plataformas suportadas

| Ambiente | Estado |
|---|---|
| Linux x64 + systemd | ✅ suportado |
| Linux arm64 + systemd | ✅ suportado |
| WSL2 com systemd habilitado | ✅ suportado |
| macOS nativo | ❌ fora do escopo |
| Windows nativo | ❌ fora do escopo |

RunnerOps é **Linux + systemd**. WSL2 é apenas um ambiente Linux suportado; macOS exigiria `launchd` e Windows exigiria um backend de Windows Services, ambos fora do escopo atual.

## Catálogo de funcionalidades

Consulte a [matriz de capacidades](docs/capabilities.md) para verificar
maturidade, versão, escopo, permissões e evidências de qualificação.

| Capacidade | Interface pública |
|---|---|
| Versão do wrapper e da plataforma | `runnerctl --version`, `runnerctl version --json` |
| Inicializar a máquina | `runnerctl init` |
| Inventário e grupos | `runnerctl list`, `runnerctl groups` |
| Status e saúde | `runnerctl status`, `runnerctl health`, `runnerctl doctor` |
| Ciclo de vida | `runnerctl start/stop/restart/logs` |
| On-demand / autostart | `runnerctl on-demand`, `runnerctl autostart` |
| Repositório atual | `runnerctl repo .`, `runnerctl ensure .` |
| Visão do repositório | `runnerctl overview .` |
| Registrar runner | `runnerctl add .`, `runnerctl add . --plan` |
| Remover runner | `runnerctl remove <runner> --plan/--yes` |
| Runner ephemeral one-job | `runnerctl ephemeral create/status/reconcile/cleanup` |
| Pacote oficial do runner | `runnerctl package detect/ensure` |
| Aguardar resultado do CI | `runnerctl ci watch .` |
| Descobrir workflows | `runnerctl workflow discover . --json` |
| Simular adoção de workflows | `runnerctl workflow adopt . --profile local-first --plan --json` |
| Reconciliar labels e policy de workflows | `runnerctl workflow reconcile . --policy-evidence policy.json --json` |
| Inteligência CI evidenciada | `runnerctl workflow intelligence . --since 24h --json` (jobs timestamps opcionais via --jobs-evidence) |
| Observar fila/capacidade | `runnerctl capacity .`, `runnerctl autoscale status .` |
| Relatório operacional bounded | `runnerctl report . --since 24h`, `runnerctl report . --since 24h --json` |
| Review AI read-only e grounded | `runnerctl review . --since 24h --provider ollama --model <model>` |
| Planejar autoscale (read-only) | `runnerctl autoscale plan .` |
| Aplicar `START_LOCAL` / `PROVISION_LOCAL` / `CREATE_EPHEMERAL` governados | `runnerctl autoscale run-once .` |
| Agendar autoscale contínuo | `runnerctl autoscale enable .` |
| Histórico/auditoria de autoscale | `runnerctl autoscale history`, `runnerctl autoscale explain` |
| Agent Skills | `runnerctl skills list/install` |
| Autorização de runtime | `runnerctl platform-authorize` |
| Diagnóstico da plataforma | `runnerctl platform-doctor` |
| Ajuda e completion | `runnerctl help <command>`, `runnerctl completion install bash|zsh|fish` |

## Workflow Adoption & Intelligence

A nova família `runnerctl workflow` integra o RunnerOps Operator a workflows GitHub Actions sem substituir o scheduler do GitHub nem o planner/autoscale do RunnerOps. A descoberta usa PyYAML quando disponível e preserva resultados inconclusivos. Use `adopt --plan` para revisão. `adopt --apply` está suspenso enquanto a segurança da rota e a completude são qualificadas. A reconciliação de workflows é somente leitura. Alterações autorizadas de policy passam por [policy plan e apply](docs/autoscale-scheduler.md#alteração-explícita-por-repositório).

Contratos independentes: [Discovery & Audit](docs/workflow-discovery.md), [Adoption](docs/workflow-adoption.md), [Policy Reconciliation](docs/workflow-reconciliation.md) e [Intelligence](docs/workflow-intelligence.md).

## Modelo

```text
humano / agente
      │
      ▼
   runnerctl
      │
      ▼
scripts internos
      │
      ▼
unidade systemd por runner
      │
      ├── ocioso + boot desabilitado   ← padrão on-demand
      └── ativo                        ← quando um job/projeto precisa
```

RunnerOps é o produto; `runnerctl` é sua interface pública estável. Os arquivos sob `src/` e `scripts/` são detalhes de implementação.

## Pré-requisitos

Em uma máquina já preparada, a instalação leva poucos minutos.

Você precisa de:

- Linux x64 ou arm64 com systemd;
- Git;
- GitHub CLI (`gh`);
- Python 3.8+ para `capacity` e a família `autoscale` (somente biblioteca padrão);
- para o audit store e `autoscale run-once`, módulo Python `sqlite3` com SQLite 3.24+; o binário `sqlite3` não é necessário;
- `tar`;
- `sha256sum`;
- `sudo` para setup administrativo e autorização inicial das units systemd; após `runnerctl platform-authorize`, o lifecycle diário é não interativo.

No WSL2, habilite systemd antes de usar a plataforma.

## Início rápido

### 1. Clone

```bash
git clone https://github.com/oalangomes/RunnerOps.git ~/runnerops
cd ~/runnerops
```

Para uma instalação estável, prefira uma tag publicada (`vX.Y.Z`). A branch `master` representa o estado de desenvolvimento entre releases.

### 2. Instale a CLI pública

```bash
./install.sh
```

Isso instala `runnerctl` em `~/.local/bin` e salva a localização do checkout na configuração XDG. Humanos e agentes não precisam saber onde o repositório foi clonado.

Confirme a versão instalada:

```bash
runnerctl --version
```

Depois, inicialize o estado local da máquina:

```bash
runnerctl init
```

Em um terminal humano, `init` mostra progresso curto por fases. Em execução
capturada/não interativa, a saída permanece adequada para automação.

Isso cria, por padrão:

```text
~/.config/actions-runners/config.env
~/.config/actions-runners/runners.conf
~/.local/share/actions-runners/runners/
~/.cache/actions-runners/
~/.local/state/actions-runners/
```

O `config.env` aponta para o estado desta máquina. Configuração, dados, cache e estado de runtime ficam fora do checkout:

```bash
ACTIONS_RUNNERS_HOME="/path/to/runnerops"
RUNNERS_CONFIG="$HOME/.config/actions-runners/runners.conf"
RUNNER_DATA_ROOT="$HOME/.local/share/actions-runners/runners"
RUNNER_CACHE_ROOT="$HOME/.cache/actions-runners"
RUNNER_STATE_ROOT="$HOME/.local/state/actions-runners"
RUNNER_BOOT_POLICY="on-demand"
```

A lista real de runners **não é versionada** e o checkout pode permanecer somente leitura durante a operação normal.

### 3. Autorize o lifecycle não interativo

Para uso por coding agents, CI ou automação local, faça uma autorização **uma única vez**:

```bash
runnerctl platform-authorize
```

Esse setup pode solicitar `sudo`. Ele instala um helper root-owned e uma regra sudoers mínima que permite apenas `start`, `stop` e `restart` de units `actions.runner.*.service`.

Depois disso, operações de runtime como:

```bash
runnerctl ensure .
runnerctl start <runner>
runnerctl stop <runner>
runnerctl restart <runner>
```

não abrem prompt de senha. Se a autorização estiver ausente e uma mutação for realmente necessária, RunnerOps falha imediatamente e orienta executar `runnerctl platform-authorize` em um terminal humano.

Runners que já estão ativos são tratados de forma idempotente: `ensure` não chama `systemctl start` nem consulta `sudo`.

### 4. Registre um runner

Autentique a GitHub CLI uma vez:

```bash
gh auth status
```

Dentro do repositório alvo:

```bash
runnerctl add .
```

Para conferir a resolução sem mutar nada:

```bash
runnerctl add . --plan
```

O comando:

- resolve o `owner/repo` atual e confirma o `nameWithOwner` canônico no GitHub;
- em `--plan`, mostra profile, grupo, labels, nome local, versão e arquitetura resolvidos sem pedir registration token, criar diretórios, instalar systemd ou gravar registry;
- valida systemd e acesso administrativo antes de solicitar qualquer registration token;
- infere um perfil técnico a partir dos arquivos do projeto;
- solicita um registration token de curta duração via `gh`;
- detecta a arquitetura Linux (`x64` ou `arm64`);
- resolve a release oficial mais recente de `actions/runner`;
- baixa o pacote para o cache XDG;
- verifica o digest SHA-256 publicado pelo GitHub;
- registra o runner;
- instala o serviço systemd;
- valida doctor/health.

Se `sudo` exigir autenticação e a execução não tiver terminal interativo, `runnerctl add` falha antes do registro remoto e orienta executar o próprio `runnerctl add` em um terminal humano, ou validar `sudo -v` na mesma sessão que executará o cadastro. O cache de `sudo` não atravessa sessões. Se ocorrer uma falha depois do registro, a CLI reporta o estado como `PARTIAL` ou `INCONCLUSIVE` e informa comandos de recuperação em vez de sugerir repetir `add` às cegas.

Em TTY humano, o cadastro real também mostra progresso por fases (`[1/6]` ...
`[6/6]`). O modo `--plan` e execuções não interativas não recebem essas linhas.

Sobrescritas continuam disponíveis quando necessário:

```bash
runnerctl add . \
  --profile python \
  --group backend \
  --runner-version latest \
  --runner-arch auto
```

O download, a verificação e a configuração do pacote são gerenciados internamente por `runnerctl add`; use a CLI pública em vez de chamar scripts internos.

### 5. Resultado on-demand

Com a política padrão `on-demand`, o registro/migração comprova a sessão com o GitHub e termina com:

```text
state=idle
boot=disabled
policy=on-demand
```

O runner não precisa ficar permanentemente ligado.

## Atualização

`install.sh` copia a CLI pública para `~/.local/bin`. Portanto, atualizar somente o checkout Git pode deixar um `runnerctl` antigo chamando scripts mais novos.

Para atualizar uma instalação que acompanha `master`:

```bash
cd "$(runnerctl platform-home)"
git status --short
git pull --ff-only
./install.sh
runnerctl --version
runnerctl platform-doctor
```

Para mudar para uma release específica, faça checkout da tag desejada e **execute `./install.sh` novamente**:

```bash
cd "$(runnerctl platform-home)"
git fetch --tags
git checkout vX.Y.Z
./install.sh
runnerctl --version
runnerctl platform-doctor
```

Não faça upgrade sobre um checkout com alterações locais sem antes revisá-las.

## Operação diária

Use `runnerctl` como interface pública estável:

```bash
runnerctl list
runnerctl status all
runnerctl health all

runnerctl start my-api
runnerctl stop my-api
runnerctl restart my-api
runnerctl logs my-api
runnerctl logs my-api --lines 100
runnerctl logs my-api --since 30m --follow

runnerctl remove my-api --plan
```

Por grupo:

```bash
runnerctl start group:my-team
runnerctl health group:my-team
```

Para o repositório atual:

```bash
runnerctl ensure .
```

Evite `start all` no uso normal. O modelo recomendado é acordar apenas a capacidade necessária.

`runnerctl logs <runner>` é bounded por padrão e aceita `--lines N`,
`--since DURATION` e `--follow`; `DURATION` usa inteiro positivo com unidade
`s`, `m`, `h` ou `d`, como `30s`, `10m`, `2h` ou `1d`. Em runners systemd, essas
opções são aplicadas ao journal da unit. No backend legado, o comando mostra as
últimas linhas do log local e também o `_diag` mais recente quando disponível;
log vazio ou ausente é reportado explicitamente, e `--since` é sinalizado como
limitação do backend legado em vez de inventar filtro temporal.

Para descobrir flags e exemplos sem abrir a documentação:

```bash
runnerctl help add
runnerctl help logs
runnerctl completion install bash
```

### Aguardar o CI do commit atual

Depois de publicar um push ou PR, o `runnerctl` pode aguardar os workflows associados ao SHA atual:

```bash
runnerctl ci watch .
```

Para agentes e harnesses, use a saída estruturada:

```bash
runnerctl ci watch . --json
```

O watcher correlaciona `owner/repo + SHA`, observa a coorte de execução atual do commit e não altera o lifecycle dos runners. Runs históricos do mesmo SHA ficam fora da decisão; múltiplos workflows pertencentes à coorte atual continuam agregados.

Exit codes:

- `0` — todos os workflows observados concluíram com sucesso, neutral ou skipped;
- `1` — workflow concluído com falha;
- `2` — falha de infraestrutura/acesso ao GitHub;
- `3` — timeout, cancelamento ou resultado inconclusivo.

Por padrão, a espera usa polling moderado e exige duas leituras terminais estáveis antes de declarar sucesso, reduzindo o risco de concluir antes de um segundo workflow aparecer.

Opções principais:

```bash
runnerctl ci watch . --timeout 900 --interval 5
runnerctl ci watch owner/repo --sha <commit-sha> --json
runnerctl ci watch . --pr 123 --json
```

Falha de teste/build **não** é tratada como falha do runner e o watcher não para, reinicia nem remove serviços.

Quando `--pr NUMERO` é usado, o watcher resolve o `head.sha` atual da PR antes de buscar os workflows. `--sha` e `--pr` são mutuamente exclusivos para evitar correlação ambígua.

Em reruns, o `run_attempt` faz parte da correlação. Detalhes de jobs são consultados no endpoint do attempt exato, evitando reutilizar step/job de uma tentativa anterior.

Quando um workflow falha, o payload estruturado também tenta identificar `job`, `step`, runner, grupo e labels associados à falha.

Em timeout com job `self-hosted` ainda em fila, o watcher consulta a capacidade disponível para as labels requeridas:

- nenhum runner compatível online → `kind=infra`, exit `2`, com orientação para `runnerctl doctor/health`;
- runners compatíveis apenas ocupados → continua `inconclusive`, exit `3`;
- runner compatível online ou job já em execução → continua aguardando/termina como timeout inconclusivo.

`startup_failure` do workflow também é classificado como infraestrutura. Nenhum desses diagnósticos executa recuperação automática.

### Observar fila e capacidade

```bash
runnerctl capacity .
runnerctl capacity example/my-api --json
runnerctl autoscale status . --json
runnerctl overview .
runnerctl report . --since 24h
runnerctl report . --since 24h --json
runnerctl review . --since 24h --provider ollama --model qwen3.5:9b
runnerctl review --evidence evidence.json --provider ollama --model qwen3.5:9b --json
```

`overview` compõe a evidência pública de capacidade com a decisão/reason do planner
de autoscale em uma visão humana curta por repositório. Ele é read-only: não inicia
runners, não provisiona, não registra, não altera systemd e não grava audit store.

Os comandos de capacidade consultam a fila do GitHub, os registros de runners e o systemd,
sem iniciar serviços nem gravar estado. O snapshot distingue `available_now`,
`busy_capacity`, `provisioned_idle` e `inconclusive`, e mostra a capacidade que
corresponde às labels de cada job em fila. Runners on-demand inativos e válidos
são capacidade provisionada; runners ocupados não são falha de infraestrutura.

O JSON preserva o `nameWithOwner` canônico e usa `schema_version: 1`. Evidência
ausente ou incompleta permanece explícita; o exit code é `3` nesses casos.

`report` compõe uma visão limitada por período de evidência já existente. O
histórico de auditoria é lido sem mutação; capacidade e métricas do collector
atuais são marcadas separadamente de histórico não persistido. Consulte o
[contrato de OperationalEvidence](docs/operational-evidence.md) para o schema.
Limitações estruturais documentadas da v1 permanecem no JSON, mas não causam
falha: `report` retorna 0 quando toda evidência disponível foi coletada e 3
quando há falha/inconclusão de coleta ou histórico truncado.
Consulte o [contrato de CapacitySnapshot](docs/capacity-snapshot.md) para campos,
permissões de leitura, limites e interpretação. `autoscale` oferece observabilidade,
planejamento read-only e leitura do histórico. As mutações locais governadas são executadas por `autoscale run-once`: `START_LOCAL` para capacidade já provisionada, `PROVISION_LOCAL` para crescimento limitado do pool persistente e `CREATE_EPHEMERAL` para capacidade local descartável one-job quando habilitada explicitamente. `BURST_CLOUD` continua somente planejável e sem execução.

`review` trata o modelo como analista read-only: consome somente
`OperationalEvidence v1`, cita caminhos JSON Pointer existentes e nunca executa
ações. O modo live reutiliza exatamente o builder de `report`; `--evidence`
reproduz um artefato congelado sem nova coleta. Em Ollama, somente endpoint
loopback com `model_info.general.architecture` não vazio confirmado por
`/api/show` dispensa consentimento;
Ollama Cloud e qualquer endpoint não-loopback exigem `--allow-remote` antes do
envio da evidência. Redirects HTTP de providers são sempre rejeitados. O modelo
retorna somente claims estruturados e referências folha; RunnerOps deriva a
prosa, mantém recommendations nulas e representa cada gap por seu reason exato.
Endpoints podem ser definidos por
`RUNNEROPS_OLLAMA_BASE_URL` no `~/.config/actions-runners/config.env`. LiteLLM é
um gateway externo opcional e também exige `--allow-remote` e
`RUNNEROPS_LITELLM_API_KEY`. O modelo é sempre explícito. Veja o
[contrato de AI Operational Review](docs/operational-review.md) para segurança,
configuração, schema e limitações.

### Planejar autoscale sem aplicar

```bash
runnerctl autoscale plan .
runnerctl autoscale plan example/my-api --json
```

O planner combina `CapacitySnapshot`, headroom do host, policy local e evidência
durável do audit store quando necessária. A saída `AutoscalePlan` v1 pode decidir
`WAIT`, `START_LOCAL`, `PROVISION_LOCAL`, `CREATE_EPHEMERAL`, `BURST_CLOUD`, `HOLD`, `BLOCKED` ou
`INCONCLUSIVE`, sempre com reason codes e `policy_fingerprint` explícitos.

A decisão continua **somente um plano**. `autoscale plan` não executa
`start`, não chama `add`, não acessa provider cloud e não grava o SQLite.
Decisões de escala dependentes de tempo usam a duração contínua observada pelo
RunnerOps (`last_seen_queued_at - first_seen_queued_at`); a idade de
`job.created_at` não é usada como relógio de autoscaling.

Política principal:

```properties
RUNNER_AUTOSCALE_QUEUE_THRESHOLD_SECONDS=300
RUNNER_AUTOSCALE_INTERVAL_SECONDS=60
RUNNER_AUTOSCALE_MAX_ACTIVE_LOCAL_RUNNERS=1
RUNNER_AUTOSCALE_LOCAL_PROVISION_ENABLED=false
RUNNER_AUTOSCALE_MAX_LOCAL_RUNNERS=0
RUNNER_AUTOSCALE_LOCAL_PROVISION_PROFILE=
RUNNER_AUTOSCALE_LOCAL_PROVISION_GROUP=
RUNNER_AUTOSCALE_LOCAL_PROVISION_LABELS=
RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_ENABLED=false
RUNNER_AUTOSCALE_MAX_ACTIVE_LOCAL_EPHEMERALS=1
RUNNER_AUTOSCALE_EPHEMERAL_SCALE_OUT_COOLDOWN_SECONDS=30
RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_PROFILE=
RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_LABELS=
RUNNER_AUTOSCALE_MIN_MEMORY_AVAILABLE_MIB=1024
RUNNER_AUTOSCALE_MAX_CPU_PERCENT=
RUNNER_AUTOSCALE_MAX_BURST_RUNNERS=0
RUNNER_AUTOSCALE_COOLDOWN_SECONDS=300
RUNNER_AUTOSCALE_LOCAL_SCALE_OUT_COOLDOWN_SECONDS=30
RUNNER_AUTOSCALE_BURST_ENABLED=false
RUNNER_AUTOSCALE_LABEL_SCOPE=
```

O mesmo conjunto normalizado de evidência + policy produz o mesmo decision ID,
reason codes e JSON. Evidência necessária ausente/contraditória resulta em
`INCONCLUSIVE` (exit `3`) em vez de uma ação otimista. Veja o
[contrato do planner determinístico](docs/autoscale-planner.md).

Após a qualificação inicial da fila, o planner calcula uma capacidade local alvo
limitada pelo máximo do host a partir da pressão que permanece sem capacidade. O
`requested_capacity_delta` expõe esse déficit (por isso pode ser maior que `1`),
mas o controller ainda inicia somente um runner local exato por execução. Entre
`START_LOCAL` consecutivos, o intervalo curto
`RUNNER_AUTOSCALE_LOCAL_SCALE_OUT_COOLDOWN_SECONDS` permite revalidar e drenar
capacidade já provisionada sem enfraquecer o threshold de fila nem o cooldown
mais longo de outras ações.

### Aplicar uma mutação local governada

```bash
RUNNER_AUTOSCALE_ENABLED=true runnerctl autoscale run-once .
RUNNER_AUTOSCALE_ENABLED=true runnerctl autoscale run-once example/my-api --json
```

O controller executa o mesmo planner determinístico e pode aplicar três mutações locais governadas:

- `START_LOCAL` — ativa um runner local exato, já provisionado, saudável e on-demand;
- `PROVISION_LOCAL` — cria no máximo um runner local exato por execução, somente quando provisioning local está explicitamente habilitado, o template é compatível e o pool permanece abaixo de `RUNNER_AUTOSCALE_MAX_LOCAL_RUNNERS`.
- `CREATE_EPHEMERAL` — solicita no máximo um runner local one-job por execução, somente com policy ephemeral habilitada, labels compatíveis e espaço no limite ativo. O lifecycle ephemeral existente mantém cadastro, terminalidade e cleanup.

`BURST_CLOUD` continua sem execução.

Ao chegar a um `START_LOCAL` válido, `run-once` persiste primeiro a decisão e só
então tenta entrar na seção mutante protegida pelo lock do host. Com o lock adquirido,
recarrega policy, coleta um novo `CapacitySnapshot`, atualiza a evidência de fila e
executa novamente o planner. Apenas se policy, decisão, target exato e registration
identity continuarem válidos o controller persiste `planned -> started` e chama o
start existente daquele runner. O sucesso é provado por evidência estruturada local
+ GitHub em um snapshot fresco; `status`/`health` permanecem diagnósticos humanos e
o exit code de `start` isoladamente não prova sucesso.

Em `PROVISION_LOCAL`, a identidade alvo é determinística e persistida antes da mutação. Se a verificação pós-cadastro ficar parcial ou inconclusiva, uma execução posterior reconcilia **o mesmo target** contra evidência local + GitHub em vez de repetir `runnerctl add` às cegas. Capacidade `provisioned_idle` compatível continua tendo preferência por `START_LOCAL` antes de criar outro registro.

Em `CREATE_EPHEMERAL`, decisão e ação de autoscale referenciam o `action_id` exato do lifecycle ephemeral. Ticks repetidos reconciliam a mesma identidade e só concluem a ação de autoscale após `CLEANED`. O limite ativo conta também runners ephemeral solicitados, online, ocupados, terminais e inconclusivos. **Ephemeral runner não significa host ephemeral**: o host persiste; registration, runtime e workdir do runner são descartáveis.

`RUNNER_AUTOSCALE_ENABLED` é `false` por padrão. Desabilitado, `run-once` não
coleta snapshot, não cria SQLite/lock e não toca no lifecycle.

### Agendar autoscale contínuo

```bash
runnerctl autoscale enable .
runnerctl autoscale status .
runnerctl autoscale disable .
```

`enable` instala e ativa um serviço e timer **systemd de usuário** por repositório
canônico. O timer roda a cada 60 segundos por padrão e só agenda o controller
governado já existente como `RUNNER_AUTOSCALE_ENABLED=true runnerctl autoscale
run-once owner/repo --json`. Ele não inicia runners durante o enable, não chama
`ensure .` e não executa scale-in. Cada tick delega a decisão ao mesmo planner/controller governado: pode ativar um runner exato com `START_LOCAL`, provisionar um runner persistente exato com `PROVISION_LOCAL`, solicitar um ephemeral com `CREATE_EPHEMERAL` quando a policy explícita permitir, ou permanecer sem nova capacidade em `WAIT`, `HOLD`, `BLOCKED` e `INCONCLUSIVE`. Ticks posteriores reconciliam ações ephemeral existentes até cleanup. `BURST_CLOUD` continua sem execução.

Defina `RUNNER_AUTOSCALE_INTERVAL_SECONDS` no `config.env` para ajustar a
cadência. O valor deve ser positivo e estritamente menor que
`RUNNER_AUTOSCALE_QUEUE_GAP_SECONDS` (300s por padrão), preservando a
continuidade de observação da fila. `runnerctl ensure .` permanece uma ativação
manual explícita, independente do scheduler.

`autoscale status` preserva os campos de fila/capacidade existentes e acrescenta
`scheduler` no JSON, com estado, unidades, intervalo e próxima execução. Para
inspecionar execuções agendadas, use:

```bash
journalctl --user -u "$(runnerctl autoscale status . --json | jq -r .scheduler.service)" --since 30m
```

Veja o [guia operacional do scheduler](docs/autoscale-scheduler.md).

Veja [o contrato do controller governado](docs/autoscale-controller.md).

### Histórico local de autoscale

```bash
runnerctl autoscale history --since 24h
runnerctl autoscale history --since 24h --json
runnerctl autoscale explain --decision decision-example --json
```

O audit store opcional usa `${RUNNER_STATE_ROOT}/autoscale.db`, cujo padrão é
`${XDG_STATE_HOME:-$HOME/.local/state}/actions-runners/autoscale.db`. Os leitores
não criam o banco. A API Python interna permanece a base de escrita; quando
explicitamente habilitado, `autoscale run-once` usa essa API para continuidade de
fila e lifecycle auditável da ação. `capacity`, `autoscale status` e `autoscale plan`
continuam sem escrita. Banco ausente ou inválido retorna erro explícito nos leitores, inclusive
em JSON.

O histórico mantém `first_seen_queued_at` e `last_seen_queued_at` por episódio de
observações consecutivas. Lacunas, coletas inconclusivas e saída da fila quebram
a continuidade. A duração observada pelo RunnerOps é distinta da idade calculada
por `job.created_at`, que pode incluir dependências e aprovações.

`autoscale plan` não persiste o ID que produz. Portanto, `autoscale explain` só
encontra decisões realmente registradas. Em `run-once`, um `START_LOCAL` acionável
persiste a decisão antes da seção mutante; a ação só nasce depois de lock +
revalidação e registra seu resultado terminal após a verificação.

O schema v1 inclui transações, replay idempotente, limites de crescimento e
retention padrão de 30 dias. Decisões com ações pendentes são preservadas;
saturação que impeça guardar nova evidência retorna erro. Veja
[o contrato e a API do audit store](docs/autoscale-audit-store.md) para configuração,
segurança e exemplos. `platform-doctor` informa a capability opcional sem torná-la
requisito para os comandos tradicionais.

### Remoção segura

```bash
runnerctl remove my-api --plan
runnerctl remove my-api --yes
```

A remoção padrão do runner exato interrompe e desinstala o serviço, valida e remove o registro remoto, remove sua entrada do registro local e **preserva a pasta local**.

Para apagar também a pasta da instância:

```bash
runnerctl remove my-api --yes --delete-dir
```

Para remover apenas da plataforma local e manter o registro no GitHub:

```bash
runnerctl remove my-api --yes --keep-remote
```

`remove` não aceita `all` nem grupos.

## On-demand e autostart

On-demand é o padrão:

```bash
runnerctl on-demand my-api
```

Se uma máquina ou runner realmente precisar ficar sempre disponível:

```bash
runnerctl autostart my-api
```

Em on-demand, `inactive + boot disabled` representa um runner saudável e ocioso.

## Agent Skills

As skills canônicas vivem em:

```text
skills/
├── runnerops-pr-validation/
│   └── SKILL.md
├── runnerops-manage-runners/
│   └── SKILL.md
├── runnerops-ci-performance/
│   └── SKILL.md
└── README.md
```

Confira o plano e instale nos três destinos explícitos de `all`. Solicite `agents` à parte.

```bash
runnerctl skills plan all --json
runnerctl skills install all
```

Ou escolha um:

```bash
runnerctl skills install codex
runnerctl skills install copilot
runnerctl skills install claude
runnerctl skills install agents
```

A skill `runnerops-pr-validation` pode acordar apenas os runners associados ao repositório atual antes de publicar uma PR e, depois da publicação, consumir `runnerctl ci watch` para devolver o estado conclusivo do CI ao agente.

A skill `runnerops-manage-runners` cobre inventário, lifecycle verificado, cadastro/recovery, capacidade provisionada vs disponível agora, operações repo-scoped, remoção governada e leitura estruturada do feedback de CI.

A skill `runnerops-ci-performance` faz análise read-only de arquitetura/performance do GitHub Actions, separando evidência `STATIC`, `OBSERVED` e `ESTIMATED` e evitando recomendar otimizações sem prova.

Veja o [catálogo de Agent Skills](skills/README.md) para instalação seletiva, adoção de cópias existentes, remoção e recuperação.

## Configuração por máquina

Arquivo de exemplo versionado:

```text
runners.conf.example
```

Registro real:

```text
~/.config/actions-runners/runners.conf
```

Formato:

```properties
# name|path|profile|repo|enabled|group
my-api|/home/me/.local/share/actions-runners/runners/my-api|python|example/my-api|true|my-team
```

O grupo é explícito quando informado. Em registros antigos sem a sexta coluna, o fallback é o slug do repositório.

## Cache persistente

`_work` continua sendo workspace descartável.

O cache durável da plataforma fica fora do checkout, sob `${XDG_CACHE_HOME:-~/.cache}/actions-runners`:

```text
~/.cache/actions-runners/
├── packages/       # tarballs oficiais do GitHub Runner, validados por SHA-256
├── shared/
├── tools/          # tool cache compartilhado
└── stacks/         # npm/pnpm/yarn, pip, Gradle/Maven, Pub, Go, NuGet etc.
```

O prewarm de **GitHub Actions** é a exceção: `scripts/cache/prewarm-actions.sh` aquece `<runner>/_work/_actions`, porque essa é a estrutura consumida pelo runner e é específica de cada instância.

O estado de runtime (service env, logs/PIDs legados durante migração) fica sob `${XDG_STATE_HOME:-~/.local/state}/actions-runners`.

Caches podem ser inspecionados com:

```bash
./scripts/cache/cache.sh profiles
./scripts/cache/cache.sh status --profile python
./scripts/cache/cache.sh status --profile node
./scripts/cache/cache.sh status --profile flutter
```

Prewarm:

```bash
./scripts/cache/prewarm-cache.sh python
./scripts/cache/prewarm-actions.sh my-api
```

## Cockpit

Cockpit é opcional e recomendado quando você quer uma interface para serviços, journal, CPU, RAM, disco e processos:

```bash
./scripts/setup/setup-cockpit.sh install
```

Não exponha a porta administrativa diretamente à internet. Para acesso remoto, prefira VPN ou rede privada.

Mais detalhes em [docs/systemd-cockpit-migration.md](docs/systemd-cockpit-migration.md).

## Workflows de exemplo

```text
templates/
├── smart-runner-router.yml
├── flutter-self-hosted.yml
├── node-self-hosted.yml
└── python-self-hosted.yml
```

Os templates não exigem `x64` por padrão, então podem casar com runners Linux x64 ou arm64 que tenham as labels funcionais necessárias. Adicione uma label de arquitetura somente quando o job realmente depender dela.

Adapte labels e política de fallback ao seu repositório. Não trate os templates como autorização para executar código não confiável em runners persistentes.

## Home lab / host dedicado

Um blueprint genérico para notebook, mini PC ou host Ubuntu dedicado está em:

[docs/notebook-central-blueprint.md](docs/notebook-central-blueprint.md)

## Validação

Para usuários, prefira a interface pública:

```bash
runnerctl platform-doctor
runnerctl list
runnerctl health all
```

Para contribuidores, o CI valida sintaxe shell/Python, defaults XDG, instalação e routing do `runnerctl`, plano de remoção governada, contratos de `CapacitySnapshot`, audit store, planner determinístico e controller governado, portabilidade das Agent Skills e ausência de pressupostos específicos da máquina do mantenedor.

A `v0.1.0` foi validada com smoke/E2E real em WSL2 + systemd, incluindo cadastro de runner, execução de workflow self-hosted, remoção governada, checkout em caminho arbitrário e fresh config XDG. A `v0.2.0` repetiu o gate em WSL2 + systemd, comprovando instalação/upgrade, operação on-demand repo-scoped, workflow real em self-hosted runner e o bridge `ci watch` contra GitHub Actions. A `v0.3.0` acrescentou observabilidade de capacidade, audit store, planner determinístico, `START_LOCAL` governado e o novo UX operacional. A `v0.4.0` fechou o próximo boundary local com `PROVISION_LOCAL` governado: em qualificação real, o pool cresceu de 4 para 5, uma verificação inicialmente inconclusiva foi recuperada sem segundo cadastro, o mesmo runner avançou para `START_LOCAL` / `VERIFIED_ONLINE` e consumiu um workload real do GitHub Actions. O gate focado terminou com 133 testes passando, seguido por CI e public portability verdes.

O workflow de `master` também dogfooda o produto em um runner dedicado gerenciado pelo próprio RunnerOps: PRs continuam no GitHub-hosted por segurança, enquanto pushes confiáveis validam identidade local/remota, `platform-doctor`, status/health/plan e o bridge `ci watch` no host real.

## Segurança

- não execute PR externo não confiável em runner persistente;
- não rode runners como root;
- use labels específicas por repositório e capacidade;
- mantenha permissões mínimas no `GITHUB_TOKEN`;
- mantenha registration tokens fora de logs, commits e documentação;
- não exponha Docker socket, bancos ou painéis administrativos à internet;
- use containers ou usuários isolados para código não confiável;
- faça backup de configuração e caches importantes, não de `_work`.

## Documentação

- [Changelog](CHANGELOG.md)
- [CapacitySnapshot](docs/capacity-snapshot.md)
- [Planner determinístico de autoscale](docs/autoscale-planner.md)
- [Controller governado de autoscale](docs/autoscale-controller.md)
- [Audit store de autoscale](docs/autoscale-audit-store.md)
- [Lifecycle local ephemeral one-job](docs/ephemeral-lifecycle.md)
- [Qualificação real do autoscale ephemeral](docs/issue-138-real-host-qualification.md)
- [Qualificação real do lifecycle ephemeral da Issue #120](docs/issue-120-real-host-qualification.md)
- [Processo de release](docs/releasing.md)
- [Agent Skills](skills/README.md)
- [systemd + Cockpit](docs/systemd-cockpit-migration.md)
- [Home lab](docs/notebook-central-blueprint.md)

## Licença

Distribuído sob a licença **Apache License 2.0**. Consulte [LICENSE](LICENSE).

## Estado do projeto

A direção atual é **systemd-first + on-demand + configuração local por máquina**, com observabilidade, decisão determinística e mutação governada separadas em boundaries explícitas.

Como projeto de engenharia, RunnerOps também funciona como um laboratório público: novas ideias devem nascer de uso real, produzir aprendizado ou evidência mensurável e permanecer pequenas o bastante para serem entendidas, testadas e documentadas. Originalidade não é requisito; execução, clareza de trade-offs e capacidade de reproduzir o que foi aprendido são.

A compatibilidade com ciclo de vida legado existe apenas para migração; novas instalações devem usar systemd.
