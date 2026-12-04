"""Live Pakistani supplier search service for Agent 2 (Supplier Research Agent).

Never fabricates prices, URLs, or availability. Every result records its exact source URL,
UTC retrieval timestamp, currency, and verification classification.
"""

from datetime import datetime, timezone
import re
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from config import Config

PAKISTANI_STORES = [
    {
        "name": "HallRoad.org",
        "domain": "hallroad.org",
        "search_url": "https://hallroad.org/?s={query}&post_type=product",
        "website": "https://hallroad.org",
    },
    {
        "name": "Digilog.pk",
        "domain": "digilog.pk",
        "search_url": "https://digilog.pk/?s={query}&post_type=product",
        "website": "https://digilog.pk",
    },
    {
        "name": "EVS Electro",
        "domain": "evselectro.com",
        "search_url": "https://evselectro.com/?s={query}&post_type=product",
        "website": "https://evselectro.com",
    },
    {
        "name": "Epro.pk",
        "domain": "epro.pk",
        "search_url": "https://epro.pk/?s={query}&post_type=product",
        "website": "https://epro.pk",
    },
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RoboReqProcurementBot/1.0; +https://roboreq.pk)"
}


def _extract_pkr_price(text: str) -> float | None:
    """Parse an explicit PKR/Rs price from HTML text, returning None if absent."""
    if not text:
        return None
    matches = re.findall(r"(?:Rs\.?|PKR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", text, flags=re.IGNORECASE)
    if not matches:
        return None
    for m in matches:
        try:
            val = float(m.replace(",", ""))
            if val > 0:
                return val
        except ValueError:
            continue
    return None


def _search_woocommerce_store(store: dict, query: str, limit: int = 3) -> list[dict]:
    """Query a Pakistani WooCommerce electronics supplier storefront and parse real listings."""
    url = store["search_url"].format(query=quote_plus(query))
    retrieved_at = datetime.now(timezone.utc).isoformat()
    results = []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=8)
        if resp.status_code != 200:
            return [
                {
                    "supplier_name": store["name"],
                    "supplier_website": store["website"],
                    "product_name": f"{query} (Catalog Search Unreachable: HTTP {resp.status_code})",
                    "product_url": url,
                    "source_url": url,
                    "unit_price": None,
                    "currency": "PKR",
                    "availability_status": "unknown",
                    "retrieved_at": retrieved_at,
                    "verification_status": "requires_manual_verification",
                    "notes": f"Supplier storefront returned HTTP {resp.status_code}; manual verification required.",
                }
            ]

        soup = BeautifulSoup(resp.text, "html.parser")
        product_cards = soup.select("li.product, .product-small, .product-grid-item, article.product")
        for card in product_cards[:limit]:
            title_el = card.select_one(
                "h2.woocommerce-loop-product__title, .woocommerce-loop-product__title, .name a, h3 a, h2 a"
            )
            link_el = card.select_one("a[href]")
            price_el = card.select_one(".price, .woocommerce-Price-amount")

            title = title_el.get_text(" ", strip=True) if title_el else ""
            product_url = link_el["href"] if link_el and link_el.get("href") else url
            price_text = price_el.get_text(" ", strip=True) if price_el else card.get_text(" ", strip=True)
            unit_price = _extract_pkr_price(price_text)

            card_text = card.get_text(" ", strip=True).lower()
            if "out of stock" in card_text or "out-of-stock" in card_text:
                avail = "out_of_stock"
            elif unit_price is not None:
                avail = "in_stock"
            else:
                avail = "unknown"

            if title:
                results.append(
                    {
                        "supplier_name": store["name"],
                        "supplier_website": store["website"],
                        "product_name": title[:180],
                        "product_url": product_url[:500],
                        "source_url": product_url[:500],
                        "unit_price": unit_price,
                        "currency": "PKR",
                        "availability_status": avail,
                        "retrieved_at": retrieved_at,
                        "verification_status": (
                            "published_unverified" if unit_price is not None else "requires_manual_verification"
                        ),
                        "notes": (
                            "Published supplier listing retrieved live; confirm stock & bulk quote before PO."
                            if unit_price is not None
                            else "Price not detected in listing; manual verification required."
                        ),
                    }
                )
    except requests.RequestException as exc:
        results.append(
            {
                "supplier_name": store["name"],
                "supplier_website": store["website"],
                "product_name": f"{query} (Live search unavailable)",
                "product_url": url,
                "source_url": url,
                "unit_price": None,
                "currency": "PKR",
                "availability_status": "unknown",
                "retrieved_at": retrieved_at,
                "verification_status": "requires_manual_verification",
                "notes": f"Network lookup failed ({type(exc).__name__}); manual verification required.",
            }
        )
    return results


def _search_serper(query: str, limit: int = 5) -> list[dict]:
    """Optional Google search via Serper.dev if SERPER_API_KEY is configured."""
    if not Config.SERPER_API_KEY:
        return []
    retrieved_at = datetime.now(timezone.utc).isoformat()
    try:
        resp = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": Config.SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": f"{query} price Pakistan site:pk OR site:hallroad.org OR site:digilog.pk", "num": limit},
            timeout=10,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
        out = []
        for item in data.get("organic", [])[:limit]:
            link = item.get("link", "")
            snippet = item.get("snippet", "")
            title = item.get("title", "")
            price = _extract_pkr_price(f"{title} {snippet}")
            domain = link.split("/")[2] if "://" in link else "Web Search"
            out.append(
                {
                    "supplier_name": domain.replace("www.", ""),
                    "supplier_website": f"https://{domain}" if domain else "",
                    "product_name": title[:180],
                    "product_url": link[:500],
                    "source_url": link[:500],
                    "unit_price": price,
                    "currency": "PKR",
                    "availability_status": "unknown",
                    "retrieved_at": retrieved_at,
                    "verification_status": "published_unverified" if price else "requires_manual_verification",
                    "notes": snippet[:220] or "Web search result; verify price and availability directly.",
                }
            )
        return out
    except requests.RequestException:
        return []


def search_pakistani_suppliers(query: str, limit_per_store: int = 2) -> dict:
    """Search configured search providers & Pakistani supplier storefronts for a product query."""
    retrieved_at = datetime.now(timezone.utc).isoformat()
    if not Config.ENABLE_LIVE_WEB_SEARCH:
        return {
            "query": query,
            "retrieved_at": retrieved_at,
            "live_search_enabled": False,
            "results": [],
            "message": "Live web search is disabled by configuration (ENABLE_LIVE_WEB_SEARCH=0).",
        }

    findings: list[dict] = []
    if Config.SERPER_API_KEY:
        findings.extend(_search_serper(query, limit=5))

    for store in PAKISTANI_STORES:
        store_hits = _search_woocommerce_store(store, query, limit=limit_per_store)
        findings.extend(store_hits)

    return {
        "query": query,
        "retrieved_at": retrieved_at,
        "live_search_enabled": True,
        "results": findings,
        "total_results": len(findings),
    }
