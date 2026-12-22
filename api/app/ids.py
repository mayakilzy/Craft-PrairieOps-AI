"""Deterministic identifiers for seeded demo data.

Fixture refs (e.g. FARM_A, F1) map to stable UUIDs so re-running the seed
against the same database can never duplicate rows (P00-T03).
"""

import uuid

DEMO_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "prairieops:demo")


def demo_uuid(kind: str, ref: str) -> str:
    return str(uuid.uuid5(DEMO_NAMESPACE, f"{kind}:{ref}"))
