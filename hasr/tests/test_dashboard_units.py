"""The dashboard's pure helpers: the supplier score, percentages and hours."""

from frappe.tests.utils import FrappeTestCase

from hasr.api import dashboard


def row(**kw):
	base = dict(
		fill_rate=None,
		on_time_rate=None,
		rejected_pct=None,
		over_receipts=0,
		mismatches=0,
		unknown_barcodes=0,
		not_on_order=0,
		shipments=1,
	)
	base.update(kw)
	return base


class TestDashboardUnits(FrappeTestCase):
	def test_score_mean_of_three(self):
		self.assertEqual(dashboard.score(row(fill_rate=90, on_time_rate=100, rejected_pct=10)), 93.3)

	def test_score_skips_missing_parts(self):
		# no on-time figure: mean of fill rate and the share not rejected
		self.assertEqual(dashboard.score(row(fill_rate=80, rejected_pct=0)), 90.0)

	def test_score_none_without_any_figure(self):
		self.assertIsNone(dashboard.score(row()))

	def test_score_penalty_per_problem_per_shipment(self):
		# 4 problems on 2 shipments = 2 per shipment = 10 points off
		r = row(
			fill_rate=100,
			on_time_rate=100,
			rejected_pct=0,
			over_receipts=1,
			mismatches=1,
			unknown_barcodes=1,
			not_on_order=1,
			shipments=2,
		)
		self.assertEqual(dashboard.score(r), 90.0)

	def test_score_never_below_zero(self):
		r = row(fill_rate=10, on_time_rate=0, rejected_pct=90, over_receipts=10, shipments=1)
		self.assertEqual(dashboard.score(r), 0)

	def test_score_no_shipments_no_penalty(self):
		self.assertEqual(dashboard.score(row(fill_rate=50, over_receipts=3, shipments=0)), 50.0)

	def test_pct_and_hours(self):
		self.assertEqual(dashboard._pct(1, 3), 33.3)
		self.assertIsNone(dashboard._pct(5, 0))
		self.assertEqual(dashboard._hours(5400), 1.5)
		self.assertIsNone(dashboard._hours(None))
