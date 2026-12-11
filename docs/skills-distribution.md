# Distribuição gerenciada de Agent Skills

O catálogo de origem é a árvore `skills/` e a definição canônica do Operator.
A [CLI pública](../skills/README.md) e o instalador direto passam pelo mesmo
planejador e escritor. O wrapper também recusa escritas em checkouts
anteriores ao registro de ownership. A plataforma selecionada continua sendo
a origem dos artefatos.

## Estado local e escrita

Cada diretório de configuração de provider, como `~/.copilot` ou
`<repo>/.github`, tem seu próprio `.runnerops-distribution/ownership.json`.
O registro v1 associa provider, escopo, destino, identidade do artefato,
versão e revisão do checkout quando conhecidas, e fingerprint dos bytes
instalados. Também guarda observações de modos e identidades dos inodes.
Essas observações permitem detectar substituições de arquivos mesmo quando
os bytes continuam iguais. Uma adoção registra a origem como desconhecida.
Em um checkout com mudanças locais, a revisão identifica o HEAD enquanto o
fingerprint identifica o payload efetivo.

A trava exclusiva serializa os instaladores que compartilham a raiz do usuário
ou do projeto. O escritor replaneja sob a trava e verifica a cadeia de
diretórios e os fingerprints antes da troca. Ele usa descritores de diretório
sem seguir symlinks. O staging fica fora dos diretórios de descoberta, no
mesmo filesystem. Em Linux, `renameat2` publica novas entradas sem colisão,
troca atualizações atomicamente e retira artefatos para o staging. Um
filesystem sem as operações atômicas necessárias bloqueia a escrita. Os
diretórios e arquivos são sincronizados antes de confirmar o estado.
A transação é por artefato. Se houver falha em uma seleção com vários
artefatos, os que já foram confirmados aparecem no próximo plano.

Cada atualização ou remoção guarda o conteúdo anterior em
`.runnerops-distribution/txn-*/payload`, com `receipt.json` contendo o destino
e os fingerprints. O diretório local tem permissões privadas e uma regra
local de ignore para Git. Os backups ficam retidos para inspeção e recuperação
manual. Uma operação interrompida pode deixar staging privado para inspeção.

## Recuperação

1. Interrompa novas tentativas de instalação naquele destino. Guarde o plano
   e uma cópia privada do diretório de estado para investigação.
2. Execute `runnerctl skills recover <provider>` no mesmo host e com o mesmo
   escopo e diretório de projeto. O journal vincula o destino ao diretório
   observado e aos estados anterior e preparado. O comando confirma o estado
   anterior ou reverte uma troca que corresponda ao journal.
3. Se a recuperação indicar alteração de destino ou conteúdo, preserve as
   duas cópias e o journal. Compare o caminho ativo e o `payload` com o
   `receipt.json` quando presente. A intervenção depende de decidir quais
   alterações preservar. Se o diretório original tiver sido apenas movido,
   restaure seu caminho e repita `recover`.
4. Execute o plano novamente e confira o estado antes de qualquer escrita.

A trava coordena invocações do RunnerOps. Editores e outros processos podem
gravar em seus próprios descritores durante uma operação. A revalidação
depois da troca detecta divergências observáveis e preserva cópias quando
a recuperação fica ambígua. A confiança do registro depende do usuário e do
filesystem locais. A prova cobre bytes, caminhos, modos e identidade dos
inodes. Atributos estendidos e falha física de armazenamento estão fora da
qualificação.

## Reconciliação da instalação existente

1. Gere planos somente leitura para `codex`, `copilot`, `claude` e `agents`.
   Revise as cópias conflitantes lado a lado com a origem. Compare também
   caminhos e arquivos extras de cada diretório. Identifique a cópia que o
   cliente realmente descobre antes de fazer uma migração de nome.
2. Peça aprovação por destino exato para adotar, preservar externamente ou
   deixar a cópia sob gestão do usuário. Para os destinos ausentes, confirme
   em quais clientes faz sentido adicionar a skill. `all` seleciona Codex,
   Copilot e Claude. O destino genérico `agents` exige seleção explícita.
3. Após aprovação, faça um piloto seletivo. Gere um plano somente para o
   artefato aprovado, adote o fingerprint observado e replaneje. Revise
   qualquer `UPDATE` ou `REMOVE` e aplique com o fingerprint novo. Confira
   o registro, o backup e a descoberta no cliente.
4. Prossiga por destino com os mesmos controles. Mantenha as cópias que
   precisam de integração manual de edições sob gestão do usuário até
   decidir como reconciliá-las.

## Qualificação de descoberta em WSL2

A escrita e a recuperação foram exercitadas em destinos temporários, com
processos concorrentes, troca de diretório e interrupção antes da confirmação
de ADD, UPDATE e REMOVE. As sondagens dos clientes usaram homes e projetos
temporários e fizeram descoberta local, sem invocar modelos.

| Cliente | Estado e evidência |
|---|---|
| Codex CLI 0.172.0 | Skills qualificadas em WSL2. `skills/list` do app-server local encontrou as fixtures em `.codex/skills` e `.agents/skills` de usuário e projeto. Com `CODEX_HOME` alternativo, o app-server encontrou a fixture em `$CODEX_HOME/skills` e continuou encontrando os destinos genéricos. O instalador mantém os destinos originais e retorna conflito para escrita no alvo Codex de usuário com `CODEX_HOME` divergente. A projeção TOML foi validada em disco. [Skills](https://learn.chatgpt.com/docs/build-skills), [subagentes](https://learn.chatgpt.com/docs/agent-configuration/subagents). |
| Codex Desktop e Windows nativo | Descoberta da UI, seleção da projeção e integração com os caminhos do Windows ainda não qualificadas. A consulta ao app-server isolado exercita o processo local do Codex CLI. |
| Copilot CLI 1.0.114 | Skills qualificadas em WSL2. `skill list --json` encontrou fixtures em `~/.copilot/skills`, `.github/skills` e `.agents/skills` nos dois escopos. A projeção foi validada em disco e os caminhos de agentes têm suporte documental. A seleção do Operator na sessão ainda precisa de prova. [Skills](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills), [agentes](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli). |
| Claude Code | Destinos `.claude/skills` e `.claude/agents` suportados pelo instalador e documentados para usuário e projeto. Carregamento ainda não qualificado nesta máquina sem o executável Claude Code. [Skills](https://code.claude.com/docs/en/skills), [subagentes](https://code.claude.com/docs/en/sub-agents). |
| OpenCode 1.19.5 | Suporte parcial observado. `debug skill` encontrou fixtures em `.agents/skills` de usuário e projeto e nos caminhos nativos de skill do OpenCode. `debug agent` retornou ausência do Operator na projeção genérica `.agents/agents`. O RunnerOps oferece o alvo genérico `agents`. [Descoberta de skills do OpenCode](https://opencode.ai/docs/skills/). |
