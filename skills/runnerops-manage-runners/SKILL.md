---
name: runnerops-manage-runners
description: Manage RunnerOps capacity through runnerctl using read-first, capacity-first semantics. Use for inventory, exact lifecycle, autoscale, provisioning, ephemeral one-job lifecycle, diagnosis, removal, CI recovery, or boot policy. Prefer governed autoscale or exact-runner operations over broad repository/group/fleet activation.
---

# RunnerOps Manage Runners

Use `runnerctl` as the stable public interface for lifecycle and provisioning.

Do not discover or call RunnerOps internal scripts under `scripts/` directly. Use `runnerctl` as the public interface. Do not call `svc.sh` or `systemctl` directly.

Read-only GitHub CLI/API calls are allowed only when remote runner registration/status must be verified and RunnerOps reports the remote state as inconclusive. Never use them to bypass `runnerctl add` or manually obtain a registration token.

## Check the installed version

Run `runnerctl version --json` in the same shell that will perform the operation. With an older CLI, use `runnerctl --version` and treat the selected platform version as unknown unless independently verified. A mismatch, missing evidence, or an unavailable command blocks claims about installed capabilities. Report the discrepancy and verify the intended version before a mutation. Use the [RunnerOps capability matrix](https://github.com/oalangomes/RunnerOps/blob/master/docs/capabilities.md) for the contract and qualification criteria. Read an installation mismatch as diagnostic evidence; upgrades require separate intent. A null `platform_revision` leaves the checkout revision UNKNOWN, including when the declared versions match.

## Platform check and host bootstrap

A new RunnerOps machine must be bootstrapped explicitly and safely before repository operations.

```bash
command -v runnerctl
runnerctl init
runnerctl platform-doctor
```

If `runnerctl` is missing, report that the platform CLI must be installed from the RunnerOps checkout with `./install.sh` and then re-run initialization.

For a fresh host, confirm the local runtime configuration explicitly before mutating anything:

```bash
RUNNERS_CONFIG=~/.config/actions-runners/runners.conf
RUNNER_DATA_ROOT=~/.local/share/actions-runners/runners
RUNNER_CACHE_ROOT=~/.cache/actions-runners
RUNNER_STATE_ROOT=~/.local/state/actions-runners
RUNNER_BOOT_POLICY=on-demand
```

Treat this as configuration evidence, not a silent rewrite. Never edit policy silently and never assume a machine is ready just because the repo has been cloned.

For runtime lifecycle, RunnerOps is intentionally non-interactive. If `platform-doctor` reports:

```text
runtime_privileges=not-authorized
```

do **not** invoke `sudo runnerctl ...`, `sudo systemctl ...`, or attempt to obtain credentials. Report that a human must run the one-time setup:

```bash
runnerctl platform-authorize
```

This human gate is required before lifecycle operations that need systemd authority. Never automate `sudo`.

After explicit authorization, validate access and repository readiness:

```bash
gh auth status
gh repo view owner/repo --json nameWithOwner
runnerctl overview .
runnerctl capacity . --json
runnerctl autoscale status . --json
runnerctl autoscale plan . --json
```

If GitHub access is unavailable or the repository is not reachable, the host is not ready; do not proceed to broad activation. Never expose or paste registration tokens. If the user asks for host bootstrap, keep the config local and explicit rather than copying a machine-specific registry into the repository.

## Inventory and health

```bash
runnerctl list
runnerctl groups
runnerctl status all
runnerctl health all
```

For one runner:

```bash
runnerctl status <runner>
runnerctl health <runner>
runnerctl doctor <runner>
runnerctl logs <runner>
```

Under on-demand policy:

- `active + boot disabled` = healthy and available now;
- `inactive + boot disabled` = healthy provisioned capacity, currently idle;
- `failed` = unhealthy;
- `state=unknown`, `boot=unknown`, `observation=query-error` or missing lifecycle evidence = inconclusive, never healthy by assumption.

`runnerctl doctor` proves the checks it actually reports: local runner structure, lifecycle observability, cache configuration and required commands in PATH. Do not paraphrase that as full functional integrity of Git, Python, package managers or the remote runner.

## Repository scope

For the current repository, inspect before mutating:

```bash
runnerctl overview .
runnerctl capacity . --json
runnerctl autoscale status . --json
```

If a manual mutation is actually required, prefer one exact runner:

```bash
runnerctl start <runner>
```

`runnerctl ensure .` remains available as a broad repository-scoped activation override, but it is not the default. Use it only when the user explicitly intends to activate all enabled runners mapped to the repository.

Groups are operational groupings and are **not guaranteed to be repository-scoped**. A shared group may contain runners mapped to different repositories.

Do not use this by default:

```bash
runnerctl start group:my-team
```

Use a group only when the user explicitly intends to operate that whole group after its membership has been inspected.

Never use `runnerctl start all` unless the user explicitly asks for the whole fleet.

## Start and restart verification

After every explicit start or restart, verify the result:

```bash
runnerctl start <runner>
runnerctl status <runner>
runnerctl health <runner>
```

or:

```bash
runnerctl restart <runner>
runnerctl status <runner>
runnerctl health <runner>
```

Do not declare an activation successful from the start command alone.

If the user explicitly requests `runnerctl ensure .`, the command performs repository-scoped start plus status/health validation for the matched runners. Do not reinterpret that convenience boundary as capacity planning.

## Boot policy

Prefer on-demand for local development runners:

```bash
runnerctl on-demand <runner>
```

Use autostart only when the user explicitly wants always-on capacity:

```bash
runnerctl autostart <runner>
```

## Register a new runner

For the current repository:

```bash
runnerctl add .
```

Or an explicit repository:

```bash
runnerctl add owner/repo
```

Optional overrides:

```bash
runnerctl add . \
  --profile python \
  --group backend \
  --labels python,backend,local-runner \
  --name backend-runner
```

`runnerctl add` resolves the canonical GitHub `nameWithOwner`, preflights systemd/admin access before requesting a registration token, and passes the short-lived token internally through stdin. Never ask the user to paste or expose a token when this flow is available.

With the default on-demand policy, a successful registration normally finishes as healthy idle capacity:

```text
backend=systemd
state=inactive
boot=disabled
policy=on-demand
```

That means **provisioned**, not necessarily **available now**.

### If add reports PARTIAL

If the command reports a state such as:

```text
[PARTIAL] ... phase=systemd-migrate
```

do **not** repeat `runnerctl add`.

Follow the recovery commands emitted by RunnerOps. The normal recovery path is:

```bash
runnerctl doctor <runner>
runnerctl migrate <runner>
runnerctl status <runner>
runnerctl health <runner>
```

### If add reports INCONCLUSIVE

If the command reports:

```text
[INCONCLUSIVE] ... remote-registration=unknown
```

do **not** blindly repeat `runnerctl add`.

Inspect the local runner with `runnerctl list` / `runnerctl doctor <runner>`. If the remote registration still must be determined, use a read-only GitHub query and verify whether the reported GitHub runner name already exists before attempting any new registration.

Never interpret an inconclusive provisioning phase as either success or absence.

## Governed autoscale and ephemeral capacity

Read the repository scope and current evidence first:

```bash
runnerctl autoscale status . --json
runnerctl autoscale plan . --json
runnerctl autoscale history --since 24h --json
runnerctl autoscale explain --decision <decision-id> --json
```

Use recorded observation continuity to establish pressure. GitHub job age is context. Use `runnerctl autoscale policy show . --json` for policy provenance and drift. Treat the persisted snapshot and shell projection as separate evidence. An observed effective fingerprint is scoped to the reported systemd invocation. Preserve unknown runtime policy when that proof is unavailable. `WAIT` means keep observing. For `HOLD` or `BLOCKED`, report the reason and the evidence or policy condition. Treat `INCONCLUSIVE` as missing proof. Enable a scheduler only when the user explicitly asks for that change.

For an authorized repository policy change, use a versioned JSON file with
the exact repository and intended fields. Inspect the change before applying it.

```bash
runnerctl autoscale policy plan . --file policy.json --json
runnerctl autoscale policy apply . --file policy.json --expect <plan-fingerprint> --json
runnerctl autoscale policy show . --json
runnerctl autoscale plan . --policy-source managed --json
```

Use the reviewed plan fingerprint. On stale or inconclusive results, inspect
the snapshot and receipt before reapplying. For an active scheduler, verify
the next invocation's evaluated fingerprint. Policy application preserves
scheduler enablement and makes no capacity request.

When the user explicitly asks for an immediate governed autoscale evaluation and the existing policy authorizes it, use:

```bash
RUNNER_AUTOSCALE_ENABLED=true runnerctl autoscale run-once . --json
```

The deterministic planner may select `START_LOCAL`, opt-in bounded `PROVISION_LOCAL`, or opt-in bounded `CREATE_EPHEMERAL`. The controller applies at most one new local mutation per iteration and reconciles the exact persisted ephemeral lifecycle on later ticks. Inspect `runnerctl autoscale plan . --json` and `runnerctl autoscale explain --decision <decision-id> --json` when tracing a decision. Do not select an ephemeral runner from queue evidence yourself. The retained decision contains immutable queue evidence from its own observation. Treat audit persistence or integrity failures as inconclusive and preserve the decision and action identities during recovery.

Verify the outcome against the exact target and record the evidence:

- `START_LOCAL`: confirm the expected runner and registration, then check status, health and GitHub visibility when the job needs it.
- `PROVISION_LOCAL`: confirm the exact registration and healthy `provisioned_idle`. A later eligible decision may make it available.
- `CREATE_EPHEMERAL`: follow the persisted `action_id`, with workload evidence, terminal state and cleanup checked separately.
- For incomplete results, preserve the original action and repository, and use the public status or reconcile path with authorization where it mutates. Do not replay registration or select a new target because confirmation is missing.

For a diagnosis spanning CI, capacity, and autoscale, use `runnerctl report . --since 24h --json` when available. Report qualification by requirement, revision, scope, window, and evidence using the capability matrix rubric. Keep aggregate and per-action outcomes distinct.

RunnerOps also exposes an explicit one-job ephemeral lifecycle:

```bash
runnerctl ephemeral create .
runnerctl ephemeral status <action-id>
runnerctl ephemeral reconcile <action-id> [--job-id ID]
runnerctl ephemeral cleanup <action-id>
```

Use `runnerctl ephemeral reconcile <action-id> --job-id ID` only for an
`INCONCLUSIVE_TERMINAL` action that missed BUSY. Use the completed job actually
assigned by GitHub to the exact runner. The planner candidate is queue
evidence. A missing durable runner ID or contradictory GitHub or systemd
evidence keeps the action pending. Cleanup revalidates identity and ownership.

`ephemeral create` remains an explicit primitive for a direct user request or controlled qualification. Automatic ephemeral capacity requires `RUNNER_AUTOSCALE_LOCAL_EPHEMERAL_ENABLED=true`, a positive active limit, an explicit profile and compatible labels. Only the planner selects `CREATE_EPHEMERAL`; use `autoscale run-once` under explicit intent or the enabled scheduler to invoke that governed boundary. Never call `ephemeral create` merely because queue pressure exists.

For an existing ephemeral action, preserve the exact `action_id`: never retry by creating a different action after an uncertain registration. Prefer `status` / `reconcile`, and only perform cleanup when the lifecycle has proven terminality.

## Provisioned versus available capacity

Infer the requested completion criterion from the user's intent.

If the user asked only to:

- create a runner;
- register a runner;
- configure a runner;

then healthy `inactive + boot disabled + on-demand` is a valid completion state.

If the user asked to:

- add capacity now;
- support the current queue;
- reduce/descongest CI backlog;
- make another runner available;
- help currently queued jobs;

then idle provisioning is **not** enough.

After registration/recovery, start the exact new runner and verify it:

```bash
runnerctl start <runner>
runnerctl status <runner>
runnerctl health <runner>
```

When immediate remote availability is part of the request, also confirm that GitHub reports the runner online before declaring completion. A busy runner is still available capacity that is currently executing work.

## Diagnose stale registration

If a runner starts and immediately dies:

```bash
runnerctl status <runner>
runnerctl health <runner>
runnerctl logs <runner>
```

If GitHub reports that the registration was deleted, do not repeatedly restart or recreate it without first establishing the intended recovery path.

## Remove a runner

Removal is intentionally single-runner and confirmation-gated.

Always preview first:

```bash
runnerctl remove <runner> --plan
```

Verify that the plan names the exact runner, repository, path and systemd unit the user intends to remove.

If the user explicitly requested removal and the target is unambiguous:

```bash
runnerctl remove <runner> --yes
```

Default removal:

- stops the exact runner;
- uninstalls its local systemd unit;
- validates the remote GitHub runner id/name before deletion;
- removes the remote registration when it still exists;
- removes only that registry entry;
- preserves the local runner directory.

Delete the local directory only when the user explicitly requests that too:

```bash
runnerctl remove <runner> --yes --delete-dir
```

For a local detach that intentionally preserves the GitHub registration:

```bash
runnerctl remove <runner> --yes --keep-remote
```

Never use `all` or `group:<group>` with removal. Never infer a destructive target from a repository name when multiple runner instances exist.

## CI feedback

Use the public watcher when the user asks to wait for or diagnose GitHub Actions associated with a published commit or PR:

```bash
runnerctl ci watch . --json
runnerctl ci watch . --pr <number> --json
runnerctl ci watch owner/repo --sha <sha> --json
```

Interpret exit codes strictly:

- `0` — CI success;
- `1` — CI/workflow failure;
- `2` — GitHub access or runner/infrastructure failure;
- `3` — timeout, cancellation or inconclusive result.

A CI failure does not authorize restarting, removing or recreating a runner. Use the returned `workflow`, `job`, `step`, `run_attempt`, runner metadata and `diagnosis` to decide whether the problem is code, workflow or infrastructure.

For a known PR, prefer `--pr <number>` so the watcher resolves the current server-side head SHA. On reruns, trust the reported `run_attempt` and do not reuse stale details from an older attempt.

## Agent Skills

```bash
runnerctl skills list
runnerctl skills plan codex --json
runnerctl skills install codex --skill runnerops-manage-runners --expect <reviewed-fingerprint>
```

Use the planned scope for any approved installation. Preserve UNKNOWN
ownership and local edits. For a reviewed legacy artifact, obtain explicit
approval for its exact destination and follow the adoption procedure. Replan
before updating any adopted content. Use `runnerctl skills recover` for a
pending journal in the same provider and scope. The [distribution contract](https://github.com/oalangomes/RunnerOps/blob/master/docs/skills-distribution.md)
covers migration, backups, and client discovery.

## Reporting

Keep routine reports compact, but make the completion criterion explicit:

```text
Local runner:
- repo: owner/Project
- runner: project-2
- backend: systemd
- policy: on-demand
- boot: disabled
- lifecycle: active | idle | failed | unknown
- capacity: available-now | provisioned-idle | unavailable | inconclusive
- GitHub: online | offline | busy | unknown
```

Do not claim remote health from local checks alone.

## Prohibitions

- Never expose registration tokens.
- Never invoke `sudo runnerctl`, `sudo systemctl` or interactive privilege escalation to unblock runtime lifecycle; use the one-time human `runnerctl platform-authorize` setup.
- Never repeat `runnerctl add` merely because a previous add returned PARTIAL or INCONCLUSIVE.
- Never treat UNKNOWN/query-error lifecycle state as healthy idle capacity.
- Never start a shared group when governed autoscale or exact-runner operation satisfies the request.
- Never use `runnerctl ensure .` as the default repository operation; it is an explicit broad activation override.
- Never start all runners unless explicitly requested.
- Never call `runnerctl ephemeral create` merely because a queue exists; automatic ephemeral scaling belongs to the deterministic planner/controller, not the agent.
- Never enable the entire fleet at boot by default.
- Never delete a runner merely because it is idle.
- Never bypass `runnerctl` with internal scripts unless the task explicitly concerns platform development.
- Never claim CI success from an inconclusive watcher result.
- Never restart/remove a runner merely because a CI step failed.
