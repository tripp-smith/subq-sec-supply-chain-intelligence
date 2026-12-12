"""Reports and exports (Phase 7)."""


class NotImplementedReportingError(NotImplementedError):
    pass


def render_reports(*_args, **_kwargs):
    raise NotImplementedReportingError("Reporting is implemented in plan 08")
