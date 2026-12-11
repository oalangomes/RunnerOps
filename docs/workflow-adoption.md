# Workflow Adoption — #147

    runnerctl workflow adopt . --profile local-first --plan --json
    runnerctl workflow adopt . --profile hosted --plan --json
    runnerctl workflow adopt . --profile hybrid --job ci.yml:test --plan --json

O plano é somente leitura. Inclui perfil, seleção, fingerprints do conteúdo e
do plano, diagnóstico da descoberta, blockers e sugestões por arquivo/job/linha.
O perfil `hosted` sugere `ubuntu-latest`. `local-first` sugere
`[self-hosted, Linux, X64, local-runner]`. `hybrid` limita essa sugestão
aos jobs explicitamente selecionados. As labels são presets de simulação.
A autorização e a adequação da rota exigem validação própria.

Um inventário inconclusivo bloqueia o plano, inclusive com `--job`. Para
rotas locais, gatilhos externos ou não reconhecidos, isolamento sem revisão e
plataformas hosted não padrão também bloqueiam a sugestão. O fingerprint muda
com o conteúdo, perfil ou seleção e serve à revisão da proposta.

## Suspensão do apply

O comando `workflow adopt --apply` retorna exit 2 com
`ADOPTION_APPLY_SUSPENDED`, inclusive com fingerprint atual e `--yes`. O
bloqueio acontece antes de qualquer escrita.

Para reativar, #147 deve qualificar identidade do repositório, workflow/ref e
job, autorização da rota por labels/grupo, confiança do código e completude da
descoberta. São necessários testes de validação do YAML, alterações
concorrentes e recuperação de falhas parciais. Fingerprint e consentimento
continuam sendo requisitos para uma futura mutação.

Exit 0 indica plano pronto para revisão. Exit 3 indica plano bloqueado.
Exit 2 indica entrada inválida ou apply suspenso.

    python3 -B -m unittest tests.workflows.test_adoption
