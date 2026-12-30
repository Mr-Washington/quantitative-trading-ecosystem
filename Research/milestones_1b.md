# Project 1b milestones

Durable build order for Project 1b. Project 1 milestones 1–8 stay in [milestones.md](milestones.md). This document records the approved local hardening plan. Each milestone is done only when its completion check is true. Stop at each review point.

The [exchange rulebook](exchange-rulebook.md) remains the source of truth for market rules. This document does not change those rules. Settled Project 1b decisions are listed below. They govern controller, observation, replay, and measurement work. They do not add fees, position limits, auctions, min/max quantity values, or a latency model.

Related: [future milestones](future-milestones.md), [architecture](architecture.md), [data models and invariants](data-models-and-invariants.md), [Market](../Market/README.md).

## Constraints

- Local only. The local Python engine stays the correctness reference. AWS waits.
- Matching stays deterministic ordinary code. No language model in matching, the book, the gateway, or the ledger.
- A language model, when used, stays in the participant layer.
- Strategy research, market-maker policies, multi-seed P&L, and LLM research loops stay later work.
- FIFO quantity decrease stays. Quantity increase stays cancel-and-new.
- Each stage is reviewable on its own. Stop after each stage.

## Done when

A multi-strategy local scenario runs, replays, and explains itself, and the later service-split boundaries are written down. Latency hooks record clocks. They do not add a latency model.

## Settled decisions

### Stage 1

1. **Replay gate.** The gate is config and seed, plus feed rebuild. The same parameters and seed must reproduce the same result. Event history and the event log are both acceptable for reconciliation when they produce the same result. Event-log reconstruction is not a separate gate.
2. **Session length.** The default session length stays the YAML value. The replay gate may use a 1000 ms session.
3. **LULD on the gate.** The gate has no dedicated LULD sequence. Existing unit tests still cover decided LULD rules.

**LULD far-side and through-band repricing.** An incoming limit outside the band is repriced to the band: a buy below the lower band goes to the lower band, and a sell above the upper band goes to the upper band. Through-band incoming reprice stays. A limit already resting before a band change stays at its working price when that price is now on the far side. When the band shifts, a resting buy above the new upper band is repriced down to the upper band, and a resting sell below the new lower band is repriced up to the lower band, keeping time priority. If the band later includes the original limit, restore that original limit. The invariant checker fails a resting buy above the current upper band or a resting sell below the current lower band, and does not fail a resting far-side price left alone after a band change.

The invariant checker is approved. The named-scenario replay gate is approved and must be configurable for different named scenarios.

### Stage 2

4. **Scripted roles and agents.** Keep the scripted roles as a fallback. Add a multi-participant layer that uses placeholder strategies. Each participant has an agent that makes its decisions.
5. **Observation.** Participants see a rebuild from snapshot plus increments. Each participant keeps its own order-book view, updated incrementally as new market messages arrive. A wake exposes that participant’s private state. Other participants’ state stays hidden. The simulation may know each participant’s own `fundamental_value`. A participant may know what LULD fields exist, such as the band range, and is notified of LULD only by a market message, such as a market pause.
6. **Wake actions.** A wake may submit new orders, cancel existing orders, decrease quantity, increase quantity as cancel-and-new, or any combination of these.
7. **Account YAML.** Participants use default account values. Each participant’s account creation is represented by a separate YAML. Tests may change those account values as needed. This is a local test config, not a new general market rule.
8. **Direct scheduler enqueue.** Keep direct scheduler enqueue for tests, LULD deadlines, and the scripted fallback. Participant agents act only on wake. FIFO stays.

Milestones 2.1 and 2.2 follow those decisions. Milestone 2.3 strategies must be AI agents. On a wake, an agent receives a prompt, configuration parameters, that participant’s account parameters, and a market snapshot, and returns a decision in a set format. The same seed reproduces a 2.3 run only if the agent decisions are themselves deterministic, or if those decisions are recorded and replayed. No model vendor or API is chosen here.

### Stage 3

9. **Note path.** Write `Research/process-boundaries.md`. The note describes a later process split. It does not perform one.

### Stage 4

10. **Latency hooks.** Time these: amount of time awake, time to submit, cancel, or modify an order, and time to publish snapshots. Write the timings under `Market/experiments/output/<scenario>/`. Latency differences between runs must not affect whether the replay gate passes.

## Stage 1 — Invariant and replay gate

Stop after this stage. Do not start the multi-strategy controller until this gate is reviewed.

### Milestone 1.1 — Shared invariant checker

**Description.** One checker that a finished local run can call. It reports whether accounting, book, matching, and market-data invariants from the rulebook and [data models and invariants](data-models-and-invariants.md) hold.

**Scope.** Add a checker that a run can fail on. Cover remaining quantity, fill quantity, trade-to-executed reconciliation, cash and position offsets, rejected orders leaving the book unchanged, cancel of a live order, repeated cancel rejection, FIFO quantity decrease, cancel-and-new quantity increase, an uncrossed resting book, limit-only residuals, no empty price levels, ledger open orders matching the book and reserves, feed rebuild matching the live book, and LULD through-band working prices: a resting buy must not sit above the current upper band, and a resting sell must not sit below the current lower band. A resting far-side price left alone after a band change is allowed. The checker inspects state and history. It does not trade.

Out of scope: fees, position limits, auctions, min/max quantity values, strategy P&L, AWS, a dedicated LULD gate sequence, any new trading rule, and pass/fail thresholds on accepted orders, rejected orders, or cancel counts.

**Completion check.** A pytest module runs the checker on a short deterministic run and on one hand-built violation of each checked invariant. The violation cases fail. The valid run passes.

**Review stop.** Read the invariant list and the checker. Confirm that every check restates a decided rule, including FIFO decrease and cancel-and-new increase. Confirm that no new market behavior was added. Stop here if the list should change before it is wired to named scenarios.

### Milestone 1.2 — Named scenario replay gate

**Description.** A configurable gate over named scenarios. The default named set is `baseline`, `low_liquidity`, `heavy_submission`, `occasional_cancels`, and `partial_fill_bursts`. Each chosen scenario replays from the same parameters and seed to the same result, feed rebuild matches the live book, and the invariant checker reports no violation.

**Scope.** Wire the 1.1 checker into a named-scenario path that can take a configurable list of scenario names. Reconcile with event history or with the event log when either produces the same result. Keep the YAML session length as the default. Allow the replay gate to use a 1000 ms session. Do not add a dedicated LULD sequence. Do not require event-log reconstruction as a separate gate. Extend `run_scenario.py` so a named run prints the invariant result next to replay.

Out of scope: new participant types, feed-only observation, process split, latency hooks, matching or account-rule changes beyond the decided LULD far-side and through-band reprice, treating scenario outcome counts as defects, and changing the YAML default session length. The decided LULD reprice is recorded with the Stage 1 decisions and in the rulebook.

**Completion check.** The gate accepts a configurable named-scenario list. Each chosen scenario, replayed from the same parameters and seed, produces the same result. Feed rebuild matches the live book. The invariant checker reports no violation. A gate run may use a 1000 ms session. The YAML default session length is unchanged. The same command can be run by hand from `Market/`.

**Review stop.** Run the gate, or read its output. Confirm the configurable named set, the optional 1000 ms gate session, config-and-seed replay plus feed rebuild, and the absence of a dedicated LULD sequence. Stop. Stage 2 waits on this review.

## Stage 2 — Richer multi-strategy local controller

Stop after this stage. Start only after Stage 1 is accepted.

### Milestone 2.1 — Participant interface and multi-participant config

**Description.** Interfaces and configs first. Keep the scripted roles as a fallback. Add a multi-participant layer. Each participant has an agent that makes its decisions. Placeholder strategies exercise that layer. Participant IDs follow `{strategy_name}{n}`. Each participant’s account creation is a separate YAML that starts from default account values.

**Scope.** Add a multi-participant config list: strategy name, instance index, wake interval or first wake, and a path to that participant’s account YAML. Load default account values unless a test overrides the account YAML. Register those participants before the run. Keep the scripted buyer, seller, and noise trader as a fallback fixture. Keep the seeded permute, submit-before-next-wake, and strictly later next-wake rules. Keep the controller as the owner of the clock. The separate account YAML is a local test config. It does not add a general participant-creation rule to the rulebook.

Out of scope: market-maker policies, strategy research, multi-seed P&L, AI agents as the 2.3 strategies, new order types, feed observation, and a new general market rule for account creation.

**Completion check.** A config with more than three participants, at least two strategy names, and one account YAML per participant loads and registers. Default account values apply unless a test changes that participant’s YAML. Duplicate IDs fail. The scripted fallback still loads. The same seed reproduces wake order. A short run finishes. Stage 1 named scenarios still pass the gate through the scripted fallback.

**Review stop.** Read the participant list, the per-participant account YAML, the placeholder agents, and the scripted fallback. Confirm that the account YAML is local test config. Stop before changing what a participant can see.

### Milestone 2.2 — Feed observation and wake actions

**Description.** Each participant keeps its own order-book view, rebuilt from snapshot plus increments and updated as new market messages arrive. A wake exposes that participant’s private state. Other participants’ state stays hidden. The simulation may know each participant’s own `fundamental_value`. A participant may know what LULD fields exist, such as the band range, and is notified of LULD only by a market message, such as a market pause. A wake may submit, cancel, decrease quantity, increase quantity as cancel-and-new, or any combination of these. Participants do not own the clock.

**Scope.** Give each participant its own book view and update it from market messages. On wake, expose private state and hide other participants’ state. Deliver LULD changes to the participant only as market messages. Stop woken participants from reading the live exchange book. Route wake actions through the gateway. Keep FIFO on quantity decrease. Keep direct scheduler enqueue for tests, LULD deadlines, and the scripted fallback. Participant agents act only on wake.

Out of scope: changing snapshot cadence rules, changing LULD rules, adding a latency model, letting a participant advance simulated time, Project 2 policies, and LLM research loops.

**Completion check.** A test participant’s wake uses only that participant’s rebuilt book view, that participant’s private state, known LULD field names, and LULD market messages. It cannot read another participant’s private state. It cannot reach the live exchange book. A wake can submit, cancel, decrease quantity, increase quantity as cancel-and-new, or combine those actions. Decrease keeps FIFO. Increase loses time priority. Tests, LULD deadlines, and the scripted fallback can still place `SubmitOrder` and `CancelOrder` directly on the scheduler. Participant agents act only on wake. Same seed reproduces a placeholder-agent run. Same-timestamp later wakes see earlier wakes’ effects. Stage 1 gate still passes for the scripted fallback scenarios.

**Review stop.** Inspect one wake: the participant’s rebuilt view, private state, LULD notification path, actions, and resulting events. Confirm FIFO. Confirm the clock rules. Confirm that participant agents act only on wake, and that tests, LULD deadlines, and the scripted fallback still enqueue directly. Stop before adding the 2.3 AI-agent scenario.

### Milestone 2.3 — Multi-strategy AI-agent scenario, replay, and explanation

**Description.** One named local scenario hosts many participants whose strategies are AI agents. On a wake, an agent receives a prompt, configuration parameters, that participant’s account parameters, and a market snapshot, and returns a decision in a set format. The run finishes, invariants hold, and the run explains itself.

**Scope.** Add a named 1b scenario with at least two strategy names and more than three participants. Each of those participants is an AI agent. The snapshot is the participant’s current feed-rebuilt view. Keep the language model in the participant layer. Keep matching, the book, the gateway, and the ledger as ordinary deterministic code. Define the decision format in the scenario or agent config. Do not choose a model vendor or API here.

Replay rule: the same seed reproduces a 2.3 run only if the agent decisions are themselves deterministic, or if those decisions are recorded and the replay uses the recorded decisions. If neither is true, the run may still finish and explain itself, and the explanation must say that same-seed replay is not claimed.

Out of scope: ranking strategies, market-maker quoting policy, LLM research loops, choosing a model vendor or API, AWS, changing the rulebook, and putting a language model in matching, the book, the gateway, or the ledger.

**Completion check.** The multi-strategy AI-agent scenario finishes. Each wake gives the agent a prompt, configuration parameters, that participant’s account parameters, and a market snapshot, and receives a decision in the set format. Agents act only on wake. Invariants hold. The explanation file exists and matches the run. Same-seed replay is required only when agent decisions are deterministic or recorded; the explanation states which case applied.

**Review stop.** Run the scenario, read one agent wake and decision, read the explanation, and confirm the replay rule that applied. Stop. Stage 3 is documentation and can start after this review.

## Stage 3 — Process-boundary note

Stop after this stage. This stage writes a note. It does not split processes.

### Milestone 3.1 — Local process-boundary note

**Description.** Write `Research/process-boundaries.md`. The note names which pieces could later be separate processes without changing rules: gateway, matcher, ledger persist, market-data publisher, and agents. The controller and LULD stay named as they exist today.

**Scope.** For each named piece, record the current module and in-process call, what it owns, what it must not own, which decided rules stay inside that piece, and what a later process boundary would have to preserve so local replay still matches. State that the local in-process run remains the authority. Leave the rulebook unchanged.

Out of scope: containers, AWS, a second matcher for `JPM`, network protocols, any rule change, and implementing the split.

**Completion check.** `Research/process-boundaries.md` exists. It still describes a local run. The rulebook is unchanged. A reader can see gateway, matcher, ledger persist, market-data publisher, and agents as later process candidates, with the local engine still the correctness reference.

**Review stop.** Read the note against the rulebook and the current module map. Confirm that no rule moved. Stop. Stage 4 can start after this review.

## Stage 4 — Latency measurement hooks

Stop after this stage. Hooks record clocks. They do not add a latency model.

### Milestone 4.1 — Wall-clock hooks beside simulated time

**Description.** A local run records wall-clock processing time separately from simulated time. Study only.

**Scope.** Record amount of time awake, time to submit, cancel, or modify an order, and time to publish snapshots, each beside the simulated timestamp of the same step. Write those records to `Market/experiments/output/<scenario>/`. Keep simulated timestamps, sequence numbers, matching, and replay equality independent of those wall-clock values. Latency differences between runs must not affect whether the replay gate passes.

Out of scope: latency budgets, AWS timing, speed optimization, changing wake order, and any rulebook latency rule.

**Completion check.** A local run writes simulated time and the three wall-clock measurements above under `Market/experiments/output/<scenario>/`. Replaying the same parameters and seed still matches under the Stage 1 gate, even when wall-clock timings differ. The rulebook still has no latency model. Stage 1 gate and the Stage 2 multi-strategy scenario still pass.

**Review stop.** Read the timing file from one local run and confirm that simulated history and the replay-gate result did not change. Confirm the rulebook is unchanged. Stop. Project 1b is then ready for a close-out review.

## Project 1b close-out check

After Stage 4, Project 1b is ready to close when all of the following are true:

- The configurable named-scenario gate replays from the same parameters and seed, feed rebuild matches, and invariants hold. A 1000 ms gate session is allowed. YAML default session length is unchanged. There is no dedicated LULD gate sequence.
- Scripted roles still work as a fallback.
- A multi-strategy local scenario whose strategies are AI agents runs and explains itself. Same-seed replay holds when agent decisions are deterministic or recorded.
- Agents act only on wake. Each participant uses its own feed-rebuilt book view and its own private state.
- FIFO decrease and cancel-and-new increase remain the quantity-change rules.
- `Research/process-boundaries.md` exists, describes a local run, and leaves the rulebook unchanged.
- A local run writes time awake, submit/cancel/modify time, and snapshot-publish time under `Market/experiments/output/<scenario>/`. Those timings do not decide the replay gate.
- Matching is still deterministic ordinary code. Any language model stays in the participant layer.
- AWS is still unused.
- Strategy research, market-maker policies, multi-seed P&L, and LLM research loops are still later work.
- Tests, LULD deadlines, and the scripted fallback may still enqueue directly. Participant agents act only on wake. FIFO stays.
