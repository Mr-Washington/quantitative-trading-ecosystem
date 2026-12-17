# Project 1 research

Knowledge base for the simulated exchange. These documents are rewritten from the Project 1 brief. They are not an implementation.

Read the [exchange rulebook](exchange-rulebook.md) before writing matching or accounting code. Where that document lists an open question, the behavior is not decided.

| Document | What it decides |
| --- | --- |
| [Project overview](project-overview.md) | Why the ecosystem exists, what Project 1 is, and what "done" means |
| [Architecture](architecture.md) | Components, system diagram, module and milestone map, and the determinism requirement |
| [Exchange operations](exchange-operations.md) | Valid and invalid order paths, per-component responsibilities, and milestone chunk boundaries |
| [Exchange rulebook](exchange-rulebook.md) | Decided behavior, v1 prohibitions, deferred work, and open questions |
| [Learning topics](learning-topics.md) | Study notes for microstructure, the book, time, accounts, data, and tests |
| [Milestones](milestones.md) | The build order. Plan only |
| [Project 1 milestone report](project-1-milestone-report.md) | Post-implementation report: runs, scenarios, trading snippet, benchmark results ([PDF](project-1-milestone-report.pdf)) |
| [Future milestones](future-milestones.md) | Phases after the eight local milestones (Project 1b+); local engine stays the correctness reference |
| [AWS architecture](aws-architecture.md) | Future AWS shape for reliability and scale; single primary matcher per instrument; low-latency defaults |
| [Data models and invariants](data-models-and-invariants.md) | Starting entities, order book structure, fields, and the checks future tests must enforce |
| [Metrics and experiments](metrics-and-experiments.md) | Measurements and comparisons to add after the engine exists |
| [References](references.md) | Nasdaq Equity 4, the ABIDES repository, and the ABIDES paper |
| [Possible improvements](possible-improvements.md) | Later work that is not a v1 rule |
