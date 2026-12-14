---
name: runnerops-workflow-adoption
description: Govern RunnerOps GitHub Actions workflow discovery, planned runner adoption, read-only policy reconciliation, and evidence-grounded CI intelligence without bypassing the autoscale planner.
---

# RunnerOps Workflow Adoption

Verify `runnerctl help workflow` on the selected platform. When available, use `runnerctl version --json` to check version evidence. A null `platform_revision` leaves the checkout revision UNKNOWN, including when the declared versions match.

Use `runnerctl` as the public interface. The RunnerOps Operator composes this
skill with `runnerops-ci-performance` and `runnerops-manage-runners`.

## 1. Discovery & Audit (read-only)

    runnerctl workflow discover . --json

Inspect status, fingerprint, triggers, job runner_kind/labels/needs and diagnostics.
Dynamic expressions, matrix expansion, reusable workflows, unverified groups and
unsupported structure remain UNKNOWN. Validate any proposed
workflow changes with GitHub Actions before merge.

## 2. Adoption plan (read-only)

    runnerctl workflow adopt . --profile local-first --plan --json
    runnerctl workflow adopt . --profile hosted --plan --json
    runnerctl workflow adopt . --profile hybrid --job ci.yml:test --plan --json

A plan is a review artifact. Never fabricate the fingerprint, silently choose
self-hosted for untrusted PR events, or edit a job that the plan marks blocked.
Inconclusive discovery blocks adoption plans, including selected jobs.
`workflow adopt --apply` is suspended until #147 qualifies repository identity,
route authorization, safety and completeness. Review the plan as a proposal.

## 3. Policy Reconciliation (read-only)

    runnerctl workflow reconcile . --json
    runnerctl workflow reconcile . --policy-evidence policy.json --repository owner/repo --json

The evidence file must be explicitly provided and versioned, and is not proof
of live effective scheduler state. UNKNOWN is the correct response when public
policy evidence is absent. Inspect `runnerctl autoscale policy show . --json` to verify policy origin, drift and the scheduler evidence for this repository. The inspection result has its own schema. Reconciliation consumes its documented policy-evidence formats. Do not edit env files, scheduler units or call
autoscale run-once to solve a configuration mismatch. Canonical policy
show/plan/apply is tracked separately in #144.

## 4. Intelligence (read-only, AI opt-in)

    runnerctl workflow intelligence . --since 24h --json
    runnerctl workflow intelligence --evidence evidence.json --json
    runnerctl workflow intelligence --evidence evidence.json --jobs-evidence jobs.json --json
    runnerctl workflow intelligence --evidence evidence.json --provider ollama --model MODEL --json

Replay uses bounded supplied evidence. Observe `workflow_structure.status`
separately from observed CI signals and preserve discovery gaps. The existing reviewer
handles consent and provider security. Any remote model transmission requires
explicit --allow-remote. Never turn a finding into a runner action.

## Non-negotiables

- Discovery does not run workflow contents.
- Keep adoption previews read-only during the apply suspension.
- Policy reconciler does not pretend #144 is already delivered.
- Never use start all, ensure . or direct ephemeral create to fix queue pressure.
- Never alter autoscale policy or labels from LLM-generated guesses.
- Preserve UNKNOWN/PARTIAL/INCONCLUSIVE honestly and verify postconditions.
