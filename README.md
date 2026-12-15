# Quantitative Trading Ecosystem

Project 1 is the simulated exchange. Later projects can use that exchange for autonomous market makers, quantitative trading agents, execution algorithms, and AI-driven strategy research.

The Market package implements the order book, matching, gateway, accounts, and simulation controller. Scripted traders and the market-data feed are not built yet.

- [Research](Research/README.md) documents the exchange: purpose, architecture, rulebook, study notes, milestones, data, and references. [Possible improvements](Research/possible-improvements.md) lists later work that is not a v1 rule. Future expansion: [AWS architecture](Research/aws-architecture.md) and [future milestones](Research/future-milestones.md) (after the local Project 1 path).
- [Config](Config/README.md) holds project-level settings. `Market` loads them via `market.config`.
- [Market](Market/README.md) holds the exchange implementation (through the simulation controller).
