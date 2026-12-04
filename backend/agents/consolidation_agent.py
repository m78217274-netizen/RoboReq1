"""Agent 4 — Consolidation Agent.

Analyzes requirements submitted by different teams in a project, identifies
technically compatible duplicate requests, combines quantities, preserves
original team-wise breakdowns without overwriting original requirements,
calculates combined estimated costs, and flags incompatible specifications.
"""

from collections import defaultdict
from decimal import Decimal
import re

from models.entities import AgentLog, Consolidation, Quotation, Requirement
from services.serializers import serialize_consolidation
from utils.formatting import format_pkr, to_float


def _canonical_family(item_name: str) -> str:
    text = re.sub(r"[^a-z0-9\s]", " ", (item_name or "").lower())
    # Strip spec numbers to group same component family first, then validate spec compatibility inside family
    if "gear motor" in text or ("dc" in text and "motor" in text):
        return "dc_gear_motor"
    if "motor driver" in text or "bts7960" in text or "l298" in text:
        return "motor_driver"
    if "arduino" in text:
        return "arduino_board"
    if "battery" in text or "lipo" in text:
        return "battery_pack"
    stopwords = {"the", "for", "and", "with", "high", "torque", "units", "unit"}
    tokens = [t for t in text.split() if t not in stopwords and not re.match(r"^\d+(v|rpm|a|mah)?$", t)]
    return "_".join(tokens[:4]) or "misc_item"


def _spec_signature(req: Requirement) -> tuple:
    specs = req.specifications or {}
    text = f"{req.item_name} {req.description or ''}".lower()

    def _find(key, pat):
        if specs.get(key):
            return str(specs[key]).upper().replace(" ", "")
        m = re.search(pat, text, flags=re.IGNORECASE)
        return m.group(1).upper().replace(" ", "") if m else ""

    return (
        _find("voltage", r"\b(\d+(?:\.\d+)?\s*v(?:dc|ac)?)\b"),
        _find("rpm", r"\b(\d+(?:\.\d+)?\s*rpm)\b"),
        _find("current", r"\b(\d+(?:\.\d+)?\s*a(?:mp)?)\b"),
        _find("capacity", r"\b(\d+(?:\.\d+)?\s*(?:mah|ah))\b"),
    )


def consolidate_project_requirements(db, project_id: int, requirements: list[Requirement], user_id: int) -> dict:
    """Run Agent 4 across project requirements, creating Consolidation records while preserving originals."""
    # Group first by canonical family, then check technical spec signatures inside each family
    families: dict[str, list[Requirement]] = defaultdict(list)
    for req in requirements:
        if req.status == "rejected":
            continue
        families[_canonical_family(req.item_name)].append(req)

    # Clear prior consolidations for this project to keep the latest clean run (never touches `requirements`)
    db.query(Consolidation).filter(Consolidation.project_id == project_id).delete()
    db.flush()

    consolidated_records = []
    warnings_summary = []

    for family, family_reqs in families.items():
        by_sig: dict[tuple, list[Requirement]] = defaultdict(list)
        for r in family_reqs:
            by_sig[_spec_signature(r)].append(r)

        has_spec_conflict = len(by_sig) > 1
        if has_spec_conflict:
            warnings_summary.append(
                f"Detected {len(by_sig)} distinct technical specification variants within '{family.replace('_', ' ')}' — kept separate to prevent incompatible merging."
            )

        for sig, group_reqs in by_sig.items():
            combined_qty = sum(to_float(r.quantity, 0.0) for r in group_reqs)
            unit = group_reqs[0].unit or "units"
            lead_req = group_reqs[0]

            # Find lowest available quotation linked to any requirement in this compatible group
            req_ids = [r.requirement_id for r in group_reqs]
            best_quote = (
                db.query(Quotation)
                .filter(Quotation.requirement_id.in_(req_ids))
                .order_by(Quotation.unit_price.asc())
                .first()
            )
            unit_price = to_float(best_quote.unit_price, 0.0) if best_quote else None
            est_total = round(combined_qty * unit_price, 2) if unit_price is not None else None

            team_breakdown = [
                {
                    "team_id": r.team_id,
                    "team": r.team.team_name if r.team else f"Team {r.team_id}",
                    "requirement_id": r.requirement_id,
                    "original_item_name": r.item_name,
                    "quantity": to_float(r.quantity, 0.0),
                    "unit": r.unit or unit,
                }
                for r in group_reqs
            ]

            group_warnings = []
            compat_status = "compatible"
            if not any(sig):
                compat_status = "warning"
                group_warnings.append("Missing technical specifications; confirm compatibility manually before merging.")
            if has_spec_conflict:
                compat_status = "warning"
                group_warnings.append("Other teams requested different specs in this component family; only matching specs merged here.")

            merged_specs = {}
            for r in group_reqs:
                if isinstance(r.specifications, dict):
                    for k, v in r.specifications.items():
                        if k != "intended_use" and v:
                            merged_specs.setdefault(k, v)

            rec = Consolidation(
                project_id=project_id,
                normalized_item=lead_req.item_name[:180],
                specifications=merged_specs or None,
                combined_quantity=Decimal(f"{combined_qty:.2f}"),
                unit=unit[:30],
                selected_product_id=best_quote.product_id if best_quote else None,
                selected_quotation_id=best_quote.quotation_id if best_quote else None,
                estimated_unit_price=Decimal(f"{unit_price:.2f}") if unit_price is not None else None,
                estimated_total=Decimal(f"{est_total:.2f}") if est_total is not None else None,
                currency=best_quote.currency if best_quote else "PKR",
                team_breakdown=team_breakdown,
                compatibility_status=compat_status,
                warnings=group_warnings or None,
                created_by=user_id,
            )
            db.add(rec)
            db.flush()
            consolidated_records.append(serialize_consolidation(rec))

            for r in group_reqs:
                r.status = "consolidated"
                r.workflow_status = "consolidation_completed"

    total_est = sum(c["estimated_total"] or 0.0 for c in consolidated_records)
    db.add(
        AgentLog(
            project_id=project_id,
            user_id=user_id,
            action_type="agent_4_consolidation",
            input_data={"requirement_count": len(requirements)},
            output_data={
                "consolidated_groups": len(consolidated_records),
                "estimated_total_pkr": total_est,
                "warnings": warnings_summary,
                "message": f"Consolidated {len(requirements)} requirement(s) into {len(consolidated_records)} group(s); Est. {format_pkr(total_est)}",
            },
            status="succeeded",
            model_name="consolidation-agent",
        )
    )
    db.commit()

    return {
        "agent": "Consolidation Agent",
        "project_id": project_id,
        "consolidated_groups": consolidated_records,
        "warnings": warnings_summary,
        "estimated_total": round(total_est, 2),
        "estimated_total_formatted": format_pkr(total_est),
    }
