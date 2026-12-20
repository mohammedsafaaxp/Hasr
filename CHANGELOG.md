# Changelog

## 1.1.0 — 2026-12-19

Shelf locations, missing item reports, the weekly scorecard email and the Hasr Dashboard. Works on ERPNext v15
and v16; a 1.0.0 site upgrades with `bench migrate`.

### Item locations and missing items
- **Hasr Item Location**: one shelf, rack or bin per item and warehouse (`A-03-2`). The phone shows it when
  receiving, counting and on the item's details; counts list their items in shelf order.
- A count can cover a **location**: every item whose shelf starts with what is typed (`A-03`).
- **Item missing from its shelf** on the phone: one report per item and warehouse, reporting again adds to it.
  The supervisor starts a **quick count** of that one item or dismisses the report; approving the count resolves
  the open reports with what it found. Open reports also count as problem items.

### Weekly supplier scorecard
- Hasr Settings → **Send the Weekly Scorecard**: the scorecard for the last 7 days by email every week, to a list
  of addresses, for all or one company and warehouse. **Send it now** sends it at once; sends are in the
  activity log.

### Upgrade from 1.0
- CI installs 1.0.0 with data, migrates to this version and checks the data and the new doctypes.

### Demo data
- `hasr.demo.setup` also fills the dashboard: approved shipments of every kind, an approved count of shelf C-03
  with a recount, shelf locations and a missing item report.

### Dashboard
- **Hasr Dashboard** (`/app/hasr-dashboard`) is a Frappe workspace like ERPNext's own dashboards: 10 Number Cards
  and 11 Dashboard Charts for receiving (shipments, waiting now, hours to approve, exact lines, sent back; shipment
  status, waiting time, how lines arrived, problems, rejected goods by reason, day by day) and stock counts
  (accuracy, recounts, value of differences; accuracy by day and ABC class, differences by reason, gains and losses
  by warehouse). Each chart filters by period, warehouse, supplier and company; warehouse permissions apply.
- It explains itself: a paragraph beside every chart (what it shows, how it is counted, how to read it) and under
  every row of cards (what each number means, higher or lower is better), all in Arabic too.
- New reports: **Hasr Supplier Scorecard** (fill rate, on time, rejected, over-receipts, reports, missing invoice
  numbers, time to approval, score), **Hasr Receiving Problem Items**, **Hasr Count Differences by Item** and
  **Hasr Scans per Worker**, each explaining its columns. The **Scorecard** button on a Supplier opens the report.

### Transfers between warehouses
- A **Transfer** tab on the phone with *To send* and *On the way to us*. The sending branch scans what goes on the
  truck (batch from the GS1 code or chosen from the shelf, limited to what is there), records the driver, plate and
  an optional seal number and photo; its supervisor approves and the goods move into the company's in-transit
  warehouse. The receiving branch scans what arrived without seeing what was sent, damaged units with a reason and
  a photo; its supervisor sees sent against received and decides each difference (lost in transit, back to the
  source; extra units not booked or taken from the source). Optionally started from a Material Request.
- Neither approval by the person who did the work; the receipt not by the dispatcher either. Warehouse
  permissions, count freezes, the offline queue and the activity log (area Transfers) at both ends.

### Returns to suppliers
- A **Return** tab on the phone: rejected goods, expired and near-expiry batches and damaged goods go back to one
  supplier from one warehouse, limited to what is on the shelf and was bought from that supplier, traced to the
  receipts they came on. Driver, vehicle plate and a photo of the signed paper at handover; works offline.
- Approval in Desk creates Purchase Receipt returns (one per original receipt, drafts or submitted); goods
  already invoiced get a draft debit note when the return is submitted, or a clear note that one is needed.
- Hasr Settings → Near Expiry (days).

### Receiving
- **Damaged and rejected goods:** with a Rejected Goods Warehouse set in Hasr Settings, the worker records how
  many units are refused, why and a photo; approval receives them into that warehouse.
- **Close the rest of the order** when the supplier will not send it: done when the Purchase Receipt is submitted.
- Serial-numbered items are refused clearly instead of failing in ERPNext later.
- The phone records rejected units (quantity, reason, note, photo) and marks serial items.
- Desk shows "does not match" reports with their photo, to decide them there.
- **Blind receiving (optional):** Hasr Settings → Blind Receiving, off by default, with a per-supplier choice.
  The worker's phone gets no ordered quantities and no over-receipt warnings; the supervisor reviews as before.
  Fixed when the shipment starts.
- A shipment the supervisor sent back shows as a red *Sent back – fix it* on the home screen, with the note at
  the top of the shipment.
- The screen stays on while a shipment or a count zone is open.
- Arabic: the rejected-goods step's button reads "تم" (no longer "مكتمل", the filter's word); "Send back" and the
  send-back question use "العادّ" like the rest of the app.
- **Supervisor review on the phone:** shipments waiting for approval, the full review with photos, every
  decision, send back with a note and approve, through the same API as Desk. Nothing is queued offline.

### Fixes
- An accepted over-receipt that would be submitted explains that ERPNext lets only the role in Stock Settings →
  *Role Allowed to Over Deliver/Receive* submit it, instead of failing in ERPNext.
- Percentages on the dashboard cards show one decimal.
- Shelf location and item code on a count line are no longer run together.
- Capping an over-received line takes the excess off its nearest expiry date first, so approval is no longer
  blocked by expiry dates that add up to more than is received.
- "2,5" is refused instead of being read as 25; Arabic-Indic digits are accepted.
- A count sent twice at the same moment is a duplicate, not a database error; 0.9999999 of a box is one box.
- A scan that fails no longer leaves its expiry-date change on the line. Barcode parsing on the phone and the
  server follows the same test cases.
- A count's Stock Reconciliation submitted later posts the balance of that moment, and no longer re-prices the
  stock at an old rate.
- Free goods work with Buying Settings "Purchase Order Required".
- Queued scans are kept, not lost, when the sign-in expires or the server restarts; sound on iPhone; signing
  out offline no longer stops the app from opening.

### Security
- A draft stock count cannot hold counts planted before it starts.
- A supervisor who counts in a count sees it blind while it is open.
- An approver who adds an item to the order does not approve that shipment; purchase prices stay off the phone.

### Phone app
- Instant beep when a known barcode is scanned, offline too; a list of what waits to be sent with "Send now";
  camera light; larger buttons for gloves.

### Activity log
- Every change made through hasr is recorded in **Hasr Activity Log**: receiving, stock counts, scans sent from
  the phone and the scheduled jobs (expired freezes, ABC classes). Each record has the user, the phone, the IP
  address, the shipment or count, its purchase order or warehouse, how long it took and whether it was done,
  refused or failed.
- A refused or failed action changes nothing, and its record is kept, so a supervisor sees what was tried.
- Photos and invoice files are never copied into the log. Nobody can edit the log by hand; Log Settings clears
  records after a year by default.
- An **Activity** button on shipments and stock counts in Desk.

## 1.0.0 — 2026-11-10

First public release. Works on ERPNext v15 and v16, in English and Arabic.

### Receiving
- Receive against a submitted purchase order from the phone at `/hasr`, several shipments per order, one open
  shipment per order at a time.
- Scan, then type the quantity on an in-app keypad; the barcode decides the unit (a case barcode counts cases).
- Check the item against its photo before counting; an item that is not on the order is refused clearly and can
  be reported for the supervisor.
- Expiry dates on a six-digit keypad, month-and-year packs, several dates per delivery; ERPNext batches are
  created on approval, one receipt row per batch.
- GS1-128 and GS1 DataMatrix codes: the GTIN finds the item, the expiry date fills itself in.
- Supplier invoice number and photos or PDF, carried to the Purchase Receipt and the Purchase Invoice.
- Supplier offers: free goods as free rows with a Pricing Rule, so the cost is spread over all units.
- Unknown barcodes and items that do not match their photo are reported with a picture.

### Stock counts
- Full and cycle counts by warehouse, item group, brand, chosen items, ABC class due, or problem items.
- Zones with one counter each; blind counting per batch on the phone; recount by someone else; supervisor
  test counts; a reason for every difference.
- Optional stock freeze during a count, lifted on approval, cancellation, by hand or after a maximum time.
- Approval creates a Stock Reconciliation for the differences; weekly ABC classification; inventory accuracy
  report.
- Several counters can save to the same count at the same moment; whole-unit items are counted in whole numbers;
  without a freeze a recount is compared with the balance at the recount.

### Review and control
- Desk review of shipments and counts; Today's Shipments with one-click approval of matching shipments.
- Approver roles in Hasr Settings; nobody approves what they received or counted, or a count where their own test
  count changed a quantity; warehouse access from ERPNext User Permissions.
- Records change only through hasr's checks; uploads are checked; the phone never sees stock balances.

### Phone app
- Installs to the home screen with its own name and icon, in the app language.
- Works offline: the app opens without a connection, scans, quantities and counts wait on the phone and are sent
  in order. Each scan carries an ID, so nothing counts twice, and what waits on a shared phone is sent only by the
  person who scanned it.
