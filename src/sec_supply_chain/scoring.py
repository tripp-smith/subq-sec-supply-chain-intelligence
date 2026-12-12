"""Offline scoring (Phase 7)."""


class NotImplementedScoringError(NotImplementedError):
    pass


def evaluate(*_args, **_kwargs):
    raise NotImplementedScoringError("Scoring is implemented in plan 08")
