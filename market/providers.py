"""Etsy provider contracts. Preserve unknowns, source fields and marketplace IDs."""

import re
from decimal import Decimal

from market.snapshot import comparable, decimal_string, remote_id, text, web_url
from research import offer_exclusion

APIFY_SEARCH = "webdatalabs/etsy-scraper-pro"
APIFY_DETAIL = "saswave/etsy-product-scraper"
SCRAPIER_DETAIL = "etsy-product-info-by-url"


def listing_url(value, require_slug=True):
    if not require_slug and isinstance(value, str) and re.fullmatch(
        r"https://(?:www\.)?etsy\.com/listing/[1-9][0-9]{0,39}/?", value
    ):
        return value
    if isinstance(value, str) and re.fullmatch(
        r"https://(?:www\.)?etsy\.com/listing/[1-9][0-9]{0,39}/[a-zA-Z0-9_-]+/?", value
    ):
        return value
    raise ValueError("Use a full Etsy listing URL including its title slug, without tracking parameters.")


def number(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal() and len(value) <= 12:
        return int(value)
    return None


def normalize_product(raw, provider):
    if provider not in (APIFY_DETAIL, APIFY_SEARCH, SCRAPIER_DETAIL):
        raise ValueError("Unknown Etsy provider.")
    listing_id = remote_id(raw.get("product_id") or raw.get("listing_id") or raw.get("listingId") or raw.get("id"))
    if not listing_id:
        raise ValueError("Missing Etsy listing identity.")
    url = web_url(raw.get("product_url") or raw.get("url") or raw.get("listingUrl"))
    if url and re.search(r"/listing/(\d+)", url) and re.search(r"/listing/(\d+)", url)[1] != listing_id:
        raise ValueError("Etsy URL and listing ID disagree.")
    price = raw.get("price")
    currency = raw.get("currency")
    original = raw.get("old_price")
    if isinstance(price, dict):
        currency = price.get("currency") or currency
        original = price.get("original")
        price = price.get("current")
    amount = decimal_string(price)
    regular = decimal_string(original)
    basis = "unknown"
    if amount and regular and Decimal(amount) < Decimal(regular):
        basis = "sale"
    shop = text(raw.get("shop_name") or raw.get("shopName") or raw.get("seller"))
    if shop and not re.fullmatch(r"[\w -]{1,100}", shop):
        shop = None
    rating = raw.get("rating", raw.get("star"))
    count = raw.get("reviews_count", raw.get("reviewCount", raw.get("reviews")))
    if isinstance(rating, dict):
        count = rating.get("count", count)
        rating = rating.get("average")
    images = raw.get("image_urls") or raw.get("images") or raw.get("image") or raw.get("imageUrl")
    if isinstance(images, str):
        images = [images]
    shipping = raw.get("shipping") if isinstance(raw.get("shipping"), dict) else {}
    description = raw.get("description")
    if isinstance(description, list):
        description = "\n".join(line for line in description if text(line) and ":host" not in line)
    return dict(listing_id=listing_id, url=url, title=text(raw.get("title")), shop=shop,
                shop_id=remote_id(raw.get("shop_id") or raw.get("seller_id")),
                price=amount, price_basis=basis, original_price=regular, currency=currency,
                image_urls=images, tags=raw.get("tags") or None,
                description=text(description), variants=raw.get("variants") or None,
                review_evidence=dict(count=number(count), average=decimal_string(rating),
                                     shop_count=number(raw.get("shop_reviews_count", raw.get("shop_reviews")))),
                favorites=number(raw.get("favorites", raw.get("numFavorers"))),
                shop_sales=number(raw.get("shop_sales")), sold_count=number(raw.get("sold", raw.get("totalSold"))),
                delivery_days_min=number(raw.get("delivery_days_min")),
                delivery_days_max=number(raw.get("delivery_days_max")),
                country_shipping_from=text(raw.get("country_shipping_from") or shipping.get("origin_country")),
                shipping_cost=decimal_string(shipping.get("cost")), shipping_currency=text(shipping.get("cost_currency")),
                delivery_estimate=text(shipping.get("estimated_delivery")), shop_age=text(raw.get("years_on_etsy")),
                review_highlights=[tag for tag in raw.get("highlights_tags") or [] if text(tag)]
                if isinstance(raw.get("highlights_tags"), list) else None,
                position=number(raw.get("rank", raw.get("position", raw.get("search_position")))),
                item_type="digital" if raw.get("is_digital") is True else None)


def provider_snapshot(snapshot_id, run, rows, keyword, cost, expected_ids=None):
    media, offers = {}, {}
    limitations = []
    for index, raw in enumerate(rows):
        try:
            product = normalize_product(raw, run["source"])
        except ValueError as exc:
            limitations.append(f"Row {index + 1}: {exc}")
            continue
        key = product["listing_id"]
        if expected_ids is not None and key not in expected_ids:
            limitations.append("Dropped an unrequested listing ID.")
            continue
        if key in offers:
            limitations.append(f"Repeated result for {key}.")
            continue
        offer = comparable(product, run, "q1", media, index)
        exclusion = ("Digital file" if product["item_type"] == "digital" else
                     offer_exclusion(keyword, product["title"], []) if product["title"] else "Missing product title")
        offer.update(inclusion="excluded" if exclusion else "pending review",
                     reason=exclusion or "Review the product match.",
                     provider_fields={name: product[name] for name in (
                         "original_price", "description", "shop_id", "shop_sales", "sold_count", "favorites",
                         "variants", "shipping_cost", "shipping_currency", "delivery_estimate", "shop_age",
                         "review_highlights", "delivery_days_min", "delivery_days_max", "country_shipping_from")})
        offers[key] = offer
    if expected_ids:
        for key in sorted(set(expected_ids) - offers.keys()):
            limitations.append(f"Missing detail for {key}.")
    if not offers:
        limitations.append("No usable listings. Check the provider run before trying a different request.")
    return dict(schema_version=1, snapshot_id=snapshot_id, seed=keyword, market="US", locale="en-US",
                captured_at=run["fetched_at"], source_runs=[run], terms=[],
                queries=[dict(query_id="q1", phrase=keyword)], offers=list(offers.values()),
                media=list(media.values()), cost=cost, limitations=limitations)
