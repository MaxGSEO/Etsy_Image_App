"""Measure fixed replay scenarios. These metrics do not estimate live provider quality."""

import json
from decimal import Decimal
from pathlib import Path

SAMPLE = Path(__file__).with_name("provider-samples.json")
FIELD_ALIASES = {
    "title": ("title",), "images": ("images", "image", "imageUrl"), "reviews": ("reviewCount", "reviews"),
    "price": ("price", "amount"), "currency": ("currency",), "variants": ("variants",), "tags": ("tags",),
}


def compare(samples):
    metrics = {"provenance": samples["provenance"], "operations": {}}
    relevant = set(samples["expected_relevant_ids"])
    for operation in ("keyword_search", "product_detail"):
        results = {}
        for provider in ("apify", "scrapier"):
            replay = samples[provider][operation]
            pages = replay["pages"]
            rows = [row for page in pages for row in page["rows"]]
            products = {}
            for row in rows:
                item_id = row.get("listingId") or row.get("id") or row.get("remote_id")
                if item_id:
                    product = products.setdefault(str(item_id), {})
                    product.update({key: value for key, value in row.items() if value is not None})
            usable = sorted(relevant.intersection(products))
            count = len(usable)
            coverage = {field: sum(any(key in products[item_id] for key in aliases) for item_id in usable)
                        for field, aliases in FIELD_ALIASES.items()}
            usd = replay.get("estimated_usd_per_1000_rows")
            credits = replay.get("modeled_credits_per_page")
            modeled_usd = Decimal(usd) * len(rows) / 1000 if usd is not None else None
            modeled_credits = credits * len(pages) if credits is not None else None
            ordinals = [page["ordinal"] for page in pages]
            results[provider] = dict(rows=len(rows), distinct_ids=len(products), usable_ids=usable,
                                     used_rows=count, coverage=coverage, status=replay["status"],
                                     error=replay.get("error_scenario"), supplied_page_ordinals=ordinals,
                                     contiguous_ordinals=ordinals == list(range(1, len(pages) + 1)),
                                     modeled_usd=str(modeled_usd) if modeled_usd is not None else None,
                                     modeled_credits=modeled_credits,
                                     modeled_usd_per_usable=str(modeled_usd / count) if count and modeled_usd is not None else None,
                                     modeled_credits_per_usable=round(modeled_credits / count, 4) if count and modeled_credits is not None else None,
                                     real_spend=None)
        apify = set(results["apify"]["usable_ids"])
        scrapier = set(results["scrapier"]["usable_ids"])
        results["shared_usable_ids"] = sorted(apify & scrapier)
        results["apify_only_ids"] = sorted(apify - scrapier)
        results["scrapier_only_ids"] = sorted(scrapier - apify)
        metrics["operations"][operation] = results
    return metrics


if __name__ == "__main__":
    print(json.dumps(compare(json.loads(SAMPLE.read_text(encoding="utf-8"))), indent=2))
