# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

from hasr.stock_session import StockSession


class HasrReturnSession(StockSession):
	"""Goods going back to one supplier from one warehouse. Changed only through hasr.returns."""

	lock_fields = ("supplier", "warehouse")
