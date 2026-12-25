"""Company-specific lists and references. Never infer a posting role from a user's label."""

import json
import re
from collections import defaultdict

from qbo_migration import ROLES

QBO_LISTS = {
    "Account": "Chart of accounts",
    "Class": "Classes",
    "Project": "Projects",
    "Department": "Locations",
    "CustomerType": "Customer types",
    "PaymentMethod": "Payment methods",
    "Term": "Payment terms",
    "TaxCode": "Tax codes",
    "TaxRate": "Tax rates",
    "TaxAgency": "Tax agencies",
    "TaxClassification": "Tax classifications",
    "Item": "Products and services",
}
LABELS = {
    **QBO_LISTS,
    "CompanyInfo": "Company information",
    "ItemSales": "Sales by product or service",
    "CreditCardPayment": "Credit card payments",
    "BillPayment": "Bill payments",
    "Purchase": "Expenses",
    "Attachable": "Attachments",
    "JournalEntry": "Journal entries",
    "AgedPayableDetail": "Accounts payable aging detail",
    "AgedReceivableDetail": "Accounts receivable aging detail",
    "AgedPayables": "Accounts payable aging summary",
    "AgedReceivables": "Accounts receivable aging summary",
    "HistoryTrialBalance": "Trial balance before earliest activity",
    "OpeningTrialBalance": "Opening trial balance",
    "TrialBalance": "Trial balance",
    "TrackingCategories": "Tracking categories",
    "ContactGroups": "Contact groups",
    "ItemCategory": "Product categories",
    "CompanyCurrency": "Company currencies",
    "Invoice": "Invoices",
    "Bill": "Bills",
    "Payment": "Payments",
    "Employee": "Employees",
    "Vendor": "Vendors",
    "Customer": "Customers",
    "CreditMemo": "Credit memos",
    "Estimate": "Estimates",
    "PurchaseOrder": "Purchase orders",
    "SalesReceipt": "Sales receipts",
    "ClassSales": "Sales by class",
    "DepartmentSales": "Sales by location",
    "ProfitAndLoss": "Profit and loss",
    "CustomerIncome": "Income by customer",
    "VendorExpenses": "Expenses by vendor",
    "CustomerSales": "Sales by customer",
    "RecurringTransaction": "Recurring transactions",
    "VendorCredit": "Vendor credits",
    "TaxPayment": "Tax payments",
    "TimeActivity": "Time activities",
    "InventoryAdjustment": "Inventory adjustments",
    "InventoryAdjustmentList": "Inventory adjustment report",
    "RefundReceipt": "Refund receipts",
    "ReimburseCharge": "Reimbursable charges",
    "ChangeOrder": "Change orders",
    "Entitlements": "QuickBooks plan and available features",
    "RecentChanges": "Recent changes and deletions",
    "LinkedRecords": "Records recovered by ID",
    "PageVariants": "Conflicting record versions",
    "ExchangeRate": "Exchange rates",
    "Deposit": "Deposits",
    "Transfer": "Transfers",
    "Budget": "Budgets",
    "Accounts": "Chart of accounts",
    "Items": "Products and services",
    "BrandingThemes": "Branding themes",
    "TrackingOption": "Tracking options",
    "transactions": "Bank transactions",
}


def label(name):
    if name in LABELS:
        return LABELS[name]
    text = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name.replace("_", " ")
    )
    words = text.split()
    if not words:
        return "Unnamed category"
    return " ".join(
        [
            words[0][:1].upper() + words[0][1:],
            *[w if w.isupper() else w.lower() for w in words[1:]],
        ]
    )


def directory(files, names, xero=False, additional=()):
    """Use original IDs scoped to this capture and category. Never merge by display name."""
    rows = []
    links = defaultdict(list)
    unconfirmed = defaultdict(list)
    # A secondary list named like a standard list cannot establish an
    # account role or resolve the standard list's references.
    if not xero:
        names = {
            path: "Additional · " + kind
            if path in additional and kind in LABELS
            else kind
            for path, kind in names.items()
        }
    # A source may return a custom list alongside a standard response.
    groups = {
        kind
        for path, kind in names.items()
        if "categor" in kind.lower() or path in additional
    }
    ref_groups = {
        (k[:-3] + "y" if k.endswith("ies") else k.removesuffix("s")): k
        for k in sorted(groups)
    }

    def add(kind, obj, path, uid, title, parent=None, group=None, account=False):
        source_type = str(
            obj.get("Type" if xero or not account else "AccountType") or ""
        )
        if account and xero:
            from xero_migration import account_type
            role = ROLES.get(account_type(obj))
        else:
            role = ROLES.get(source_type) if account else None
        inactive = obj.get("Active") is False or obj.get("Status") in (
            "ARCHIVED",
            "DELETED",
        )
        status = "Archive only"
        if inactive:
            status = "Inactive"
        elif not uid or not title:
            status = "Missing ID or name"
        elif kind == "Item" and source_type in ("Service", "NonInventory"):
            status = "Check product details"
        elif account:
            status = "Eligible account" if role else "Review account type"
        rows.append(
            dict(
                kind=kind,
                group=group or label(kind),
                id=str(uid or ""),
                name=str(title or ""),
                code=str(obj.get("Code" if xero else "AcctNum") or ""),
                parent=str(parent or ""),
                type=source_type,
                role=role,
                file=path,
                status=status,
                active=not inactive,
            )
        )

    def observe(obj, path, record):
        if isinstance(obj, list):
            for part in obj:
                observe(part, path, record)
        elif isinstance(obj, dict):
            for field, val in obj.items():
                if not xero and field in ("CustomField", "CustomFields", "POCustomField", "externalBlob"):
                    continue
                if (
                    not xero
                    and field.endswith("Ref")
                    and isinstance(val, dict)
                    and val.get("value")
                ):
                    kind = field[:-3]
                    if kind.endswith("Account"):
                        kind = "Account"
                    if kind not in QBO_LISTS and kind not in groups:
                        kind = ref_groups.get(kind, kind)
                    if kind in QBO_LISTS or kind in groups:
                        links[kind, str(val["value"])].append(
                            (path, record, val.get("name"))
                        )
                if isinstance(val, (list, dict)):
                    observe(val, path, record)
            if xero:
                if obj.get("Option") or obj.get("TrackingOptionID"):
                    parent = str(obj.get("TrackingCategoryID") or "")
                    option = str(obj.get("TrackingOptionID") or "")
                    if parent:
                        links["TrackingCategories", parent].append(
                            (path, record, obj.get("Name"))
                        )
                    if option and parent:
                        links["TrackingOption", option, parent].append(
                            (path, record, obj.get("Option"))
                        )
                    else:
                        unconfirmed[
                            parent,
                            str(obj.get("Name") or ""),
                            option,
                            str(obj.get("Option") or ""),
                        ].append((path, record))
                if obj.get("ItemID") and path != "items.jsonl":
                    links["Items", str(obj["ItemID"])].append(
                        (path, record, obj.get("ItemCode"))
                    )
                if (
                    obj.get("AccountCode")
                    and not obj.get("AccountID")
                    and path != "accounts.jsonl"
                ):
                    unconfirmed[
                        "", "Chart of accounts", "", str(obj["AccountCode"])
                    ].append((path, record))
                if obj.get("AccountID") and path != "accounts.jsonl":
                    links["Accounts", str(obj["AccountID"])].append(
                        (path, record, obj.get("AccountName"))
                    )

    for path, kind in names.items():
        if (not xero and kind in ("RecentChanges","LinkedRecords","PageVariants")) or path not in files or not path.endswith(".jsonl"):
            continue
        for record, line in enumerate(files[path].splitlines(), 1):
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            before = len(rows)
            if xero:
                if kind in (
                    "Accounts",
                    "Items",
                    "TrackingCategories",
                    "ContactGroups",
                    "TaxRates",
                    "BrandingThemes",
                ):
                    field = {
                        "Accounts": "AccountID",
                        "Items": "ItemID",
                        "TrackingCategories": "TrackingCategoryID",
                        "ContactGroups": "ContactGroupID",
                        "TaxRates": "TaxType",
                        "BrandingThemes": "BrandingThemeID",
                    }[kind]
                    add(
                        kind,
                        obj,
                        path,
                        obj.get(field),
                        obj.get("Name") or obj.get("Code"),
                        account=kind == "Accounts",
                    )
                    if kind == "TrackingCategories":
                        for option in obj.get("Options") or []:
                            if isinstance(option, dict):
                                add(
                                    "TrackingOption",
                                    option,
                                    path,
                                    option.get("TrackingOptionID"),
                                    option.get("Name"),
                                    obj.get(field),
                                    obj.get("Name"),
                                )
                elif kind in groups and obj.get("Name"):
                    ids = [v for k, v in obj.items() if k.endswith("ID")]
                    add(kind, obj, path, ids[0] if len(ids) == 1 else None, obj["Name"])
            elif kind in QBO_LISTS or (
                kind in groups
                and any(
                    obj.get(k) for k in ("Name", "DisplayName", "FullyQualifiedName")
                )
            ):
                parent = obj.get("ParentRef") or {}
                title = (
                    obj.get("FullyQualifiedName")
                    or obj.get("Name")
                    or obj.get("DisplayName")
                )
                group = (
                    label("ItemCategory")
                    if kind == "Item" and obj.get("Type") == "Category"
                    else None
                )
                add(
                    kind,
                    obj,
                    path,
                    obj.get("Id"),
                    title,
                    parent.get("value") if isinstance(parent, dict) else None,
                    group,
                    kind == "Account",
                )
            for added in rows[before:]:
                added["record"] = record
            if kind not in ("TrackingCategories", "Accounts"):
                observe(obj, path, record)

    def key_for(row):
        return (
            (row["kind"], row["id"], row["parent"])
            if row["kind"] == "TrackingOption"
            else (row["kind"], row["id"])
        )

    index = defaultdict(list)
    for row in rows:
        if row["id"]:
            index[key_for(row)].append(row)
    for key, refs in links.items():
        if key not in index:
            parent = key[2] if len(key) > 2 else None
            family = index.get(("TrackingCategories", parent), [])
            add(
                key[0],
                {},
                refs[0][0],
                key[1],
                refs[0][2],
                parent,
                family[0]["name"] if len(family) == 1 else None,
            )
            rows[-1].update(status="Reference only", record=refs[0][1])
    for row in rows:
        key = key_for(row)
        family = index.get((row["kind"], row["parent"]), [])
        row["parentName"] = (
            family[0]["name"]
            if len(family) == 1 and row["kind"] != "TrackingOption"
            else ""
        )
        if len(index.get(key, [])) > 1:
            row.update(status="Duplicate source ID", role=None)
        refs = links.get(key, [])
        row["references"] = len(refs)
        row["firstReference"] = dict(file=refs[0][0], row=refs[0][1]) if refs else None
    for (parent, group, uid, name), refs in unconfirmed.items():
        path, record = refs[0]
        add("Unconfirmed", {}, path, uid, name, parent, group or "Tracking options")
        rows[-1].update(
            status="Check source ID",
            record=record,
            references=len(refs),
            firstReference=dict(file=path, row=record),
            parentName="",
        )
    return sorted(
        rows, key=lambda r: (r["group"].casefold(), r["name"].casefold(), r["id"])
    )


def transaction_categories(raw, originals):
    """Read-only provenance with line positions, including references missing from source lists."""

    def walk(value, line=None):
        if isinstance(value, list):
            for child in value:
                yield from walk(child, line)
        elif isinstance(value, dict):
            for key, obj in value.items():
                if key in ("CustomField", "CustomFields", "POCustomField"):
                    continue
                if key == "Line" and isinstance(obj, list):
                    for i, child in enumerate(obj, 1):
                        yield from walk(child, i)
                elif (
                    key.endswith("Ref")
                    and (key[:-3] in QBO_LISTS or key.endswith("AccountRef"))
                    and isinstance(obj, dict)
                    and obj.get("value")
                ):
                    kind = "Account" if key.endswith("AccountRef") else key[:-3]
                    uid = str(obj["value"])
                    source = originals.get(kind, {}).get(uid, {})
                    name = (
                        source.get("FullyQualifiedName")
                        or source.get("Name")
                        or obj.get("name")
                    )
                    yield dict(
                        kind=kind,
                        group=label(kind),
                        id=uid,
                        name=name or uid,
                        line=line,
                        resolved=bool(source),
                    )
                elif isinstance(obj, (list, dict)):
                    yield from walk(obj, line)

    return list(walk(raw))
