# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document


class HasrActivityLog(Document):
	def validate(self):
		# written by hasr.activity only (it inserts with ignore_permissions); never by hand or /api/resource
		if not self.flags.ignore_permissions:
			frappe.throw(
				_("The activity log is written by hasr and cannot be edited."), frappe.PermissionError
			)
		if not self.is_new():
			frappe.throw(
				_("The activity log is written by hasr and cannot be edited."), frappe.PermissionError
			)

	@staticmethod
	def clear_old_logs(days=365):
		"""Called by Log Settings (Desk) for its daily clean-up; hasr's default is set in hooks."""
		from frappe.query_builder import Interval
		from frappe.query_builder.functions import Now

		table = frappe.qb.DocType("Hasr Activity Log")
		frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))
