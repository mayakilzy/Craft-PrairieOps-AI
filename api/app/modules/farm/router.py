"""Farm read endpoint for the seeded demo records.

P00 exposes a read-only listing so the persisted sample records are
demonstrable end to end (P00-T03). Real authentication, org scoping and the
full farm module (profiles, CRUD, imports) arrive in P01/P02; until then the
listing is explicitly labelled as synthetic demo data.
"""

import json

from fastapi import APIRouter, Request
from sqlalchemy import select

from ...errors import ApiError
from ...provenance import DEMO_SEED_ORIGIN, DEMO_SEED_SOURCE
from ..governance.models import Organization
from .models import Field, Season

router = APIRouter(prefix="/farm", tags=["farm"])


@router.get("/fields")
def list_fields(request: Request, owner: str | None = None) -> dict:
    factory = request.app.state.session_factory
    query = (
        select(Field, Organization, Season)
        .join(Organization, Organization.id == Field.owner_org_id)
        .join(Season, Season.id == Field.season_id)
        .order_by(Organization.ref, Field.ref)
    )
    if owner:
        query = query.where(Organization.ref == owner)
    with factory() as session:
        rows = session.execute(query).all()

    if owner and not rows:
        raise ApiError(404, "not_found", f"No fields found for organization '{owner}'.")

    items = [
        {
            "id": field.id,
            "ref": field.ref,
            "name": field.name,
            "crop": field.crop_code,
            "declared_area_ac": float(field.declared_area_ac),
            "area_source": field.area_source,
            "owner_org": {
                "ref": org.ref,
                "name": org.display_name,
                "type": org.org_type,
            },
            "season": {"ref": season.ref, "year": season.year},
            "geometry": json.loads(field.geometry_json),
            "provenance": {
                "origin": field.origin,
                "source": field.source_ref,
                "ingested_at": field.created_at.isoformat(),
                "demo": True,
            },
        }
        for field, org, season in rows
    ]
    return {
        "items": items,
        "meta": {
            "count": len(items),
            "origin": DEMO_SEED_ORIGIN.value,
            "source": DEMO_SEED_SOURCE,
            "notice": "Synthetic demo records; farm scoping and CRUD arrive with P01/P02.",
        },
    }
