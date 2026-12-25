"""One vocabulary for manual import readers, evidence, review and saved matches."""

CONNECTION_VERSION = 15


def version(meta):
    return (meta or {}).get("connectionVersion") or 0


KEYS = {
    "Invoice ID": "invoiceid salesinvoiceid",
    "Bill ID": "billid purchaseinvoiceid",
    "Transaction ID": "transactionid txnid transid",
    "Payment ID": "paymentid",
    "Bill payment ID": "billpaymentid",
    "Invoice number": "invoicenumber invoiceno invoicenum invoiceref salesinvoicenumber",
    "Bill number": "billnumber billno billnum billref",
    "Customer": "client customer customername clientname customerfullname",
    "Vendor": "vendor vendorname supplier suppliername",
    "Contact": "contact contactname",
    "Product": "product productname productservice item itemname serviceproduct",
    "Account": "account accountname accountfullname",
    "Account code": "accountcode accountnumber accountno",
    "Customer ID": "customerid clientid",
    "Vendor ID": "vendorid supplierid",
    "Contact ID": "contactid",
    "Product ID": "productid itemid",
    "SKU": "sku itemcode productcode",
    "Account ID": "accountid",
    "Journal number": "journalnumber journalno",
}
ALIASES = {a: k for k, names in KEYS.items() for a in names.split()}
DOCUMENTS = {
    k
    for k in KEYS
    if k.startswith(("Invoice", "Bill", "Transaction", "Payment", "Journal"))
}
PAYMENT_KEYS = {
    "Payment reference": "paymentreference paymentref paymentnumber paymentno billpaymentnumber billpaymentno",
}
LINK_ALIASES = {**ALIASES, **{a: k for k, names in PAYMENT_KEYS.items() for a in names.split()},
                "appliedtoinvoice": "Invoice number", "appliedtobill": "Bill number"}


# Older archives treated bill references as generic payment references.
BILL_REFERENCE = "Bill payment reference"
BILL_ALIASES = ("billpaymentnumber", "billpaymentno", "billpaymentreference", "billpaymentref")
TYPED_ALIASES = {**LINK_ALIASES, **dict.fromkeys(BILL_ALIASES, BILL_REFERENCE)}
XERO_ALIASES = {**TYPED_ALIASES, "journalid": "Journal number"}
XERO_DOCUMENT_KEYS = {"invoiceid", "invoicenumber", "invoiceno"}
PAYMENT_REFERENCES = {"Payment reference", BILL_REFERENCE}
PAYMENTS = PAYMENT_REFERENCES | {"Payment ID", "Bill payment ID"}
PARTIES = {"Customer", "Vendor", "Contact", "Customer ID", "Vendor ID", "Contact ID"}
TARGETS = {"Invoice number", "Invoice ID", "Bill number", "Bill ID"}
TRANSACTION_DATES = ("transactiondate", "txndate")
PAYMENT_DATES = ("paymentdate", *TRANSACTION_DATES)


def match_aliases(meta):
    if version(meta) >= 3:
        return XERO_ALIASES if "tenantId" in meta else TYPED_ALIASES
    if not version(meta):
        return ALIASES
    return {**LINK_ALIASES, "journalid": "Journal number"} if "tenantId" in meta else LINK_ALIASES


def match_options(meta):
    # Preserve the original ordering in old receipts.
    options = list(KEYS)
    if version(meta):
        options.extend(PAYMENT_KEYS)
    if version(meta) >= 3:
        options.append(BILL_REFERENCE)
    return options
