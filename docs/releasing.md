# Processo de release do RunnerOps

O versionamento passa por uma PR de release para `master`. A revisão normal,
as regras da branch e a validação do novo SHA continuam valendo. Uma PR de
produto pode sugerir `release:minor` ou `release:major` como indicação para
o responsável pelo próximo corte. Escolha o bump conforme o conteúdo do
release, com PATCH como caso padrão.

## Preparar a PR

Use um checkout de desenvolvimento atualizado em `origin/master`. Em uma
branch de release, gere e revise o diff de identidade.

```bash
python3 -B .github/scripts/release-version.py --bump patch --manual
python3 -B tests/release/test-release-version.py
git diff --check
```

O helper também aceita `minor` e `major`, e pode registrar a PR de origem com
`--pr-number` e `--pr-title`. Faça commit, publique a branch e abra uma PR
normal com o título exato `chore(release): vX.Y.Z [release-publish]`, usando
a versão retornada pelo helper. A revisão da PR inclui a validação hospedada.

O helper atualiza a versão do `runnerctl`, seu contrato de versão, a
identidade no site e o changelog. Os workflows de Pages e validação leem
a versão da árvore em teste. Os links para o último release publicado
resolvem pelo GitHub, inclusive enquanto uma nova versão está em revisão.

## Publicar o SHA validado

Depois do merge da PR de release, o push em `master` dispara **Validate
runner platform**. **Publish RunnerOps release** recebe a conclusão desse
workflow e usa o SHA exato do push. O publicador exige o run bem-sucedido
do repositório de origem, presença do commit na história atual de
`master` e aprovação do gate hospedado e do dogfood self-hosted no
mesmo run e attempt. Ele ainda verifica a PR de release associada ao SHA
exato e a concordância entre título, changelog e `runnerctl --version`.

O publicador grava uma tag anotada apenas para o commit comprovado. Ele
confere o alvo remoto antes de criar o GitHub Release e usa `--verify-tag`.
A automação de Pages é independente e valida seus próprios artefatos.
O token do workflow é usado para ler a evidência e publicar tag e release.

Um push de produto validado termina sem tarefa de versionamento. O
publicador não abre PRs, não grava em `master` e não redispacha a validação.
Isso evita voltar do workflow de publicação para um novo ciclo de bump.

## Recuperar publicação parcial

Reexecute o workflow de publicação do run original após corrigir a falha.
Uma tag existente no mesmo SHA é reutilizada para concluir o release.
Uma tag com outro alvo bloqueia a operação. Se uma versão posterior já
estiver tagueada, a automação bloqueia a publicação atrasada. O grupo de
concorrência serializa publicações e preserva a execução em andamento.
Tags publicadas são imutáveis.

Opcionalmente, prepare `docs/release-notes.md` com a versão no cabeçalho.
Sem notas para a versão exata, o publicador solicita notas geradas pelo
GitHub.

## Escolha de automação

A adaptação mantém o helper e o contrato SemVer atuais. A preparação
ocorre com a identidade normal do autor da PR. O token do workflow fica
restrito à publicação após validação. O repositório pode continuar com
a criação automatizada de PRs desabilitada.

Release Please automatiza a abertura de PRs de release a partir de
Conventional Commits, permite atualizar arquivos extras e pode deixar o
GitHub Release a cargo de outro gate com `skip-github-release`. Para este
repositório, a adoção precisaria acomodar o histórico e a política atual
de bumps, configurar os arquivos extras e resolver a criação de PRs e
a aprovação dos checks do bot. O gate externo de validação do SHA
continuaria necessário. [Release Please](https://github.com/googleapis/release-please-action) ·
[Arquivos extras](https://github.com/googleapis/release-please/blob/main/docs/customizing.md) ·
[Eventos do token do GitHub Actions](https://docs.github.com/en/actions/concepts/security/github_token)
