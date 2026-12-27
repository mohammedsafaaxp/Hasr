# hasr features

What each part of hasr does, for the people who use it: receiving on the phone, stock counts, and review in Desk.

## Receiving on the phone

### Add it to the home screen
Open `https://<your-site>/hasr` on the phone and choose *Add to Home Screen* (Safari) or *Install app* (Chrome).
The shortcut gets the hasr icon and opens full screen like an app. Its name follows the app language:
*hasr* in English, *حَصر* in Arabic. Installing needs HTTPS, as the camera does.

### Pick a purchase order
The home screen lists submitted, open purchase orders for the worker's warehouses, with the supplier and how
many items are left. One shipment per order is open at a time, so two phones never receive the same order twice.

Each order shows where it stands, counting shipments that are still waiting for the supervisor:

| Status | Meaning | Opens |
|---|---|---|
| a date, *Today*, *late* | nothing received yet | yes |
| *Partial 1 of 2* | some items are received or waiting for approval, others are still to come | yes |
| *In progress* | your shipment is open | yes |
| *Sent back – fix it* (red) | the supervisor sent your shipment back; their note is at the top of the shipment | yes |
| *Being received* | someone else's shipment is open | no |
| *Waiting for approval* | everything is received and waiting for the supervisor | no |

The list refreshes when you come back to it.

<img src="screenshots/en-home.png" width="230" alt="Purchase orders waiting to be received">

### Scan, then quantity
The default mode. Scan a barcode (camera or hardware scanner) and the item opens:

1. **The item, large:** photo (tap to enlarge), name, brand, code, description and the ordered quantity.
2. **How many arrived:** a keypad on the screen, so the phone keyboard never covers it. The unit comes from the
   barcode: a case barcode opens in cases (1 box = 12 pieces is shown). What you type is the total for the line.
3. **Expiry date** for batch items (below).

Opening an item from the list by hand starts with a **check**: scan the carton or the item, or type the barcode or
item code. A match goes on; a barcode of another product is shown in red with *Report to the supervisor*.

*Each scan = 1* is the other mode, for counting carton by carton. A barcode the phone knows beeps and counts on
screen at once, also without a connection. If the server later refuses that scan, the count goes back, the phone
buzzes and a red message stays until you tap it.

**Scanning with the camera** reads the codes found on goods (EAN-13, EAN-8, UPC-A, UPC-E, Code 128, DataMatrix,
QR). Where the phone has a light, a button turns it on for dark shelves. After a minute without a scan the camera
stops to save the battery; tap the picture to start it again.

<img src="screenshots/ar-check.png" width="230" alt="Checking the item"> <img src="screenshots/ar-quantity.png" width="230" alt="Typing the quantity">

### Item details
*Item details* on an item shows everything that helps tell it apart: photos (swipe, tap to zoom), name, code,
brand and description; every barcode with the unit it counts (*1 Box = 12 Nos*); shelf life, storage, whether
an expiry date is needed at receipt, and when it was last received. Stock balances are never shown on the phone.

<img src="screenshots/en-item-details.png" width="230" alt="Item details">

### Expiry dates and batches
For batch-tracked items:
- Type six digits as printed on the pack: `150327` is 15/03/2027. A date that does not exist (31/02) is refused at once.
- **Month and year only** for packs that print no day: `0327` becomes the last day of March 2027.
- **Last date** fills the date used last time for this item in one tap.
- **+ Another date** when one delivery has several dates: give each date its quantity, the last one takes the rest.
- Days left are shown next to the date; short shelf life is flagged, expired goods cannot be received.

On approval hasr creates one ERPNext Batch per date and one Purchase Receipt row per batch.

<img src="screenshots/ar-expiry.png" width="230" alt="Expiry dates">

### GS1 codes
Many cartons and medicines carry a long GS1 code (GS1-128 or DataMatrix) with the product's GTIN, the lot and
the expiry date. hasr reads it, as the camera or a hardware scanner sends it:
- The GTIN finds the item, whether its barcode is stored as GTIN-14, EAN-13, UPC-A or EAN-8.
- The **expiry date fills itself in** on the expiry step; a second date on the same delivery becomes a new row.
- With *Each scan = 1*, every scanned carton adds to the row of its own date. Undo takes it off that date again.
- An expired date is refused at the scan.

Turned on by default in **Hasr Settings → Read GS1 Barcodes**.

### Wrong items
A scan of an item that is not on this order is refused with the reason (not on the order, already fully received,
or for a warehouse you do not receive into). Put it aside, or, if it came with the shipment, **report it** with the
quantity: the supervisor then returns it or adds it to the order.

A barcode that belongs to no item opens *Unknown barcode*: take a photo, add a note, send it to the supervisor. The
phone never creates items.

<img src="screenshots/ar-wrong-item.png" width="230" alt="Wrong item"> <img src="screenshots/en-unknown.png" width="230" alt="Unknown barcode">

### Supplier offers (free goods)
Turned on in **Hasr Settings → Free Quantity from Supplier Offers**. The quantity step then has two boxes: the
received total and *of which free*. 12 received with 2 free means 10 paid and 2 free.

<img src="screenshots/ar-offer.png" width="230" alt="Free quantity">

### Damaged and rejected goods
Turned on by naming a **Rejected Goods Warehouse** (quarantine) in **Hasr Settings**. On an item's quantity
step, *Damaged or rejected* records how many of the received units are refused, why (damaged, expired or short
shelf life, wrong temperature, other), a note and a photo. They still count as delivered by the supplier; on
approval they are received into the rejected goods warehouse, apart from good stock, and the photo goes with the
Purchase Receipt. For batch items the rejected units come off the first expiry date. A shipment with rejected
goods is always reviewed: it is never approved with one click. Without a connection the quantity, reason and
note wait on the phone with the scans; the photo is not kept (phone storage is kept for the scans), so add it
again once the connection is back.

### Blind receiving (optional)
Off by default. Turn it on in **Hasr Settings → Blind Receiving**, or per supplier on the **Supplier** form
(*Blind Receiving*: Use Hasr Settings / Blind / Not blind; the supplier's choice wins). On a blind shipment the
worker does not see what was ordered: no *Ordered* quantity, no "8 / 10", no over-the-limit warning. They count
what arrived and type it; the list shows each item as *counted* or *not counted yet*. The server leaves the ordered
quantities out of everything the worker's phone receives, the Desk form masks them for that worker, and Desk lists
leave the shipment out for them. The supervisor's review shows everything, and over and short are decided as
usual. A shipment is blind or not from the moment it starts: changing the setting does not change open shipments.

### The screen stays on
While a shipment or a count zone is open, the phone's screen does not turn off by itself (on phones whose browser
supports it). It may turn off again once the shipment is sent or the zone is handed over.

### Serial-numbered items
hasr does not take serial numbers yet. An item with serial numbers is refused clearly when it is scanned or
opened: receive it in ERPNext. Stock counts leave serial items out.

### Supplier invoice
Before finishing, the worker types the invoice number (required when the setting is on) and can add photos or a
PDF of the invoice. They go to the Purchase Receipt and, when it is billed, to the Purchase Invoice, where the
supplier invoice number is filled in.

<img src="screenshots/en-invoice.png" width="230" alt="Supplier invoice">

### Works without a connection
Cold rooms and back stores often have no signal. Once the app has been opened online:
- **It opens offline**, from the home-screen icon too, with the last list of orders and the shipments you had open.
- **Scans and typed quantities wait on the phone** and are sent in order when the connection is back. Each scan
  carries its own ID, so sending it twice counts it once. The header shows how many are waiting; tap it for the
  list: what each one is, how long it has waited, what went wrong the last time, and **Send now** to try at once.
- **Nothing waiting is lost.** No connection, a timeout or a server that is restarting: the phone keeps the scan
  and tries again, waiting a little longer each time. Only a scan the server refuses (a quantity it does not
  accept, a shipment that is not yours) is taken off, with the reason on screen.
- **Sign-in expired:** the waiting scans stay on the phone and sending pauses. The page says *Sign in again.
  {N} scans are kept on this phone.*; after signing in they are sent.
- **Phone storage full:** the saved copies of pages are removed first to keep the waiting scans. If even that is
  not enough, a red warning asks you to keep the app open and connect.
- Item photos and details you have seen stay on the phone.
- Starting a new shipment, sending photos and finishing a shipment need the connection; finishing waits until
  everything on the phone has been sent.

Three sounds: one short beep (counted), two beeps (check this line), a long buzz (refused), loud enough for the
warehouse floor; on iPhone the sound starts after the first tap in the app. Signing out removes the saved data
from the phone, but the app still opens offline, on the sign-in page. With scans still waiting, signing out
asks first (*{N} scans have not been sent yet. Sign out anyway?*); they stay on the phone for when you sign in
again.

Buttons a worker taps while scanning are at least 48 px high, for gloves. The scan field keeps the focus for a
hardware scanner without opening the phone keyboard; tap it to type.

## Stock counts

Counting follows common audit practice (ISA 501, cycle counting by ABC class): counts are blind, every difference
is recounted by someone else, and every posted difference has a reason.

### Set up a count (supervisor, in Desk)
Open **Hasr Count Session → New**:
- **Warehouse** and **Count Type**: *Full* (everything in scope at one moment) or *Cycle* (a small batch while
  work goes on).
- **Scope**: the whole warehouse, an item group, a brand, chosen items, the items *due by ABC class*,
  *problem items* (a difference in the last 180 days, a negative balance, or an open missing item report), or a
  **location**: every item whose shelf starts with what you type (`A-03` takes A-03-1, A-03-2…).
- **How counters enter counts**: *Scan* each item, or pick from a *List*.
- **Zones**: an aisle, a shelf or a cold room, with one counter each.
- **Freeze stock** (optional): sales, receipts and transfers of these items in this warehouse are refused until the
  count is approved. A freeze lifts by itself after the hours set in Hasr Settings.
  A store that sells around the clock (a dark store, a pharmacy) is better off counting without a freeze: orders
  keep moving, and each item's balance is taken when it is counted, so sales during the count do not show as a loss.

**Start count** takes the balances and sends the count to the counters' phones.

### Count on the phone
The **Count** tab lists the counts you are part of. Scan an item (or pick it from the list), choose the batch for
batch items (a GS1 code picks it by itself), and type how many are on the shelf, in any of the item's units.
Typing again replaces your earlier number. Items whose unit is never split (pieces, bottles) take whole numbers
only. Counting works offline; counts are sent when the connection is back, and only under the name of the person
who counted them, also when someone else uses the phone in between.

**The phone never shows the system quantity.** When your zone is done, **Finish zone and hand over**.

<img src="screenshots/en-count.png" width="230" alt="Counting a zone"> <img src="screenshots/en-count-qty.png" width="230" alt="Typing the count">

### Review, recount and approve
- **Close counting**: zone counts add up per item and batch. Anything not counted is taken as not found.
- A line outside its **tolerance** (by ABC class) goes to **recount**. *Give recount to…* someone who did not count
  it the first time; they see only those items, blind.
- A sample of the lines that matched is **test-counted** by the supervisor (*Enter test counts*). A test count that
  differs wins, and then another approver has to approve the count.
- **Finish review**, give a **reason** for each difference (theft, damage, receiving error, picking error, unit
  of measure error, unknown, other), then **Approve**. Whoever counted cannot approve, nor can a supervisor whose
  test count changed a quantity.
- Approval creates a **Stock Reconciliation** for the differences only, batch by batch: the balance at that
  moment plus the counted difference, so sales since the count stay in the books. Submit it at once or later; a
  freeze lasts until it is submitted. When it is submitted later, its quantities are worked out again at that
  moment. A count corrects quantities only: what the stock (or a batch) is worth stays as it is in ERPNext. Cancelling a submitted reconciliation puts the count back to *Pending Approval*.
- Without a freeze, an item's balance is taken when it is counted, and again when it is recounted, so sales in
  between do not show as a loss.

<img src="screenshots/desk-count.png" width="760" alt="Count review in Desk">

### ABC classes and accuracy
- Every week each warehouse's items are classed **A, B or C** by the value used in the last 12 months (80% / 95%
  by default). The class sets the tolerance and how often an item is due for a count (*ABC Due* scope).
- **Hasr Inventory Accuracy** (report): the share of counted lines within tolerance per warehouse, ABC class or
  month, with the value of gains and losses.

## Item locations

Each item can have one **location** per warehouse: the shelf, rack or bin as the warehouse labels it (`A-03-2`).
Add them in Desk under **Hasr Item Location** (one row per item and warehouse, or import a sheet with Data
Import). They are written in capitals without spaces around the dashes, so `a - 03 -2` is saved as `A-03-2`.

- The phone shows the location on every line when receiving, so the worker knows where the goods go, and on the
  item's details.
- A count lists its items in **shelf order**, so the counter walks the aisle once, and shows each item's shelf.
- A count can cover **part of the warehouse** by location (see *Scope* above).

<img src="screenshots/en-count-location.png" width="230" alt="A count of aisle C in shelf order">

## Missing items

When a worker cannot find an item on its shelf, they say so from the phone (**Home → Item missing from its
shelf**): choose the warehouse, scan the item or type its code, add a note if they want. One report is kept per
item and warehouse: reporting it again while it is open adds to the same report (*reported 2 times*).

The supervisor sees the reports in Desk (**Hasr Missing Report**) and either:
- **Quick count**: a count of that one item, started at once and given to the counter they choose. When it is
  approved, every open report of that item in that warehouse is resolved with what the count found.
- **Dismiss**, with a reason.

Open reports also put the item into a *problem items* count. The worker sees what they reported and where it
stands.

<img src="screenshots/en-missing.png" width="230" alt="Reporting a missing item"> <img src="screenshots/ar-missing.png" width="230" alt="The same in Arabic">

## Returns to suppliers

Goods go back to the supplier by kind, from the phone's **Return** tab:

- **Rejected at receipt:** what sits in the Rejected Goods Warehouse (Hasr Settings) from that supplier's receipts,
  with the reason and photo recorded when it arrived.
- **Expired** and **near expiry** batches (within Hasr Settings → *Near Expiry (days)*, 30 by default).
- **Damaged in store:** the worker scans the item (GS1 codes find the batch), types how many, picks a reason and
  takes a photo.

The worker chooses the supplier and the warehouse (or *Rejected goods*), sees the suggestions by kind, scans what
is handed over and types quantities on the keypad. Never more goes back than is on the shelf and was bought from
that supplier, less what other returns hold. Each line is traced to the Purchase Receipt it came on, the newest
first. Handing over records the driver, the vehicle plate and a photo of the paper the driver signed. Quantities
wait on the phone when it is offline and are sent once each.

The supervisor reviews it in **Desk → Hasr Return Session** and approves (not their own return). hasr creates one
**Purchase Receipt return** per original receipt (`return_against` it, negative quantities, the same batch and
rate), as drafts or submitted. When the supplier already invoiced the goods, a **draft debit note** is prepared
from the return once it is submitted, against that invoice, by someone who may make Purchase Invoices; otherwise
the return and the review say that one is needed. Items frozen for a stock count are not returned.

## Transfers between warehouses

Goods go from one branch to another through the company's **in-transit warehouse** (Company → *Default In-Transit
Warehouse*, a warehouse of type Transit). The phone's **Transfer** tab has two lists: *To send* and *On the way to
us*.

**Loading (sending branch).** The worker starts a transfer from their warehouse to any other warehouse of the
company, or picks a **Material Request** of type Material Transfer: its items are the list to load, with what is
still requested. They scan what goes on the truck: a GS1 code finds the batch, otherwise they choose it from the
batches on the shelf; units and the keypad as when receiving. Never more than is on the shelf, less what other
transfers and returns from that warehouse hold. Handing over records the driver, the vehicle plate and, when there
is one, the seal number and a photo of it. A supervisor of the sending warehouse approves (not their own load):
hasr submits a **Material Transfer with Add to Transit** into the in-transit warehouse, linked to the Material
Request up to what it asked for. The goods have left the shelf.

**Receiving (receiving branch).** The transfer appears *on the way* for the workers of the receiving warehouse.
One of them taps *It arrived* and scans what is there, **blind**: no quantity that was sent, nor the seal number,
reaches the phone (nor Desk, for them), until it is received. Damaged units are counted apart, with a reason and a
photo. They type the seal number they see and send it for approval.

**Approving the receipt.** A supervisor of the receiving warehouse, who neither received nor dispatched it, sees
sent against arrived per item and batch, the damaged units and whether the seal matches, and decides each
difference:

- **Shortage:** *Lost in transit* (with a reason) leaves it in the in-transit warehouse; hasr creates nothing for
  it, marks the transfer *Lost in Transit* and adds a comment to the entry into transit. Writing it off is an
  accounting decision taken in ERPNext. *Back to source* returns it to the sending warehouse.
- **Extra units:** *Not booked* (default; a stock count settles them), or *From source* when they were sent without
  being scanned: a plain Material Transfer moves them from the sending warehouse.

hasr submits one **Material Transfer out of transit** against the first entry: good units to the receiving
warehouse, damaged units to the Rejected Goods Warehouse (Hasr Settings; the receiving warehouse when none is set),
the shortage sent back to the sending warehouse. Items frozen for a stock count at either end are refused. Scans
wait on the phone when it is offline and are sent once each. A transfer is cancelled only before it is approved;
once on the way it is received.

## Review receipts in Desk

Open **Hasr Receiving Session** for a shipment in *Pending Approval*.

- **Summary and lines:** ordered, received, free, expiry dates and a status for every line.
- **Over-receipts** above ERPNext's allowance: *Accept all* or *Accept the ordered quantity and return the rest*.
- **Items not on the order:** *Return to supplier* or **Add to the purchase order**: enter the quantity, the rate
  (taken from the supplier's price list or the last purchase rate) and the expiry date for batch items. A row is
  added to the purchase order with ERPNext's *Update Items* and received on this shipment.
- **Unknown barcodes:** link to an item on the order (the barcode is added to the item), or dismiss.
- **Items that do not match their photo:** compare the expected and received photos, then confirm or remove the quantity.
- **Rejected goods:** how many, why, the note and the photo, for every line.
- **Send back** with a note, or **Approve and create Purchase Receipt** (draft, or submitted). When the worker
  said the supplier will not send the rest, the approval can also **close the rest of the purchase order**: it is
  closed when the Purchase Receipt is submitted (ERPNext needs the order open until then), with a comment on the
  order.

**Today's Shipments** (`/app/hasr-today`) lists the shipments waiting today. One that matches its order exactly
is approved with one click; the others show why they do not match.

**Separation of duties:** who approves is a setting, nobody approves a shipment they received, and the approver
needs access to every warehouse on it. An approver who adds an item to the purchase order sets its quantity and
rate, so another approver approves that shipment. A worker only sees the lines of their own warehouses.

<img src="screenshots/desk-review.png" width="760" alt="Review in Desk">

### Review on the phone

Supervisors (and approvers) see **Shipments to review** on the phone's home screen: the shipments waiting for
approval, longest waiting first, with the supplier, order, worker, how long it has waited and how many things
to check. A shipment opens the same review as Desk: the summary, decision cards (over-receipt, "does not match"
reports with their photo, unknown barcodes and items not on the order), the supplier invoice photos, and every
line with ordered and received quantities, free goods, rejected goods with their reason and photo, and expiry
dates. Photos open full screen to zoom.

**Approve** asks the same questions as Desk (submit the receipt now, close the rest of the order) and **Send
back** needs a note for the worker. The phone calls the same server functions as Desk, so the same rules apply:
when the supervisor may not approve (they received the shipment, added items to the order, or lack a warehouse),
the reason is shown instead of the button. These actions need a connection: they are never queued offline, and
without one the review shows the last saved copy with a note.

## Dashboard

**Hasr Dashboard** (`/app/hasr-dashboard`, for Hasr Supervisor, Stock Manager and System Manager) is a Frappe
workspace built from standard **Number Cards**, **Dashboard Charts** and reports, like ERPNext's own dashboards.
It explains itself: a "How to read this dashboard" note at the top, a short intro under each section, a paragraph
under each row of cards saying what every number means and whether higher or lower is better, and a paragraph
beside every chart with *What it shows*, *How it is counted* and *How to read it*. It only reads.

Figures cover the last 30 days unless a chart's filter (the funnel button on the chart) says otherwise; every
chart filters by period, warehouse, company and, for receiving, supplier. A user limited to some warehouses (User
Permissions) only sees shipments, lines, counts, scans and log records of those warehouses. Counters do not see
the cards or charts. A dash (—) means there is nothing to count yet.

A **shipment in the period** is a receiving session handed in for approval (waiting, approved, or sent back)
whose hand-in time falls in the period. A shipment belongs to a warehouse when one of its lines goes there;
with a warehouse filter, the line figures only count that warehouse's lines.

**Receiving cards:** shipments received; waiting for approval now (at this moment, without the period); median and
90th percentile hours to approve (from hand-in to approval, approved shipments); lines exactly as ordered (paid
quantity equals what was still expected, nothing over, free or rejected; lines with nothing expected and nothing
received are left out); sent-back rate.

**Stock count cards** (approved in the period; the supplier filter does not apply): counts approved; accuracy
(counted lines with zero difference); recount rate (lines that needed a second count); value of the differences
at the valuation rate stored on the line. Counted lines are those counted, recounted or with a system balance, as
in the Inventory Accuracy report.

| Chart | What it counts |
|---|---|
| Where the shipments are | The period's shipments by status now; still being received is counted at this moment. |
| How long shipments wait for approval | Approved shipments by the wait from hand-in to approval: under 1 h, 1–4 h, 4–24 h, 1–3 days, over 3 days. |
| How the lines arrived | Lines exactly as ordered, short (less paid for than still expected), over, with rejected goods, with free goods. A line can be in more than one. |
| Problems reported on shipments | The scorecard's problem figures added up for all suppliers. |
| Rejected goods by reason | Rejected quantity by the reason the counter chose. |
| Lines exactly as ordered, day by day | Share of exact lines in each day's shipments; days without shipments are left out. |
| Shipments and scans, day by day | Shipments handed in and scans applied each day. |
| Count accuracy, day by day | Share of counted lines with no difference, by approval day. |
| Accuracy by ABC class | The same, per ABC class the line had when counted. |
| Differences by reason | Value of the differences by the reason given at approval. |
| Gains and losses by warehouse | Positive and negative difference values per warehouse; ten with the largest losses. |

**Tables** (script reports, each with its own filters and a note under the table explaining every column):

- **Hasr Supplier Scorecard**, one row per supplier, worst score first, with a score chart. A Supplier's form has a
  **Scorecard** button that opens it for that supplier.
- **Hasr Receiving Problem Items**: items with the most short, over or rejected lines.
- **Hasr Count Differences by Item**: items whose count differences were worth the most.
- **Hasr Scans per Worker**: applied scans that were not undone ÷ days the worker scanned.
- **Hasr Inventory Accuracy**.

| Scorecard column | What it counts |
|---|---|
| Shipments | Shipments in the period. |
| Fill rate | For every order line the shipments covered: quantity paid for (received less free goods, at most the ordered quantity) ÷ ordered quantity, in stock units. |
| On time | Orders whose first shipment (ever) started in the period: share that started on or before the order's required-by date. |
| Rejected | Rejected quantity ÷ received quantity. |
| Over-receipts | Lines that went over what may be received (accepted, capped or not yet decided). |
| Does not match | "Does not match" reports on those shipments. |
| Unknown barcodes / Not on order | Reports of each kind on those shipments. |
| No invoice number | Shipments without the supplier's invoice number. |
| Sent back | Shipments an approver sent back at least once (from the activity log), or that are sent back now. |
| Start to approval | Average time from starting to receive to the approval, for approved shipments. |
| Score | Mean of fill rate, on-time rate and 100 − rejected %, less 5 points per problem report (over-receipt, mismatch, unknown or unexpected item) per shipment; 0–100. |

<img src="screenshots/desk-dashboard-receiving.png" width="760" alt="Receiving on the dashboard">

<img src="screenshots/desk-dashboard-counting.png" width="760" alt="Stock counts on the dashboard">

<img src="screenshots/desk-dashboard-scorecard.png" width="760" alt="Hasr Supplier Scorecard">

<img src="screenshots/ar-desk-dashboard.png" width="760" alt="The dashboard in Arabic">

### Weekly scorecard by email
Turn on **Hasr Settings → Send the Weekly Scorecard** and list who gets it (one address per line), optionally
for one company or warehouse. Every week the scorecard for the 7 days that ended yesterday goes out: the
receiving totals, then one row per supplier, worst score first. **Send it now** sends it at once. Each send is
recorded in the activity log, and a send that fails is recorded as failed. The site needs an outgoing email
account.

**Shortcuts:** Today's Shipments, and Refused and Failed Calls (the activity log filtered to refused and failed
calls, with their number).

The approval time comes from the approve call in the activity log, which keeps a year by default (Log Settings).

## What lands in ERPNext

- A **Purchase Receipt** linked to the purchase order, in the order's unit (whole boxes stay whole boxes).
- **Batches** with their expiry dates, one row per batch.
- **Free goods** as a separate row at price 0 marked free and linked to a **Pricing Rule** for the offer. The
  item's cost is spread over all units (10 paid at 1,000 + 2 free = 833 per unit), and only the paid quantity
  counts as received on the order. An active offer in ERPNext is reused; otherwise hasr records one for that day only.
- **Rejected goods** as the rejected quantity of their row, in the rejected goods warehouse, with the reason in
  the remarks.
- The **supplier invoice** number and files.
- For a **transfer**: a Material Transfer into the in-transit warehouse (Add to Transit), and one out of it
  (`outgoing_stock_entry`) to the receiving, rejected goods or sending warehouse; extra units taken from the source
  in a plain Material Transfer.

## Security

- **Only through hasr.** Shipments, exceptions and mismatch reports change only through hasr's own actions,
  which check the role, the warehouses and who received the shipment. Editing them directly in Desk or through
  `/api/resource` is refused, even for a System Manager.
- **Nobody approves their own work.** Only the worker who received a shipment changes its quantities, invoice
  and reports; a supervisor sends it back instead. So nobody can adjust a shipment and then approve it.
- **Warehouses.** Workers see their own shipments; supervisors see shipments of the warehouses they have access to.
- **Settings.** Supervisors can read Hasr Settings; only a System Manager changes them (they decide who approves).
- **Counts are blind.** The phone never receives system quantities or values; counts change only through hasr's
  actions once started, and nobody who counted approves. A supervisor who counts or recounts in a count sees it
  blind too while it is open: the review hides the system quantities, other counts and differences, the form
  leaves the lines out, and Desk lists and reports leave the count out. A draft count holds only its setup:
  counts cannot be put in it before it starts.
- **Blind receiving** (when on) is enforced by the server: the worker's phone never receives the ordered
  quantities of a blind shipment, nor the over-receipt state.
- **Uploads.** Invoice files and photos are private files, limited in size, and their content must match their
  type (a renamed HTML file is refused).

## Activity log

Every change made through hasr leaves one record in **Hasr Activity Log** (Desk → search "Hasr Activity Log",
or the **Activity** button on a shipment or a stock count):

- **Who and where:** the user, the phone that sent it (each phone has its own ID; Desk shows "Desk"), and the
  IP address.
- **What:** the area (Receiving, Count, Sync, Scheduler), the action (start a shipment, set a line, approve, start
  a count, push scans, lift an expired freeze...) and the shipment or count it worked on, with its purchase order
  or warehouse for filtering.
- **How it ended:** *Done*, *Refused* (a rule or a permission said no, with the message the user saw) or *Error*
  (something unexpected, with its type). A refused or failed action changes nothing, but its record is kept.
- **Details:** the values that were sent, shortened. Photos and invoice files are never copied into the log, only
  their size; a batch of scans shows how many were applied, duplicates or rejected.

Supervisors and System Managers can read and export it; nobody can edit, add or delete records by hand, not even
a System Manager. Records older than a year are deleted by ERPNext's daily clean-up; change the period in
**Log Settings**.

## Settings

**Hasr Settings** explains each option on the page. Only a System Manager changes them:

| Setting | What it does |
|---|---|
| Short Shelf Life Warning (%) | Warn when less than this share of the item's shelf life is left. 0 turns it off. |
| Require Supplier Invoice No | The invoice number is needed before a shipment goes for review. |
| Read GS1 Barcodes | Reads the GTIN, lot and expiry date from GS1 codes and fills in the expiry date. |
| Free Quantity from Supplier Offers | Shows *of which free* on the phone and adds free rows to the receipt. |
| Blind Receiving | The worker does not see the ordered quantities. Off by default; a supplier can override it. |
| Roles That Can Approve | Who approves and decides. Empty: Hasr Supervisor. |
| One-Click Approval Submits the Receipt | On *Today's Shipments*, the one-click approval also submits. |
| Allow Stock Freeze | Lets a count freeze its items. |
| Maximum Freeze (Hours) | A freeze lifts by itself after this. Default 24, 0 = no limit. |
| Supervisor Test Count (%) | Share of matching lines the supervisor counts again. Default 10. |
| Class A / B share (%) | Cut-offs of the usage value for classes A and B. Default 80 / 95. |
| Tolerance A / B / C (%) | How far a count may differ from the system before it is recounted. |
| Count Class A / B / C Every (Days) | When an item is due for a count again. Default 30 / 90 / 180. |
| Send the Weekly Scorecard | Emails the supplier scorecard every week to the addresses in *Send It To*. |
| Company / Warehouse (scorecard) | Limit the weekly email to one company or warehouse. Empty: all. |

## Languages

English and Arabic. The app follows the device language and can be switched on the sign-in screen; Arabic is
right-to-left throughout, including server messages.
