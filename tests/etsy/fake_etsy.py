"""Synthetic OpenAPI responses for the private draft tests."""

import copy
from decimal import Decimal
from email.parser import BytesParser
from email.policy import default
import json
import time
from urllib.parse import parse_qs

import httpx

SHOP = "42"
ACTOR = "83"
ORIGIN = "https://studio.test"
API_HOST = "api.etsy.com"
PREFIX = "/v3/application/"
CODE = "offline-code-sentinel"
TOKEN = "83.synthetic-token-sentinel"
KEY = "synthetic-keystring"
SECRET = "synthetic-shared-secret"
REFRESH = "synthetic-refresh-sentinel"


def form(request):
    return {k: v[0] if len(v) == 1 else v for k, v in
            parse_qs(request.content.decode(), keep_blank_values=True).items()}


def multipart(request):
    header = request.headers["content-type"]
    message = BytesParser(policy=default).parsebytes(
        b"Content-Type: " + header.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + request.content
    )
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in message.iter_parts()}


def money(price, currency="USD"):
    return dict(amount=int(Decimal(str(price))*100), divisor=100, currency_code=currency)


class FakeEtsy:
    def __init__(self):
        self.currency = "USD"
        self.language = "en"
        self.owner = ACTOR
        self.get_me_shop = SHOP
        self.shipping_id = 12
        self.title = "Mock Seller"
        self.listings = {}
        self.inventory = {}
        self.images = {}
        self.attributes = {}
        self.reads = []
        self.writes = []
        self.hook = None
        self.token_form = None
        self.scope = None
        self.next_image = 8000
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request):
        assert request.url.host == API_HOST
        path = request.url.path
        if path == "/v3/public/oauth/token":
            assert request.method == "POST"
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            assert "authorization" not in request.headers and "cookie" not in request.headers
            self.token_form = form(request)
            assert self.token_form["code"] == CODE
            assert self.token_form["grant_type"] == "authorization_code"
            assert self.token_form["redirect_uri"] == ORIGIN + "/api/etsy/callback"
            result = dict(access_token=TOKEN, token_type="Bearer", expires_in=3600, refresh_token=REFRESH)
            if self.scope is not None:
                result["scope"] = self.scope
            return httpx.Response(200, json=result)
        assert request.headers["authorization"] == "Bearer " + TOKEN
        assert request.headers["x-api-key"] == KEY + ":" + SECRET
        assert "cookie" not in request.headers
        assert path.startswith(PREFIX)
        resource = path.removeprefix(PREFIX)
        if request.method == "GET":
            self.reads.append(resource)
            if self.hook:
                outcome = self.hook("read", request, resource)
                if outcome is not None:
                    return outcome
            return httpx.Response(200, json=self.get(resource, request))
        assert request.method in {"POST", "PUT", "PATCH"}
        self.writes.append((request.method, resource))
        if self.hook:
            outcome = self.hook("before", request, resource)
            if outcome is not None:
                return outcome
        value = self.write(resource, request)
        if self.hook:
            outcome = self.hook("after", request, resource)
            if outcome is not None:
                return outcome
        return httpx.Response(200, json=value)

    def get(self, path, request):
        shop = "shops/" + SHOP
        if path == "users/me":
            return dict(user_id=int(self.owner), shop_id=int(self.get_me_shop))
        if path == shop:
            return dict(shop_id=int(SHOP), user_id=int(self.owner), shop_name=self.title,
                        currency_code=self.currency, languages=[self.language])
        if path == "seller-taxonomy/nodes":
            return dict(results=[dict(id=10, name="Decor", children=[
                dict(id=11, name="Figurines", children=[]), dict(id=15, name="Wall art", children=[])
            ])])
        if path.startswith("seller-taxonomy/nodes/") and path.endswith("/properties"):
            return dict(results=[dict(property_id=31, display_name="Material color", is_required=True,
                                      supports_attributes=True, is_multivalued=False, max_values_allowed=1,
                                      possible_values=[dict(value_id=32, name="Brown", scale_id=None),
                                                       dict(value_id=33, name="Black", scale_id=None)])])
        if path == shop+"/shipping-profiles":
            return dict(results=[dict(shipping_profile_id=self.shipping_id, title="Tracked Shipping")])
        if path == shop+"/readiness-state-definitions":
            assert request.url.params["limit"] == "100"
            offset = int(request.url.params["offset"])
            if offset == 0:
                return dict(count=101, results=[dict(readiness_state_id=2000+i,
                            processing_days_display_label="Other choice") for i in range(100)])
            assert offset == 100
            return dict(count=101, results=[dict(readiness_state_id=13, processing_days_display_label="2 days")])
        if path == shop+"/policies/return":
            return dict(results=[dict(return_policy_id=14, accepts_returns=False, accepts_exchanges=False)])
        if path == shop+"/production-partners":
            return dict(results=[dict(production_partner_id=910000000000000011, partner_name="Mock Partner")])
        if path == shop+"/listings":
            assert request.url.params["state"] == "draft"
            return dict(results=[row for row in self.listings.values() if row["state"] == "draft"])
        parts = path.split("/")
        if parts[0] == "shops":
            parts = parts[2:]
        assert parts[0] == "listings", path
        lid = parts[1]
        if len(parts) == 2:
            return self.listings[lid]
        if parts[2] == "images":
            return dict(results=self.images[lid])
        if parts[2] == "inventory":
            return self.inventory[lid]
        if parts[2] == "properties":
            return dict(results=list(self.attributes[lid].values()))
        raise AssertionError(path)

    def set_inventory(self, lid, sku, quantity, price, readiness):
        self.inventory[lid] = dict(products=[dict(
            sku=sku, is_deleted=False, property_values=[], offerings=[dict(
                quantity=quantity, price=money(price), readiness_state_id=readiness,
                is_deleted=False, is_enabled=True,
            )])], price_on_property=[], quantity_on_property=[], sku_on_property=[], readiness_state_on_property=[])
        self.listings[lid].update(price=money(price), quantity=quantity, readiness_state_id=readiness)

    def write(self, path, request):
        shop_path = "shops/" + SHOP + "/listings"
        if path == shop_path:
            assert request.method == "POST" and request.headers["content-type"] == "application/x-www-form-urlencoded"
            body = form(request)
            assert not ({"state", "sku", "production_partner_ids"} & body.keys())
            lid = str(910000000000000100+len(self.listings))
            self.listings[lid] = dict(
                listing_id=int(lid), user_id=int(self.owner), shop_id=int(SHOP), state="draft",
                language=self.language, created_timestamp=int(time.time()), listing_type=body.pop("type"),
                has_variations=False, is_personalizable=False, is_customizable=False,
            )
            self.update_fields(lid, body)
            self.set_inventory(lid, "", int(body["quantity"]), body["price"], int(body["readiness_state_id"]))
            self.images[lid], self.attributes[lid] = [], {}
            return self.listings[lid]
        parts = path.removeprefix("shops/" + SHOP + "/").split("/")
        lid = parts[1]
        assert self.listings[lid]["state"] == "draft"
        if request.method == "PATCH":
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            body = form(request)
            self.update_fields(lid, body)
            return self.listings[lid]
        if parts[2] == "inventory":
            assert request.method == "PUT" and request.headers["content-type"] == "application/json"
            data = json.loads(request.content)
            assert set(data) == {"products", "price_on_property", "quantity_on_property", "sku_on_property",
                                 "readiness_state_on_property"}
            product, = data["products"]
            assert set(product) == {"sku", "property_values", "offerings"}
            assert product["property_values"] == []
            offer, = product["offerings"]
            assert offer["is_enabled"] is True
            self.set_inventory(lid, product["sku"], offer["quantity"], offer["price"], offer["readiness_state_id"])
            return self.inventory[lid]
        if parts[2] == "properties":
            assert request.method == "PUT" and request.headers["content-type"] == "application/x-www-form-urlencoded"
            data = parse_qs(request.content.decode())
            key = parts[3]
            row = dict(property_id=int(key), values=data["values"], value_ids=list(map(int,data["value_ids"])),
                       scale_id=int(data["scale_id"][0]) if "scale_id" in data else None)
            self.attributes[lid][key] = row
            return row
        assert parts[2] == "images" and request.method == "POST"
        if request.headers["content-type"].startswith("multipart/form-data"):
            data = multipart(request)
            assert data["image"].startswith((b"synthetic photo ", b"\x89PNG\r\n\x1a\n"))
            assert data["overwrite"] == b"false"
            self.next_image += 1
            row = dict(listing_id=int(lid), listing_image_id=self.next_image, rank=int(data["rank"]),
                       alt_text=data["alt_text"].decode())
            self.images[lid].append(row)
        else:
            data = form(request)
            assert data["overwrite"] == "false"
            row = next(r for r in self.images[lid] if str(r["listing_image_id"]) == data["listing_image_id"])
            row["alt_text"] = data["alt_text"]
        return copy.deepcopy(row)

    def update_fields(self, lid, values):
        row = self.listings[lid]
        assert not {"state","sku","production_partner_ids"} & values.keys()
        if "image_ids" in values:
            assert set(values) == {"image_ids"}
            current = {str(p["listing_image_id"]): p for p in self.images[lid]}
            ids = values["image_ids"]
            if isinstance(ids, str):
                ids = [ids]
            for rank, key in enumerate(ids, 1):
                current[key]["rank"] = rank
            self.images[lid] = [current[p] for p in ids]
            return
        if "state" in row and "price" in row:
            assert not {"price", "quantity", "readiness_state_id", "type"} & values.keys()
        for key, value in values.items():
            if key in {"is_supply", "should_auto_renew"}:
                value = value == "true"
            elif key in {"quantity", "taxonomy_id", "shipping_profile_id", "return_policy_id", "readiness_state_id"}:
                value = int(value)
            elif key == "tags":
                value = value.split(",") if value else []
            elif key == "price":
                value = money(value)
            row[key] = value
