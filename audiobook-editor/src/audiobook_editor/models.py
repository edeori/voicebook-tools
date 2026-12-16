"""Core data structures. Times are seconds (float) in the ORIGINAL source file's timeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


@dataclass
class Word:
    id: str
    start: float
    end: float
    text: str  # original form as produced by ASR (punctuation kept)
    norm: str  # normalized form used for matching
    probability: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Word":
        return cls(**d)


class Status(str, Enum):
    SUGGESTED = "SUGGESTED"  # strong heuristic evidence, still needs human approval in Phase A
    REVIEW_REQUIRED = "REVIEW_REQUIRED"  # ambiguous: could be a real (literary) repetition


@dataclass
class Take:
    id: str
    word_start: int  # index into transcript words (inclusive)
    word_end: int  # exclusive
    start: float
    end: float
    text: str


@dataclass
class RetakeGroup:
    id: str
    kind: str  # "restart" | "correction" | "stutter"
    takes: list[Take]
    suggested_keep_take_id: str
    suggested_cut: list[tuple[float, float]]  # (start, end) seconds; NOT sample-accurate yet
    score: float  # heuristic 0..1, NOT a calibrated probability
    status: Status
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d
