from __future__ import annotations


class RadarError(Exception):
    """Base exception for the weekly frontier radar module."""


class RadarHarvestError(RadarError):
    """Raised when weekly arXiv / HF / OpenAlex harvesting fails."""


class RadarAnalysisError(RadarError):
    """Raised when weekly radar aggregation or clustering fails."""


class RadarReportError(RadarError):
    """Raised when weekly report generation, linting, or publishing fails."""
