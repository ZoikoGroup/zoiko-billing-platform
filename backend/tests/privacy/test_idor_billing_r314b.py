"""R3-14 (finish) / D03-S01 / C04-T29: cross-tenant matrix for the NON-TAX billing endpoints that take an id.

test_idor_r314.py covers the /api/v1/tax routes and a few billing ones. This module covers every other /billing route
whose path has an id (invoices, payments, customers, products, subscriptions, credit notes, quotations, contracts,
dunning, collections, refunds, write-offs, discounts, price lists, pricing, tax rates, revenue, promises to pay).

Method (generic, so a new route cannot silently escape it):
 1. Tenant A owns one row of every model a route can name. Every text column of every row carries a marker, so any
    byte of A in a response is caught.
 2. For every route, tenant B (two roles) calls it with A's real id and with an id that exists nowhere.
 3. Pass: the answer is never 2xx, holds no marker, and is IDENTICAL (status and body) to the answer for the id that
    exists nowhere: no data and no existence signal. The request body is built from the route's own OpenAPI schema,
    so the lookup is reached wherever the schema allows it.
 4. Positive control: tenant A itself gets something other than 404 on its own id for most GET routes (the id is real).
 5. test_every_billing_route_with_an_id_is_covered fails when a new /billing route with an id appears that is neither
    driven here nor listed in EXEMPT with a reason.
"""
import enum
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa

import app.modules.billing.models as bm
from app.config import settings
from app.database import Base
from app.main import app
from app.modules.auth.models import User, UserRole
from app.modules.billing.accounting_export_models import AccountingExportBatch
from tests.conftest import make_organization

MARK = "IDOR-A-MARK"
MISSING_ID = 987654321
B_ROLES = (UserRole.ORG_ADMIN, UserRole.BILLING_ADMIN)
A_ROLES = (UserRole.ORG_ADMIN,)

# path parameter -> model. A parameter that means different things under different prefixes is a (prefix, param) rule,
# tried first.
PREFIX_PARAM = [
    ("/billing/dunning/", "case_id", bm.DunningCase),
    ("/billing/collections/", "case_id", bm.CollectionsCase),
    ("/billing/subscriptions/plans", "plan_id", bm.SubscriptionPlan),
    ("/billing/pricing-plans", "plan_id", bm.PricingPlan),
    ("/billing/price-lists", "pk", bm.PriceList),
    ("/billing/price-lists", "item_id", bm.PriceListItem),
    ("/billing/pricing-rules", "pk", bm.PricingRule),
    ("/billing/pricing-rules", "tier_id", bm.PricingRuleTier),
    ("/billing/pricing-plans", "tier_id", bm.PlanTier),
    ("/billing/discounts", "pk", bm.Discount),
    ("/billing/currency-pricing", "pk", bm.CurrencyPricing),
    ("/billing/tax-pricing/groups", "pk", bm.TaxGroup),
    ("/billing/tax-pricing", "pk", bm.TaxPricing),
    ("/billing/quotations", "item_id", bm.QuotationItem),
    ("/billing/revenue", "sched_id", bm.RevenueRecognitionSchedule),
    ("/billing/accounting-export", "batch_id", AccountingExportBatch),
]
PARAM = {
    "exception_id": __import__("app.modules.zoikosuite.models", fromlist=["ZoikoSuiteException"]).ZoikoSuiteException,
    "invoice_id": bm.Invoice, "customer_id": bm.BillingCustomer, "contract_id": bm.Contract, "cn_id": bm.CreditNote,
    "promise_id": bm.PromiseToPay, "refund_id": bm.Refund, "write_off_id": bm.WriteOff, "dispute_id": bm.Dispute, "payment_id": bm.Payment,
    "method_id": bm.PaymentMethod, "allocation_id": bm.PaymentAllocation, "quote_id": bm.Quotation,
    "sub_id": bm.Subscription, "subscription_id": bm.Subscription, "level_id": bm.DunningLevel,
    "rate_id": bm.TaxRate, "product_id": bm.Product, "category_id": bm.ProductCategory,
    "parent_id": bm.ProductCategory, "contact_id": bm.CustomerContact, "note_id": bm.CustomerNote,
    "document_id": bm.CustomerDocument, "member_id": bm.TaxGroupMember, "event_id": bm.StripeEvent,
}

# Child-list routes used to answer 200 with an empty list for another tenant's parent. Decided 9 Dec (C04-T29,
# pending CTO confirmation): they now answer 404 like every other route, so nothing is allowed here any more.
# A 200 for another tenant's parent is a failure. Kept as an empty set so the check below stays strict.
EMPTY_LIST_OK = set()
CHILD_LIST_ROUTES = (
    ("GET", "/billing/contracts/{contract_id}/amendments"),
    ("GET", "/billing/currency-pricing/by-product/{product_id}"),
    ("GET", "/billing/customers/{customer_id}/activity"),
)

# Routes with an id that this module does not drive, and why.
EXEMPT = {
    "public pages reached by an unguessable share token, not by a tenant session (the token IS the credential; "
    "covered by test_public_links.py)": [r"/public/\{token\}"],
    "template name, not a record id": [r"/email-templates/\{template_name\}"],
    "workspace plan change of the caller's own organization (id is looked up from the caller's session org)":
        [r"/billing/workspace/plan-change/\{change_id\}"],
}


def _exempt(path):
    return any(re.search(p, path) for pats in EXEMPT.values() for p in pats)


def _model_for(path, param):
    for prefix, name, model in PREFIX_PARAM:
        if name == param and path.startswith(prefix):
            return model
    return PARAM.get(param)


def billing_routes():
    """[(method, path)] for every non-tax /billing route with an id placeholder."""
    out = []
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/billing/") and "{" in path:
            for m in ops:
                if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    out.append((m.upper(), path))
    return sorted(out)


def _routes_to_drive():
    return [(m, p) for m, p in billing_routes() if not _exempt(p)]


# ----------------------------------------------------------------------------- generic row factory
def _default_for(col, model, counter):
    t = col.type
    cls = getattr(t, "enum_class", None)
    if cls is not None:
        return list(cls)[0]
    if isinstance(t, sa.Enum):
        return t.enums[0]
    for k in (t, getattr(t, "impl", None)):
        if k is None:
            continue
        if isinstance(k, (sa.String, sa.Text)):
            ln = getattr(k, "length", None) or 60
            return f"{MARK}-{model.__name__}-{col.name}-{counter}"[:ln]
        if isinstance(k, sa.Boolean):
            return False
        if isinstance(k, sa.Integer):
            return 1
        if isinstance(k, (sa.Numeric, sa.Float)):
            return Decimal("1")
        if isinstance(k, sa.DateTime):
            return datetime.now(timezone.utc)
        if isinstance(k, sa.Date):
            return date.today()
        if isinstance(k, sa.JSON):
            return {}
    try:
        pt = t.python_type
    except NotImplementedError:
        pt = None
    if pt in (dict, list):
        return pt()
    return MARK[:10]


def _is_text(col):
    t = col.type
    if isinstance(t, sa.Enum) or getattr(t, "enum_class", None) is not None:
        return False
    return isinstance(t, (sa.String, sa.Text)) or isinstance(getattr(t, "impl", None), (sa.String, sa.Text))


class Seeder:
    def __init__(self, db, org_id):
        self.db, self.org_id, self.rows, self.n = db, org_id, {}, 0
        self.by_table = {}

    def seed(self, model, _stack=()):
        if model in self.rows:
            return self.rows[model]
        if model in _stack:
            return None
        self.n += 1
        kw = {}
        for col in sa.inspect(model).columns:
            if col.primary_key and col.autoincrement is not False and not isinstance(col.type, sa.String):
                continue
            if col.name == "organization_id":
                kw[col.name] = self.org_id
                continue
            if col.foreign_keys:
                parent = next(iter(col.foreign_keys)).column.table.name
                pm = next((m for m in self.by_table.get(parent, [])), None)
                if pm is not None and pm is not model:
                    inst = self.seed(pm, _stack + (model,))
                    if inst is not None and getattr(inst, "id", None) is not None:
                        kw[col.name] = inst.id
                        continue
                if not col.nullable and col.default is None and col.server_default is None:
                    kw[col.name] = self.org_id if parent == "organizations" else 1
                continue
            if col.default is not None or col.server_default is not None:
                if _is_text(col) and col.unique is not True:
                    kw[col.name] = _default_for(col, model, self.n)     # marker beats the default for text
                continue
            if col.nullable and not _is_text(col):
                continue
            kw[col.name] = _default_for(col, model, self.n)
        inst = model(**kw)
        self.db.add(inst)
        self.db.flush()
        self.rows[model] = inst
        return inst


def _all_models():
    seen = {}
    for m in Base.registry.mappers:
        seen.setdefault(m.class_.__table__.name, []).append(m.class_)
    return seen


def _user(db, org, role, tag):
    u = User(email=f"{role.value}-{tag}@idor2.example", hashed_password="x", role=role, organization_id=org.id,
             first_name="I", last_name=tag, is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    return u


# ----------------------------------------------------------------------------- request bodies from the OpenAPI schema
def _resolve(schema, spec, depth=0):
    if "$ref" in schema:
        return _resolve(spec["components"]["schemas"][schema["$ref"].split("/")[-1]], spec, depth)
    return schema


def _example(schema, spec, depth=0):
    if depth > 4:
        return None
    s = _resolve(schema, spec)
    for key in ("anyOf", "oneOf"):
        if key in s:
            opts = [o for o in s[key] if o.get("type") != "null"]
            return _example(opts[0], spec, depth + 1) if opts else None
    if "allOf" in s:
        return _example(s["allOf"][0], spec, depth + 1)
    if "enum" in s:
        return s["enum"][0]
    if "default" in s and s["default"] is not None:
        return s["default"]
    t = s.get("type")
    fmt = s.get("format")
    if t == "object" or "properties" in s:
        req = s.get("required", [])
        return {k: _example(v, spec, depth + 1) for k, v in s.get("properties", {}).items() if k in req}
    if t == "array":
        return [_example(s.get("items", {}), spec, depth + 1)] if s.get("minItems", 0) else []
    if t == "integer":
        return max(1, int(s.get("minimum", 1))) if "minimum" in s else 1
    if t == "number":
        return 1
    if t == "boolean":
        return False
    if fmt == "date":
        return "2026-01-01"
    if fmt == "date-time":
        return "2026-01-01T00:00:00Z"
    if fmt == "email":
        return "x@idor2.example"
    if fmt == "uuid":
        return "00000000-0000-0000-0000-000000000000"
    return "x"


def _body_for(method, path):
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    spec = app.openapi()
    op = spec["paths"][path][method.lower()]
    rb = op.get("requestBody")
    if not rb:
        return None
    content = rb.get("content", {})
    js = content.get("application/json")
    if not js:
        return None
    return _example(js["schema"], spec)


def _fill(path, ids):
    def sub(m):
        return str(ids[m.group(1)])
    return re.sub(r"{(\w+)}", sub, path)


def _norm(text, ids_a):
    """Body with every id (A's real ones and the missing one) blanked, so identical answers compare equal."""
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "UUID", text)   # request/correlation ids
    for v in set(map(str, ids_a)) | {str(MISSING_ID)}:
        text = re.sub(rf"(?<!\d){re.escape(v)}(?!\d)", "ID", text)
    return text


@pytest.fixture(autouse=True)
def _gates(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setenv("TAX_CERT_ENFORCE_TAX_NATIVE", "off")


@pytest.fixture()
def world(db_session):
    db = db_session
    org_a = make_organization(db, code="IDRA", name="Tenant A")
    org_b = make_organization(db, code="IDRB", name="Tenant B")
    seeder = Seeder(db, org_a.id)
    seeder.by_table = _all_models()
    ids = {}
    needed = {}
    for method, path in _routes_to_drive():
        for p in re.findall(r"{(\w+)}", path):
            mdl = _model_for(path, p)
            if mdl is not None:
                needed[(path, p)] = mdl
    for (path, p), mdl in needed.items():
        inst = seeder.seed(mdl)
        ids[(path, p)] = getattr(inst, "id", None)
    db.commit()
    return {"db": db, "org_a": org_a, "org_b": org_b, "ids": ids, "needed": needed, "seeder": seeder,
            "a_users": [_user(db, org_a, r, "a") for r in A_ROLES], "b_users": [_user(db, org_b, r, "b") for r in B_ROLES]}


def _call(client, method, url, body):
    kw = {"json": body} if body is not None else {}
    return client.request(method, url, **kw)


def _normalised(resp, ids_a):
    return resp.status_code, _norm(resp.text, ids_a)


def test_the_seed_covers_every_id_the_routes_name(world):
    """Every path parameter of every driven route has an owner model (or is listed as unmapped here)."""
    unmapped = sorted({f"{path} {p}" for method, path in _routes_to_drive()
                       for p in re.findall(r"{(\w+)}", path) if _model_for(path, p) is None})
    assert not unmapped, f"path parameters with no model in the seed table: {unmapped}"
    for key, val in world["ids"].items():
        assert val is not None, f"seed produced no id for {key}"


def test_tenant_b_cannot_reach_or_detect_tenant_a_billing_records(client_for, world):
    ids_a = {v for v in world["ids"].values() if v is not None}
    failures, not_404, leaks_checked = [], [], 0
    for method, path in _routes_to_drive():
        params = re.findall(r"{(\w+)}", path)
        real = {p: world["ids"].get((path, p), MISSING_ID) for p in params}
        gone = {p: MISSING_ID for p in params}
        body = _body_for(method, path)
        for user in world["b_users"]:
            client = client_for(user)
            r_real = _call(client, method, _fill(path, real), body)
            r_gone = _call(client, method, _fill(path, gone), body)
            tag = f"{method} {path} as {user.role.value}"
            if r_real.status_code in (200, 201, 202, 204):
                if not ((method, path) in EMPTY_LIST_OK and r_real.status_code == 200 and r_real.json() == []):
                    failures.append(f"LEAK {tag}: {r_real.status_code} {r_real.text[:120]}")
                    continue
            if r_real.status_code >= 500 or r_gone.status_code >= 500:
                failures.append(f"SERVER ERROR {tag}: real={r_real.status_code} gone={r_gone.status_code}")
                continue
            if MARK in r_real.text:
                failures.append(f"DATA OF A in {tag}: {r_real.text[:160]}")
                continue
            if _normalised(r_real, ids_a) != _normalised(r_gone, ids_a):
                failures.append(f"EXISTENCE SIGNAL {tag}: real={r_real.status_code} {r_real.text[:90]!r} "
                                f"gone={r_gone.status_code} {r_gone.text[:90]!r} | FULL real={r_real.text!r} gone={r_gone.text!r}")
                continue
            leaks_checked += 1
            if r_real.status_code != 404:
                not_404.append(f"{tag}: {r_real.status_code}")
    assert not failures, "\n".join(failures[:40])
    assert leaks_checked > 300
    # 404 is the point: most routes must reach the organization-scoped lookup. Others are refused earlier (role gate,
    # body validation) with the same answer for a real and a missing id, which is also no signal.
    share = 1 - len(not_404) / leaks_checked
    assert share >= 0.5, f"only {share:.0%} of calls reached the lookup (404); the rest: {not_404[:30]}"


def test_positive_control_tenant_a_reaches_its_own_billing_records(client_for, world):
    """The 'B gets nothing' result above means something only if A itself finds these ids."""
    client = client_for(world["a_users"][0])
    checked = found = 0
    for method, path in _routes_to_drive():
        if method != "GET":
            continue
        params = re.findall(r"{(\w+)}", path)
        real = {p: world["ids"].get((path, p), MISSING_ID) for p in params}
        r = client.get(_fill(path, real))
        checked += 1
        if r.status_code != 404:
            found += 1
    assert checked > 40
    assert found / checked >= 0.6, f"tenant A found its own record on only {found}/{checked} GET routes; fix the seed"


def test_every_billing_route_with_an_id_is_covered():
    """A new /billing route with an id must be driven by the matrix (its parameter has a model) or be listed in EXEMPT."""
    norm = lambda p: re.sub(r"{\w+}", "{}", p)           # noqa: E731
    driven = {norm(p) for _m, p in _routes_to_drive()}
    all_routes = {norm(p) for _m, p in billing_routes()}
    left_out = sorted(r for r in all_routes if r not in driven and not _exempt(r.replace("{}", "{x}")))
    # a route is left out only through EXEMPT (patterns use real parameter names, so match against the raw paths)
    raw_left = sorted(p for _m, p in billing_routes() if _exempt(p))
    for p in raw_left:
        assert any(re.search(pat, p) for pats in EXEMPT.values() for pat in pats)
    assert not [r for r in left_out if norm(r) not in {norm(p) for p in raw_left}], left_out
    assert len(driven) > 150


def test_child_list_routes_answer_404_for_another_tenants_parent_and_200_for_your_own(client_for, world):
    """C04-T29: no existence signal. Another tenant's parent and an id that exists nowhere answer the same 404; the
    owner's own parent with no children still answers 200 with an empty list."""
    ids_a = {v for v in world["ids"].values() if v is not None}
    for method, path in CHILD_LIST_ROUTES:
        (param,) = re.findall(r"{(\w+)}", path)
        real_id = world["ids"].get((path, param))
        assert real_id is not None, path
        for user in world["b_users"]:
            client = client_for(user)
            theirs = _call(client, method, _fill(path, {param: real_id}), None)
            gone = _call(client, method, _fill(path, {param: MISSING_ID}), None)
            assert theirs.status_code == 404 and gone.status_code == 404, (path, theirs.status_code, gone.status_code)
            assert _normalised(theirs, ids_a) == _normalised(gone, ids_a), path
        owner = _call(client_for(world["a_users"][0]), method, _fill(path, {param: real_id}), None)
        assert owner.status_code == 200 and isinstance(owner.json(), list), (path, owner.status_code)
