"""Agent 1 — Requirement Analysis Agent.

Analyzes submitted procurement requirements, extracts product names, quantities,
technical specifications, and intended use, standardizes descriptions, detects missing
details, and never fabricates specifications not provided by the user.
"""

import re
from models.entities import AgentLog, Requirement
from services.serializers import serialize_requirement
from utils.formatting import to_float
from agents.gemini_helper import ask_gemini_json

SPEC_PATTERNS = {
    "voltage": r"\b(\d+(?:\.\d+)?\s*(?:v|volt|volts|vdc|vac))\b",
    "rpm": r"\b(\d+(?:\.\d+)?\s*rpm)\b",
    "current": r"\b(\d+(?:\.\d+)?\s*(?:a|amp|amps|ma))\b",
    "capacity": r"\b(\d+(?:\.\d+)?\s*(?:mah|ah|wh))\b",
    "torque": r"\b(\d+(?:\.\d+)?\s*(?:kg\.?cm|nm|n\.m))\b",
    "dimensions": r"\b(\d+(?:\.\d+)?\s*[x×]\s*\d+(?:\.\d+)?(?:\s*[x×]\s*\d+(?:\.\d+)?)?\s*(?:mm|cm|m)?)\b",
}

CRITICAL_SPECS_BY_CATEGORY = {
    "motor": ["voltage", "rpm"],
    "driver": ["voltage", "current"],
    "battery": ["voltage", "capacity"],
    "board": ["voltage"],
    "controller": ["voltage"],
}


def _deterministic_extract(req: Requirement) -> dict:
    combined_text = f"{req.item_name or ''} {req.description or ''}".strip()
    existing_specs = dict(req.specifications) if isinstance(req.specifications, dict) else {}

    extracted_specs = dict(existing_specs)
    for key, pattern in SPEC_PATTERNS.items():
        if key not in extracted_specs:
            match = re.search(pattern, combined_text, flags=re.IGNORECASE)
            if match:
                extracted_specs[key] = match.group(1).upper().replace("  ", " ").strip()

    lowered = combined_text.lower()
    expected_keys = []
    for kw, keys in CRITICAL_SPECS_BY_CATEGORY.items():
        if kw in lowered:
            expected_keys.extend(keys)
    expected_keys = list(dict.fromkeys(expected_keys))

    missing_info = [k for k in expected_keys if not extracted_specs.get(k)]
    intended_use = extracted_specs.get("intended_use") or (req.description or "").strip() or "Not specified"

    # Normalized description uses only user-provided fields without inventing specs
    spec_summary = ", ".join(
        f"{k}: {v}" for k, v in extracted_specs.items() if k != "intended_use" and v
    )
    normalized_desc = f"{req.item_name.strip()}" + (f" ({spec_summary})" if spec_summary else "")

    clarifications = [
        f"Please confirm required {field} for {req.item_name}." for field in missing_info
    ]

    return {
        "requirement_id": req.requirement_id,
        "product_name": req.item_name.strip(),
        "quantity": to_float(req.quantity, 1.0),
        "unit": req.unit or "units",
        "specifications": {k: v for k, v in extracted_specs.items() if k != "intended_use"},
        "intended_use": intended_use,
        "missing_information": missing_info,
        "clarification_needed": len(missing_info) > 0,
        "clarification_questions": clarifications,
        "normalized_description": normalized_desc,
    }


def analyze_requirements(db, requirements: list[Requirement], user_id: int, project_id: int) -> dict:
    """Run Agent 1 on a list of Requirement rows, persisting structured analysis and AgentLog."""
    analyzed = []
    models_used = set()

    for req in requirements:
        base = _deterministic_extract(req)
        gemini_out, model_used = ask_gemini_json(
            system_instruction=(
                "You are RoboReq Agent 1 (Requirement Analysis Agent). "
                "Extract ONLY specifications explicitly present in the input. "
                "NEVER invent voltage, RPM, torque, current, dimensions, or capacity. "
                "Return JSON with keys: product_name, specifications (object), intended_use (string), "
                "missing_information (array of strings), clarification_needed (boolean), "
                "clarification_questions (array of strings), normalized_description (string)."
            ),
            prompt=(
                f"Item Name: {req.item_name}\n"
                f"Quantity: {to_float(req.quantity)} {req.unit}\n"
                f"Description: {req.description or ''}\n"
                f"Provided Specs: {req.specifications or {}}\n"
                f"Baseline extraction: {base}"
            ),
        )
        models_used.add(model_used)

        if gemini_out:
            merged_specs = dict(base["specifications"])
            if isinstance(gemini_out.get("specifications"), dict):
                for k, v in gemini_out["specifications"].items():
                    if v and k not in merged_specs:
                        merged_specs[k] = v
            base["specifications"] = merged_specs
            if gemini_out.get("normalized_description"):
                base["normalized_description"] = str(gemini_out["normalized_description"])[:240]
            if isinstance(gemini_out.get("missing_information"), list):
                base["missing_information"] = list(dict.fromkeys(base["missing_information"] + gemini_out["missing_information"]))
                base["clarification_needed"] = len(base["missing_information"]) > 0
            if isinstance(gemini_out.get("clarification_questions"), list) and gemini_out["clarification_questions"]:
                base["clarification_questions"] = gemini_out["clarification_questions"]

        req.specifications = {**base["specifications"], "intended_use": base["intended_use"]}
        req.ai_analysis = base
        req.workflow_status = "analysis_completed"
        if req.status == "submitted":
            req.status = "under_review"
        analyzed.append({"analysis": base, "requirement": serialize_requirement(req)})

    model_label = ", ".join(sorted(models_used)) if models_used else "local-deterministic-engine"
    db.add(
        AgentLog(
            project_id=project_id,
            user_id=user_id,
            action_type="agent_1_requirement_analysis",
            input_data={"requirement_ids": [r.requirement_id for r in requirements]},
            output_data={
                "analyzed_count": len(analyzed),
                "clarifications_needed": sum(1 for a in analyzed if a["analysis"]["clarification_needed"]),
                "message": f"Analyzed {len(analyzed)} requirement(s)",
            },
            status="succeeded",
            model_name=model_label[:100],
        )
    )
    db.commit()

    return {
        "agent": "Requirement Analysis Agent",
        "model": model_label,
        "analyzed_count": len(analyzed),
        "results": analyzed,
    }
