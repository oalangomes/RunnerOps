## RunnerOps v0.7.0 — Policy por repositório e encerramento da Fase 2

### Entregas

- `runnerctl autoscale policy show`, `plan` e `apply` distinguem a policy desejada, o snapshot persistido e o fingerprint observado pelo scheduler. O apply exige o fingerprint vigente e preserva cadência e enablement. O tick em curso pode concluir com a policy que já carregou. O tick seguinte lê o snapshot publicado. As quotas por repositório são limites sobre recursos físicos compartilhados. [#161](https://github.com/oalangomes/RunnerOps/pull/161) · [#163](https://github.com/oalangomes/RunnerOps/pull/163)
- O lifecycle ephemeral grava o ID numérico da configuração antes do primeiro start. Quando o BUSY ficou entre observações, a recuperação explícita pode comprovar o job realmente atribuído pelo GitHub, com identidade exata, saída local e ausência remota. O cleanup revalida as evidências e o diretório pertencente à ação. [#165](https://github.com/oalangomes/RunnerOps/pull/165)
- O AuditStore v3 preserva a fila completa que fundamentou cada decisão. A investigação do coletor concluiu **KEEP_EXISTING**. Um recuo do relógio civil de 21,234 s em relação ao monotônico produziu uma decisão inconclusiva sem fingerprint avaliado. [#162](https://github.com/oalangomes/RunnerOps/pull/162) · [#105](https://github.com/oalangomes/RunnerOps/issues/105)
- Releases passam por PR protegida. A publicação só cria a tag anotada e o release depois da validação hospedada e do dogfood no mesmo SHA integrado. [#164](https://github.com/oalangomes/RunnerOps/pull/164)

### Limitações e início da Fase 3

A qualificação residual do coletor depende de backlog real acionável e fica fora do caminho crítico. A ação histórica de FetchCore fica pendente por falta de identidade numérica durável no recibo. Sua recuperação excepcional exige atestação independente e revalidação. [#105](https://github.com/oalangomes/RunnerOps/issues/105) · [Evidência histórica](https://github.com/oalangomes/RunnerOps/issues/120#issuecomment-7708522001)

O spike de Scale Sets permanece em **DEFER**. A Fase 3 começa pela descoberta de workflows em leitura, seguida da reconciliação de policy com origem, idade e escopo explícitos. O smoke registrou que a interface atual de reconciliação ainda recusa o formato canônico de `autoscale policy show`. `workflow adopt --apply` permanece suspenso. [#156](https://github.com/oalangomes/RunnerOps/issues/156) · [#146](https://github.com/oalangomes/RunnerOps/issues/146) · [#148](https://github.com/oalangomes/RunnerOps/issues/148)
