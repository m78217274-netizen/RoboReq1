"""Agent 2 — Supplier Research Agent.

Searches live Pakistani supplier storefronts and configured search providers,
stores real product listings with source URLs, retrieval timestamps, currency (PKR),
and explicit verification status. Never fabricates prices, URLs, or availability.
"""

from datetime import datetime, timezone
from decimal import Decimal

from models.entities import AgentLog, Product, Quotation, Requirement, Supplier
from services.serializers import serialize_quotation
from services.supplier_search_service import search_pakistani_suppliers


def research_suppliers_for_requirements(
    db,
    requirements: list[Requirement],
    organization_id: int,
    user_id: int,
    project_id: int,
    custom_query: str | None = None,
) -> dict:
    """Run Agent 2 to gather live Pakistani supplier listings and save quotations."""
    research_outputs = []
    saved_quotations = []

    targets = requirements if requirements else [None]
    for req in targets:
        query = (custom_query or (req.item_name if req else "")).strip()
        if not query:
            continue

        if req:
            req.workflow_status = "research_in_progress"
            db.flush()

        search_res = search_pakistani_suppliers(query, limit_per_store=2)
        for hit in search_res.get("results", []):
            # Skip pure error placeholders when persisting quotations unless no real listings exist,
            # but always return them transparently in research_outputs!
            supplier_name = hit["supplier_name"]
            sup = (
                db.query(Supplier)
                .filter(Supplier.organization_id == organization_id, Supplier.supplier_name == supplier_name)
                .first()
            )
            if not sup:
                sup = Supplier(
                    organization_id=organization_id,
                    supplier_name=supplier_name[:160],
                    website=(hit.get("supplier_website") or "")[:255] or None,
                    address="Pakistan (Online Catalog)",
                    verification_status="pending",
                )
                db.add(sup)
                db.flush()

            if hit.get("unit_price") is not None:
                prod = (
                    db.query(Product)
                    .filter(Product.supplier_id == sup.supplier_id, Product.product_name == hit["product_name"][:180])
                    .first()
                )
                if not prod:
                    prod = Product(
                        supplier_id=sup.supplier_id,
                        product_name=hit["product_name"][:180],
                        category="Robotics & Electronics",
                        description=hit.get("notes") or "",
                        specifications={"source_retrieved_at": hit.get("retrieved_at")},
                        product_url=hit.get("product_url")[:500] if hit.get("product_url") else None,
                    )
                    db.add(prod)
                    db.flush()

                quo = Quotation(
                    product_id=prod.product_id,
                    requirement_id=req.requirement_id if req else None,
                    unit_price=Decimal(f"{float(hit['unit_price']):.2f}"),
                    currency=hit.get("currency", "PKR")[:3],
                    availability_status=hit.get("availability_status", "unknown"),
                    source_url=hit.get("source_url")[:500] if hit.get("source_url") else None,
                    quoted_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    notes=f"[{hit.get('verification_status', 'published_unverified')}] {hit.get('notes', '')}"[:500],
                )
                db.add(quo)
                db.flush()
                saved_quotations.append(serialize_quotation(quo))

        if req:
            req.workflow_status = "research_completed"
        research_outputs.append({
            "requirement_id": req.requirement_id if req else None,
            "query": query,
            "retrieved_at": search_res.get("retrieved_at"),
            "listings": search_res.get("results", []),
        })

    db.add(
        AgentLog(
            project_id=project_id,
            user_id=user_id,
            action_type="agent_2_supplier_research",
            input_data={"queries": [r["query"] for r in research_outputs]},
            output_data={
                "total_listings_found": sum(len(r["listings"]) for r in research_outputs),
                "quotations_saved": len(saved_quotations),
                "message": f"Researched {len(research_outputs)} item(s); saved {len(saved_quotations)} live supplier quotation(s)",
            },
            status="succeeded" if saved_quotations else "needs_review",
            model_name="live-supplier-search-tool",
        )
    )
    db.commit()

    return {
        "agent": "Supplier Research Agent",
        "research_results": research_outputs,
        "saved_quotations": saved_quotations,
        "verification_notice": (
            "Published supplier prices and availability are retrieved from public supplier listings "
            "and marked for manual verification before purchase order issuance."
        ),
    }
