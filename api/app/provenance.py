"""Data-origin vocabulary shared by every module (specs/CONTRACTS.md §1)."""

from enum import StrEnum


class DataOrigin(StrEnum):
    SYNTHETIC = "SYNTHETIC"
    PUBLIC = "PUBLIC"
    CONSENTED = "CONSENTED"
    DERIVED = "DERIVED"


# Canonical provenance of everything seeded in P00.
DEMO_SEED_ORIGIN = DataOrigin.SYNTHETIC
DEMO_SEED_SOURCE = "master-plan/fixtures/seed_scenario.json"
