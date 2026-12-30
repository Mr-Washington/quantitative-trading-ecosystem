# Project 1 research

Knowledge base for the simulated exchange. Local milestones **1–8 are complete** in code under [Market](../Market/README.md); these documents remain the behavioral source of truth.

Read the [exchange rulebook](exchange-rulebook.md) before changing matching or accounting. Where that document lists an open question, the behavior is not decided—do not invent it in code.

| Document | Role |
| --- | --- |
| [Project overview](project-overview.md) | Why the ecosystem exists, what Project 1 is, and what "done" means |
| [Architecture](architecture.md) | Components, system diagram, module and milestone map, determinism |
| [Exchange operations](exchange-operations.md) | Valid/invalid order paths, component responsibilities, chunk boundaries |
| [Exchange rulebook](exchange-rulebook.md) | Decided behavior, v1 prohibitions, deferred work, open questions |
| [LULD flow](exchange-rulebook.md#luld-flow) | Diagram of reference price, band floor, order handling, limit state, and resume |
| [Learning topics](learning-topics.md) | Study notes: microstructure, book, time, accounts, data, tests |
| [Milestones](milestones.md) | Build order; milestones 1–8 marked done when complete |
| [Project 1b milestones](milestones_1b.md) | Approved Project 1b stages, settled decisions, completion checks, and review stops |
| [Project 1 milestone report](project-1-milestone-report.md) | Runs, trading snippet, scenarios, benchmarks ([PDF](project-1-milestone-report.pdf); regenerate via [`_render_milestone_report_pdf.py`](_render_milestone_report_pdf.py)) |
| [Future milestones](future-milestones.md) | Phases after the eight local milestones; local engine stays the correctness reference |
| [AWS architecture](aws-architecture.md) | Future AWS shape; single primary matcher per instrument |
| [Data models and invariants](data-models-and-invariants.md) | Entities, order book structure, invariants tests enforce |
| [Metrics and experiments](metrics-and-experiments.md) | Market-quality metrics, diagnostic scenarios, experiment storage |
| [References](references.md) | Nasdaq Equity 4, ABIDES repository and paper |
| [Possible improvements](possible-improvements.md) | Later work that is not a v1 rule |

Also: [root README](../README.md), [Config](../Config/README.md), [Market configs](../Market/configs/README.md).
