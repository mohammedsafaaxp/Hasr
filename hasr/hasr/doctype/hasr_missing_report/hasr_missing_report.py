# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document


class HasrMissingReport(Document):
	def validate(self):
		"""Reports change through hasr's actions (report, quick count, dismiss), which check roles and warehouses."""
		if self.flags.ignore_permissions or frappe.flags.in_install or frappe.flags.in_migrate:
			return
		if not self.is_new():
			frappe.throw(_("A missing item report is changed with its buttons."), frappe.PermissionError)
