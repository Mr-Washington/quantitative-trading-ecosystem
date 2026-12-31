"""Participant agents for the multi-participant layer.

Each configured participant has an agent that makes its decisions on wake.
Milestone 2.1 uses placeholder strategies. These are not the Stage 2.3 AI agents.
Observation still uses the current wake context. Feed-only observation is later.
"""

from __future__ import annotations

from typing import Protocol

from market.config import ParticipantSpec
from market.models import OrderType, ParticipantId, Side
from market.runner import Participant, WakeContext


class Agent(Protocol):
    """Makes one participant's decision when the controller wakes that participant."""

    def decide(self, context: WakeContext) -> None: ...


class PlaceholderBidAgent:
    """Posts a one-lot bid at the current best bid, or one tick below the mark."""

    def decide(self, context: WakeContext) -> None:
        mark = context.fundamental_value
        price = context.best_bid if context.best_bid is not None else max(1, mark - 1)
        context.submit(
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=max(1, price),
        )


class PlaceholderAskAgent:
    """Posts a one-lot ask at the current best ask, or one tick above the mark."""

    def decide(self, context: WakeContext) -> None:
        if context.available_shares() <= 0:
            return
        mark = context.fundamental_value
        price = context.best_ask if context.best_ask is not None else mark + 1
        context.submit(
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=max(1, price),
        )


def build_placeholder_agent(strategy_name: str) -> Agent:
    if strategy_name == "placeholder_bid":
        return PlaceholderBidAgent()
    if strategy_name == "placeholder_ask":
        return PlaceholderAskAgent()
    raise ValueError(f"unknown placeholder strategy {strategy_name}")


class AgentParticipant:
    """A participant whose decisions come from its agent. The controller owns the clock."""

    def __init__(self, spec: ParticipantSpec, agent: Agent) -> None:
        self.participant_id = ParticipantId(spec.participant_id)
        self.spec = spec
        self.agent = agent

    def on_wake(self, context: WakeContext) -> None:
        self.agent.decide(context)
        nxt = context.simulated_timestamp + self.spec.wake_interval_ms
        if nxt < context.session_length_ms:
            context.schedule_wake(nxt)


def build_configured_participant(spec: ParticipantSpec) -> Participant:
    return AgentParticipant(spec, build_placeholder_agent(spec.strategy_name))
