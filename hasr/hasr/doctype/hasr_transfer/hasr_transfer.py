# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

from hasr.stock_session import StockSession

# dispatched and not received yet: the receipt is the target warehouse's work
RECEIPT_STATUSES = ("In Transit", "Receiving", "Pending Receipt Approval", "Received")


class HasrTransfer(StockSession):
	"""Goods from one warehouse to another through the company's in-transit warehouse, in two stages: the sending
	warehouse loads and dispatches them, the receiving warehouse scans what arrived. Changed only through
	hasr.transfers."""

	lock_fields = ("from_warehouse", "to_warehouse", "material_request")

	def in_receipt(self) -> bool:
		return self.status in RECEIPT_STATUSES

	def session_warehouses(self) -> set[str]:
		"""The warehouse of the stage: its supervisor approves (the sending one the dispatch, the receiving one
		the receipt)."""
		return {self.to_warehouse if self.in_receipt() else self.from_warehouse} - {None, ""}

	def is_editable(self):
		return self.status in ("Draft", "In Progress", "Receiving")

	def worker(self):
		return self.received_by if self.in_receipt() else self.prepared_by

	def worker_may_read(self, user) -> bool:
		"""The dispatcher and the receiver; until it is received, every worker of the receiving warehouse, who sees
		it on the way in their list (blind: hasr.transfers masks what was sent). Only the receiver changes it."""
		if user in (self.prepared_by, self.received_by):
			return True
		if self.status not in ("In Transit", "Receiving", "Pending Receipt Approval"):
			return False
		from hasr.permissions import COUNTER_ROLES, get_allowed_warehouses, has_any_role

		allowed = get_allowed_warehouses(user)
		return has_any_role(COUNTER_ROLES, user) and (allowed is None or self.to_warehouse in allowed)

	def missing_warehouses(self, allowed):
		"""A supervisor of either end reads it; approving needs the warehouse of the stage."""
		ends = {self.from_warehouse, self.to_warehouse} - {None, ""}
		return [] if ends & allowed else sorted(ends)
