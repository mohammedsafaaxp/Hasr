# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document


class HasrCountSession(Document):
	def validate(self):
		self.refuse_direct_changes()
		if self.warehouse:
			self.company = frappe.get_cached_value("Warehouse", self.warehouse, "company")
		names = [z.zone_name.strip() for z in self.zones if z.zone_name]
		if len(names) != len(set(n.lower() for n in names)):
			frappe.throw(_("Each zone needs its own name."))
		counters = [z.counter for z in self.zones]
		if len(counters) != len(set(counters)):
			frappe.throw(_("Give each counter one zone; a zone has one counter."))

	def refuse_direct_changes(self):
		"""A draft is set up in Desk. Once counting starts, the count changes only through hasr's actions, which
		check who counts, who approves and the warehouses (they save with ignore_permissions)."""
		if self.flags.ignore_permissions or frappe.flags.in_install or frappe.flags.in_migrate:
			return
		before = self.get_doc_before_save()
		if self.status == "Draft" and (not before or before.status == "Draft"):
			self.clear_system_fields()
			return
		frappe.throw(_("A stock count is changed with its buttons once counting has started."), frappe.PermissionError)

	def clear_system_fields(self):
		"""A draft set up in Desk holds only what to count and who counts. Counts, results and hand-overs are
		written by hasr's actions alone, so none can be planted before the count starts (a supervisor could
		otherwise add counts in someone else's name and approve them)."""
		self.set("lines", [])
		self.set("entries", [])
		for zone in self.zones:
			zone.handed_over = 0
			zone.handed_over_at = None
		for field in ("frozen_until", "started_at", "closed_at", "approved_by", "approved_at", "stock_reconciliation"):
			self.set(field, None)

	def apply_fieldlevel_read_permissions(self):
		"""Every read of the whole count (Desk form, /api/resource, frappe.client.get) passes here: a supervisor
		who counts in it gets it without its lines and entries while it is open (Frappe would send a hidden
		number as 0, which reads like a real balance); the review panel shows them masked."""
		super().apply_fieldlevel_read_permissions()
		from hasr.counting import is_blind_to

		if is_blind_to(self):
			self.set("lines", [])
			self.set("entries", [])

	def after_insert(self):
		from hasr import activity

		activity.log("Count", "create", reference_doctype=self.doctype, reference_name=self.name)

	def on_trash(self):
		if self.status not in ("Draft", "Cancelled"):
			frappe.throw(_("Only a draft or cancelled stock count can be deleted."))
		frappe.db.delete("Hasr Stock Freeze", {"count_session": self.name, "active": 0})
