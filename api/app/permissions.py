"""Role-based permissions and org-type role policies (server-side only).

P01 permission set. UI visibility is supplementary; every check here is
enforced in API handlers/dependencies. Roles come from memberships —
client-sent role/org claims are never trusted (specs/CONTRACTS.md §2).
"""

PERMISSIONS = {
    # farm data of the active org
    "farm.read": "view own organization's farm records",
    "farm.manage": "create and update the active farm's twin records (P02)",
    "farm.export": "export own organization's farm records",
    # P03 climate and crop signals
    "signals.read": "view the active organization's weather signals, windows and evaluations",
    "signals.manage": "refresh sources, record readiness, rules, windows and evaluations (P03)",
    # governance of the active org
    "consent.manage": "create/revoke own organization's consent grants",
    "consent.read": "list own organization's consent grants",
    "consented.read": "read data shared with the active org via a grant",
    "team.manage": "add/disable members and assign allowed roles",
    "audit.read": "read the active organization's audit events",
    "requests.create": "record export/deletion requests",
    "requests.read": "list the active organization's data requests",
    "demo.login": "sign in as a demo persona (demo mode only)",
    "demo.manage": "operate the demo environment (reset, clock injection)",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "FARM_OWNER": {
        "farm.read",
        "farm.manage",
        "farm.export",
        "signals.read",
        "signals.manage",
        "consent.manage",
        "consent.read",
        "team.manage",
        "audit.read",
        "requests.create",
        "requests.read",
        "demo.login",
    },
    "FARM_MANAGER": {
        "farm.read",
        "farm.manage",
        "farm.export",
        "signals.read",
        "signals.manage",
        "consent.manage",
        "consent.read",
        "audit.read",
        "requests.create",
        "requests.read",
        "demo.login",
    },
    "FARM_OPERATOR": {"farm.read", "signals.read", "demo.login"},
    "FARM_ADVISOR": {"farm.read", "signals.read", "demo.login"},
    "INDUSTRIAL_ADMIN": {
        "team.manage",
        "audit.read",
        "requests.create",
        "requests.read",
        "consented.read",
        "demo.login",
    },
    "SERVICE_DISPATCHER": {"consented.read", "demo.login"},
    "MANUFACTURER_ANALYST": {"demo.login"},
    "REGIONAL_ADMIN": {
        "team.manage",
        "audit.read",
        "requests.create",
        "requests.read",
        "demo.login",
    },
    "REGIONAL_ANALYST": {"demo.login"},
    "PLATFORM_ADMIN": {
        "team.manage",
        "audit.read",
        "requests.create",
        "requests.read",
        "demo.login",
        "demo.manage",
    },
}

# Roles that can be assigned inside each organization type (team management).
ORG_TYPE_ROLES: dict[str, set[str]] = {
    "FARM": {"FARM_OWNER", "FARM_MANAGER", "FARM_OPERATOR", "FARM_ADVISOR"},
    "INDUSTRIAL": {"INDUSTRIAL_ADMIN", "SERVICE_DISPATCHER", "MANUFACTURER_ANALYST"},
    "REGIONAL": {"REGIONAL_ADMIN", "REGIONAL_ANALYST"},
    "SYSTEM": {"PLATFORM_ADMIN"},
}


def permissions_for_role(role: str) -> set[str]:
    return set(ROLE_PERMISSIONS.get(role, set()))


def role_allowed_in_org_type(role: str, org_type: str) -> bool:
    return role in ORG_TYPE_ROLES.get(org_type, set())
