"""Classify authoritative PR snapshots without fetching data or running a review."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Decision(Enum):
    SKIP = "skip"
    REQUEST = "request advisory assessment"
    INVALIDATE = "invalidate prior assessment"


@dataclass(frozen=True)
class Revision:
    repository: str
    pr: int
    base: str
    head: str
    policy: str


@dataclass(frozen=True)
class Snapshot:
    revision: Revision
    open: bool
    draft: bool
    held: bool

    @property
    def eligible(self):
        return self.open and not self.draft and not self.held


class Phase(Enum):
    INACTIVE = "inactive"
    REQUESTED = "requested"
    AWAITING_REASSESSMENT = "awaiting reassessment"


@dataclass(frozen=True)
class State:
    snapshot: Snapshot
    phase: Phase


def classify(current: Snapshot, previous: State | None = None, *, reassess=False):
    """Return (decision, next state); only reassess=True consumes a pending request."""
    rev = current.revision
    if previous is not None:
        old = previous.snapshot.revision
        if (old.repository, old.pr) != (rev.repository, rev.pr):
            raise ValueError("previous state belongs to a different pull request")

    if previous is not None and previous.phase is Phase.REQUESTED:
        if current.eligible and previous.snapshot.revision == rev:
            return Decision.SKIP, previous
        phase = Phase.AWAITING_REASSESSMENT if current.eligible else Phase.INACTIVE
        return Decision.INVALIDATE, State(current, phase)

    if not current.eligible:
        return Decision.SKIP, State(current, Phase.INACTIVE)

    if previous is not None and previous.phase is Phase.AWAITING_REASSESSMENT:
        if not reassess or previous.snapshot != current:
            return Decision.SKIP, State(current, Phase.AWAITING_REASSESSMENT)

    return Decision.REQUEST, State(current, Phase.REQUESTED)
