<div align="center">
  <img src="assets/logo.svg" width="80" height="80" alt="hasr logo">
  <h1>hasr · حَصر</h1>
  <p><b>Receive goods and count stock from a phone, on top of ERPNext.</b></p>
  <p>
    <a href="https://github.com/mohammedsafaaxp/Hasr/actions/workflows/ci.yml"><img src="https://github.com/mohammedsafaaxp/Hasr/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <img src="https://img.shields.io/badge/ERPNext-v15%20%7C%20v16-blue" alt="ERPNext v15 | v16">
    <img src="https://img.shields.io/badge/license-GPLv3-green" alt="GPLv3">
  </p>
</div>

<p align="center">
  <img src="docs/screenshots/en-receive.png" width="210" alt="Receiving a purchase order">
  <img src="docs/screenshots/ar-check.png" width="210" alt="Checking the item against its photo">
  <img src="docs/screenshots/ar-quantity.png" width="210" alt="Typing the quantity on the keypad">
  <img src="docs/screenshots/en-count.png" width="210" alt="Counting a zone">
</p>

## What is hasr?

In most warehouses that run ERPNext, receiving and stock counts still happen on paper and are typed in later.
hasr puts that work on the phone the warehouse worker already carries.

hasr is a Frappe app installed **on the same site as ERPNext**. Workers open `https://<your-site>/hasr`, pick a
purchase order and scan what arrives, or count their zone of a stock count. The phone only creates **drafts**; a
supervisor reviews them in Desk and approves. ERPNext stays the source of truth for items, barcodes, units, orders and stock, and hasr never changes
ERPNext's code.

> **Version 1.1:** receiving against purchase orders, stock counts, shelf locations, missing item reports, transfers
> between warehouses, returns to suppliers, the Hasr Dashboard and a weekly supplier scorecard by email, online and
> offline, in English and Arabic. What changed is in [CHANGELOG.md](CHANGELOG.md).

## Features

The full guide, with screenshots: **[docs/FEATURES.md](docs/FEATURES.md)**

**On the phone (warehouse worker)**
- **Add to the home screen** and it opens like an app, with the hasr icon and its name in the app language.
- **Scan, then quantity.** A scan opens the item: a large photo, its description and the ordered quantity, then
  a keypad for how many arrived. The unit comes from the barcode (a case barcode opens in cases).
- **Check the item.** Opening an item by hand starts with a scan (or the item code) to confirm it is the right product.
- **Expiry dates and batches.** Six digits on the keypad (`150327` = 15/03/2027), month-and-year only, the last date
  used, several dates in one delivery. Expired goods are refused, short shelf life is flagged.
- **GS1 codes.** The long codes on cartons and medicines find the item and fill in the expiry date by themselves.
- **Wrong items are refused clearly.** An item that is not on the order says so at once. If it came with the
  shipment, the worker reports it for the supervisor.
- **Unknown barcodes and items that do not match their photo** are reported with a picture.
- **Supplier offers** (a setting): enter how many of the received units were free.
- **Damaged and rejected goods** (a setting): how many, why and a photo; they go to a quarantine warehouse.
- **Blind receiving** (optional, per supplier too): the worker counts what arrived without seeing the order.
- **Sent back** shipments show in red with the supervisor's note; the screen stays on while receiving or counting.
- **Supplier invoice:** the invoice number (required, a setting) and photos or a PDF of the invoice.
- **Shelf locations** on every line, and **Item missing from its shelf**: the worker reports it, the supervisor
  starts a quick count of that one item.
- **Works offline.** The app opens without a connection; scans and quantities wait on the phone and are sent in
  order when it is back. Each scan carries an ID, so a retry never counts twice.

**Stock counts**
- **Full or cycle counts** of a warehouse, an item group, a brand, chosen items, items due by **ABC class**,
  problem items or a **shelf location** (every item on A-03), split into **zones** with one counter each. Items
  are listed in shelf order.
- **Blind**: the phone never shows the system quantity, nor does Desk to a supervisor who counts. Batch items are
  counted per batch.
- Differences outside tolerance are **recounted by someone else**; the supervisor **test-counts** a sample, and a
  test count that changes a quantity is approved by a second person.
- Optional **stock freeze** during the count, lifted on approval or after a maximum time. Stores that sell around
  the clock can count without one: each balance is taken when the item is counted.
- Approval creates a **Stock Reconciliation** with a reason for every difference. An **accuracy report** per
  warehouse, ABC class and month.

**Returns to suppliers**
- Rejected, expired, near-expiry and damaged goods go back from the phone, traced to the receipts they came on;
  approval creates Purchase Receipt returns, and a draft debit note for what was already invoiced.

**Transfers between warehouses**
- Scanned onto the truck at one branch and again on arrival at the other, blind; each end's supervisor approves.
  ERPNext's in-transit flow: one Stock Entry into transit, one out of it, with shortages lost in transit or sent
  back, damaged units to the rejected goods warehouse. Can start from a Material Request.

**In Desk (supervisor)**
- **Receipt review:** summary, every line with its status, the invoice, and decision cards.
- **Decisions:** accept an over-receipt or return the excess; return a wrong item or **add it to the purchase order**;
  link or dismiss an unknown barcode; confirm or remove a reported mismatch; send the shipment back.
- **Approve** creates the Purchase Receipt as a draft, or submits it. Batches, the invoice files and the invoice
  number go with it, and on to the Purchase Invoice.
- **Today's Shipments:** one click approves a shipment that matches its order exactly.
- **Review on the phone:** supervisors review, decide, send back and approve from the phone too, with the same
  rules as Desk.
- **Dashboard:** a supplier scorecard and receiving, counting and operations figures for managers, filtered by
  period, warehouse, supplier and company. The scorecard can go out **by email every week**.
- **Locked down:** records change only through hasr's checks, never by editing them directly; uploads are checked.
- **Separation of duties:** approver roles are a setting, nobody approves what they received, and every line is
  checked against the user's warehouses.
- **Activity log:** every change made through hasr, on the phone, in Desk or by a scheduled job, is recorded:
  who, when, from which phone, on which shipment or count, and whether it was done, refused or failed. Nobody
  can edit it.

**In ERPNext**
- Purchase Receipts keep the order's unit and link to the order; one row per batch.
- Stock Reconciliations post only the counted differences, batch by batch.
- Free goods become a free row at price 0 with a Pricing Rule, so the item's cost is spread over all units.
- Rows added to an order go through ERPNext's own *Update Items*.
- English and Arabic (right-to-left) throughout; the app follows the device language.

<p align="center">
  <img src="docs/screenshots/desk-review.png" width="760" alt="Supervisor review in Desk">
</p>

## Installation

You need a [Frappe bench](https://github.com/frappe/bench) with **ERPNext v15 or v16** installed.

```bash
cd ~/frappe-bench
bench get-app https://github.com/mohammedsafaaxp/Hasr
bench --site your-site.local install-app hasr
```

That's it. Installing creates the **Hasr Counter** and **Hasr Supervisor** roles, the **Hasr Settings** page and
an Item field *Storage*. `bench get-app` builds the phone app for you (Node 20+ for v15, Node 24 for v16).

On a production bench, restart afterwards:

```bash
bench restart
```

### Staging and production

- **Staging:** the `staging` branch has the next version first, for a test site.
- **Production:** `main` gets it once it has been tested on staging.

```bash
bench get-app https://github.com/mohammedsafaaxp/Hasr --branch staging   # test site
bench get-app https://github.com/mohammedsafaaxp/Hasr --branch main      # production
```

### Try it with demo data

On a test site (it adds invented items, orders and stock):

```bash
bench --site your-test-site.local execute hasr.demo.setup
```

It also fills the dashboard: eight approved shipments over the last days (exact, short, over, with rejected and
free goods, one sent back first), an approved count of shelf C-03 with a recount and reasons, shelf locations and
an open missing item report. It prints the demo users; set their passwords in Desk.

### Frappe Cloud

Add the app from this repository to your bench group, then install it on the site. Shared hosting plans that do
not allow custom apps cannot run hasr.

## Setup

1. **Items:** add barcodes under *Item → Barcodes*. For a case barcode set its unit (e.g. *Box*) and add the
   conversion under *Item → Units of Measure* (1 Box = 12 Nos). A photo and a description help workers tell
   similar products apart.
2. **Workers:** give them the **Hasr Counter** role. To limit someone to some warehouses, add ERPNext
   **User Permissions** on *Warehouse*.
3. **Supervisors:** give the **Hasr Supervisor** role and the right to create Purchase Receipts and Stock
   Reconciliations (for example *Stock Manager*). To add items to an order they also need to change Purchase
   Orders. Installing hasr lets Hasr Supervisor read Batches, which approving counts of batch items needs.
4. **Hasr Settings** (System Manager): each option explains itself on the page (invoice number, short shelf life warning, GS1
   codes, supplier offers, approver roles, one-click approval, and for counts: freeze, test counts, ABC classes
   and tolerances).

## How it works

1. The worker opens **`/hasr`** on the phone and signs in with their ERPNext account.
2. They pick a purchase order (only submitted, open orders for their warehouses are listed).
3. They scan an item, check it against its photo and type how many arrived, then the expiry date if it has one.
4. **Finish shipment and send for review** moves the shipment to *Pending Approval*.
5. The supervisor opens it in **Desk → Hasr Receiving Session**, makes the decisions and clicks **Approve and
   create Purchase Receipt**. Stock moves only when that Purchase Receipt is submitted.

For a stock count: **Desk → Hasr Count Session → New**, choose the scope and the zones, **Start count**. Counters
find it under the **Count** tab; the supervisor closes counting, has differences recounted, gives reasons and
approves. See [docs/FEATURES.md](docs/FEATURES.md#stock-counts).

Camera scanning needs HTTPS (or `localhost`). Hardware scanners work anywhere.

## Development

```bash
# tests
bench --site your-site.local set-config allow_tests true
bench --site your-site.local run-tests --app hasr

# phone app
cd apps/hasr/frontend
yarn
yarn dev      # Vite dev server, proxies to your bench
yarn build    # writes hasr/public/frontend and hasr/www/hasr.html
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. All ERPNext calls go through
[`hasr/erpnext_adapter/`](hasr/erpnext_adapter), the only place that imports `erpnext`; that is what keeps v15 and
v16 working. Translations live in [`hasr/translations/ar.csv`](hasr/translations/ar.csv).

<p align="center">
  <img src="docs/screenshots/ar-wrong-item.png" width="230" alt="A wrong item, not on this purchase order">
  <img src="docs/screenshots/ar-offer.png" width="230" alt="Free quantity from a supplier offer">
</p>

## License

[GNU General Public License v3](LICENSE). Test data and screenshots use invented names.

Help: [SUPPORT.md](SUPPORT.md) · Privacy: [PRIVACY.md](PRIVACY.md) · Terms: [TERMS.md](TERMS.md)
