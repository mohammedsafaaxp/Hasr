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

	def after_insert(self):
		from hasr import activity

		activity.log("Count", "create", reference_doctype=self.doctype, reference_name=self.name)

	def on_trash(self):
		if self.status not in ("Draft", "Cancelled"):
			frappe.throw(_("Only a draft or cancelled stock count can be deleted."))
		frappe.db.delete("Hasr Stock Freeze", {"count_session": self.name, "active": 0})
