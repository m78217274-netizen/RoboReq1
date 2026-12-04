"""Agent 3 — Product Comparison Agent.

Compares quotations and product technical specifications (price, voltage, RPM,
torque, dimensions, availability), distinguishes technically compatible products
from merely similar ones, highlights missing specs, and explains trade-offs.
"""

import re
from models.entities import AgentLog, Quotation, Requirement
from services.serializers import serialize_quotation
from utils.formatting import format_pkr, to_float
from agents.gemini_helper import ask_gemini_json


def _extract_tokens(text: str) -> dict:
    tokens = {}
    for key, pat in {
        "voltage": r"\b(\d+(?:\.\d+)?\s*v(?:dc|ac)?)\b",
        "rpm": r"\b(\d+(?:\.\d+)?\s*rpm)\b",
        "current": r"\b(\d+(?:\.\d+)?\s*a(?:mp)?)\b",
        "capacity": r"\b(\d+(?:\.\d+)?\s*(?:mah|ah))\b",
    }.items():
        m = re.search(pat, text or "", flags=re.IGNORECASE)
        if m:
            tokens[key] = m.group(1).upper().replace(" ", "")
    return tokens


def compare_products_for_requirement(
    db,
    requirement: Requirement | None,
    quotations: list[Quotation],
    user_id: int,
    project_id: int,
) -> dict:
    """Run Agent 3 across candidate quotations for a requirement (or all org quotations)."""
    req_specs = {}
    if requirement:
        req_specs = dict(requirement.specifications or {})
        inferred = _extract_tokens(f"{requirement.item_name} {requirement.description or ''}")
        for k, v in inferred.items():
            req_specs.setdefault(k, v)

    serialized = [serialize_quotation(q) for q in quotations]
    evaluated = []

    for item in serialized:
        prod_text = f"{item['product_name']} {item.get('notes', '')}"
        prod_specs = {**(item.get("specifications") or {}), **_extract_tokens(prod_text)}

        missing_specs = []
        mismatches = []
        matched = []

        for key in ("voltage", "rpm", "current", "capacity"):
            req_val = str(req_specs.get(key) or "").upper().replace(" ", "")
            if not req_val:
                continue
            prod_val = str(prod_specs.get(key) or "").upper().replace(" ", "")
            if not prod_val:
                missing_specs.append(key)
            elif req_val == prod_val or req_val in prod_val or prod_val in req_val:
                matched.append(key)
            else:
                mismatches.append(f"{key}: requested {req_val} vs product {prod_val}")

        if mismatches:
            compat_status = "incompatible"
            compat_note = "Incompatible technical specifications: " + "; ".join(mismatches)
        elif missing_specs or not matched:
            compat_status = "similar_verify_specs"
            compat_note = (
                f"Missing verified spec(s): {', '.join(missing_specs)}. Do not treat as drop-in compatible until verified."
                if missing_specs
                else "Specifications not explicitly matched; manual spec check required."
            )
        else:
            compat_status = "technically_compatible"
            compat_note = f"Matches requested {', '.join(matched)}."

        total_est = (item["unit_price"] or 0.0) + (item.get("shipping_cost") or 0.0)
        evaluated.append({
            **item,
            "extracted_specs": prod_specs,
            "compatibility": compat_status,
            "compatibility_note": compat_note,
            "missing_specs": missing_specs,
            "mismatches": mismatches,
            "effective_unit_cost": round(total_est, 2),
        })

    evaluated.sort(key=lambda x: (
        0 if x["compatibility"] == "technically_compatible" else (1 if x["compatibility"] == "similar_verify_specs" else 2),
        x["unit_price"],
    ))

    prices = [e["unit_price"] for e in evaluated if e["unit_price"] > 0]
    lowest = min(prices) if prices else 0.0
    highest = max(prices) if prices else 0.0
    savings = max(0.0, highest - lowest)

    compatible_only = [e for e in evaluated if e["compatibility"] == "technically_compatible"]
    recommended = compatible_only[0] if compatible_only else None

    tradeoff_summary = (
        f"Recommended compatible option: {recommended['supplier_name']} ({recommended['product_name']}) "
        f"at {format_pkr(recommended['unit_price'])}. Potential savings vs highest quote: {format_pkr(savings)}."
        if recommended
        else (
            "No quotation has all essential specifications verified as compatible yet. "
            "Review flagged 'similar_verify_specs' options manually before selection."
        )
    )

    ai_summary, model_used = ask_gemini_json(
        system_instruction=(
            "You are RoboReq Agent 3 (Product Comparison Agent). Summarize trade-offs across the evaluated supplier "
            "options. NEVER recommend a product as technically compatible if missing_specs is non-empty. "
            "Return JSON: { \"tradeoff_summary\": string, \"key_risks\": [string] }."
        ),
        prompt=f"Requirement: {requirement.item_name if requirement else 'All'}\nOptions: {evaluated[:6]}",
    )
    if ai_summary and ai_summary.get("tradeoff_summary"):
        tradeoff_summary = str(ai_summary["tradeoff_summary"])

    if requirement:
        requirement.workflow_status = "comparison_completed"

    db.add(
        AgentLog(
            project_id=project_id,
            user_id=user_id,
            action_type="agent_3_product_comparison",
            input_data={"requirement_id": requirement.requirement_id if requirement else None, "quotes_compared": len(evaluated)},
            output_data={
                "recommended_supplier": recommended["supplier_name"] if recommended else None,
                "potential_savings_pkr": savings,
                "message": tradeoff_summary[:300],
            },
            status="succeeded",
            model_name=model_used[:100],
        )
    )
    db.commit()

    return {
        "agent": "Product Comparison Agent",
        "model": model_used,
        "requirement_id": requirement.requirement_id if requirement else None,
        "requirement_name": requirement.item_name if requirement else "Workspace Quotations",
        "options": evaluated,
        "recommended": recommended,
        "lowest_price": lowest,
        "potential_savings": savings,
        "potential_savings_formatted": format_pkr(savings),
        "tradeoff_summary": tradeoff_summary,
        "key_risks": (ai_summary or {}).get("key_risks", []),
    }
