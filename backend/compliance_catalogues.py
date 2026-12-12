"""Public-domain compliance catalogues seeded into the local standards registry.

Only U.S. Government works are included: they are not subject to copyright
(17 U.S.C. 105). ISO/IEC 27001, SOC 2 and similar catalogues are copyrighted
and are deliberately absent; an operator can add them through the API.

Names and identifiers were checked against the NIST publications:
- NIST CSF 2.0 (NIST CSWP 29, February 26, 2024): 6 Functions, 22 Categories.
- NIST SP 800-53 Rev. 5, "Security and Privacy Control Families" table: 20 families.

The registry's hierarchy is mega > large > medium > small. Here:
NIST (mega) > CSF 2.0 / SP 800-53 Rev. 5 (large) > CSF Function or
800-53 family (medium) > CSF Category (small).
"""

from __future__ import annotations

from typing import Any

from backend.axis_graph_store import AxisGraphStore

STANDARD_TYPE = "nist"
CATALOGUE_SOURCE = "public_domain_nist"

NIST_MEGA: dict[str, str] = {
    "id": "nist",
    "label": "NIST Cybersecurity and Privacy Standards",
    "description": "Publications of the U.S. National Institute of Standards and Technology.",
}

CSF_2_0: dict[str, Any] = {
    "id": "nist-csf-2.0",
    "label": "NIST Cybersecurity Framework (CSF) 2.0",
    "description": "NIST CSWP 29, February 26, 2024.",
    "functions": [
        (
            "GV",
            "Govern",
            [
                ("GV.OC", "Organizational Context"),
                ("GV.RM", "Risk Management Strategy"),
                ("GV.RR", "Roles, Responsibilities, and Authorities"),
                ("GV.PO", "Policy"),
                ("GV.OV", "Oversight"),
                ("GV.SC", "Cybersecurity Supply Chain Risk Management"),
            ],
        ),
        (
            "ID",
            "Identify",
            [
                ("ID.AM", "Asset Management"),
                ("ID.RA", "Risk Assessment"),
                ("ID.IM", "Improvement"),
            ],
        ),
        (
            "PR",
            "Protect",
            [
                ("PR.AA", "Identity Management, Authentication, and Access Control"),
                ("PR.AT", "Awareness and Training"),
                ("PR.DS", "Data Security"),
                ("PR.PS", "Platform Security"),
                ("PR.IR", "Technology Infrastructure Resilience"),
            ],
        ),
        (
            "DE",
            "Detect",
            [
                ("DE.CM", "Continuous Monitoring"),
                ("DE.AE", "Adverse Event Analysis"),
            ],
        ),
        (
            "RS",
            "Respond",
            [
                ("RS.MA", "Incident Management"),
                ("RS.AN", "Incident Analysis"),
                ("RS.CO", "Incident Response Reporting and Communication"),
                ("RS.MI", "Incident Mitigation"),
            ],
        ),
        (
            "RC",
            "Recover",
            [
                ("RC.RP", "Incident Recovery Plan Execution"),
                ("RC.CO", "Incident Recovery Communication"),
            ],
        ),
    ],
}

SP_800_53_R5: dict[str, Any] = {
    "id": "nist-sp-800-53-r5",
    "label": "NIST SP 800-53 Rev. 5",
    "description": "Security and Privacy Controls for Information Systems and Organizations.",
    "families": [
        ("AC", "Access Control"),
        ("AT", "Awareness and Training"),
        ("AU", "Audit and Accountability"),
        ("CA", "Assessment, Authorization, and Monitoring"),
        ("CM", "Configuration Management"),
        ("CP", "Contingency Planning"),
        ("IA", "Identification and Authentication"),
        ("IR", "Incident Response"),
        ("MA", "Maintenance"),
        ("MP", "Media Protection"),
        ("PE", "Physical and Environmental Protection"),
        ("PL", "Planning"),
        ("PM", "Program Management"),
        ("PS", "Personnel Security"),
        ("PT", "PII Processing and Transparency"),
        ("RA", "Risk Assessment"),
        ("SA", "System and Services Acquisition"),
        ("SC", "System and Communications Protection"),
        ("SI", "System and Information Integrity"),
        ("SR", "Supply Chain Risk Management"),
    ],
}


def _uid(standard_id: str) -> str:
    return "compliance_" + standard_id.lower().replace(".", "_").replace(
        "-", "_"
    ).replace(":", "_")


def _ensure_standard(
    store: AxisGraphStore,
    *,
    standard_id: str,
    label: str,
    level: str,
    parent_uid: str | None = None,
    code: str | None = None,
    description: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Create the standard and its parent edge unless the uid already exists."""
    uid = _uid(standard_id)
    existing = store.get_node(uid)
    if existing is not None:
        return existing, False
    node = store.add_node(
        {
            "uid": uid,
            "id": standard_id,
            "label": label,
            "description": description,
            "node_type": "compliance_standard",
            "axis_number": 7,
            "standard_level": level,
            "standard_type": STANDARD_TYPE,
            "code": code,
            "catalogue_source": CATALOGUE_SOURCE,
        }
    )
    if parent_uid is not None:
        store.add_edge(
            {
                "source_id": parent_uid,
                "target_id": uid,
                "edge_type": "has_standard",
            }
        )
    return node, True


def seed_public_compliance_catalogues(store: AxisGraphStore) -> int:
    """Seed the NIST catalogues. Idempotent; returns how many standards were created."""
    created = 0

    def ensure(**kwargs: Any) -> dict[str, Any]:
        nonlocal created
        node, was_created = _ensure_standard(store, **kwargs)
        created += int(was_created)
        return node

    mega = ensure(
        standard_id=NIST_MEGA["id"],
        label=NIST_MEGA["label"],
        level="mega",
        description=NIST_MEGA["description"],
    )

    csf = ensure(
        standard_id=CSF_2_0["id"],
        label=CSF_2_0["label"],
        level="large",
        parent_uid=mega["uid"],
        description=CSF_2_0["description"],
    )
    for function_code, function_name, categories in CSF_2_0["functions"]:
        function = ensure(
            standard_id=f"{CSF_2_0['id']}:{function_code}",
            label=f"{function_name} ({function_code})",
            level="medium",
            parent_uid=csf["uid"],
            code=function_code,
        )
        for category_code, category_name in categories:
            ensure(
                standard_id=f"{CSF_2_0['id']}:{category_code}",
                label=f"{category_name} ({category_code})",
                level="small",
                parent_uid=function["uid"],
                code=category_code,
            )

    sp = ensure(
        standard_id=SP_800_53_R5["id"],
        label=SP_800_53_R5["label"],
        level="large",
        parent_uid=mega["uid"],
        description=SP_800_53_R5["description"],
    )
    for family_code, family_name in SP_800_53_R5["families"]:
        ensure(
            standard_id=f"{SP_800_53_R5['id']}:{family_code}",
            label=f"{family_name} ({family_code})",
            level="medium",
            parent_uid=sp["uid"],
            code=family_code,
        )
    return created
