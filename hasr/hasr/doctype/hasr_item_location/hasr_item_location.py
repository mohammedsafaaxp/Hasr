# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document

from hasr.locations import clean_location


class HasrItemLocation(Document):
	def validate(self):
		self.location = clean_location(self.location)
		if not self.location:
			frappe.throw(_("Type the location, as it is written on the shelf label."))
		other = frappe.db.get_value(
			"Hasr Item Location",
			{"item_code": self.item_code, "warehouse": self.warehouse, "name": ["!=", self.name]},
			"location",
		)
		if other is not None:
			frappe.throw(
				_("{0} already has a location in {1}: {2}. Change that one instead.").format(
					self.item_code, self.warehouse, other
				)
			)
