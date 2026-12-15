"""GS1 barcode parsing: GTIN, batch and dates from a GS1-128 or GS1 DataMatrix scan.

Pure Python with no Frappe imports, so it is easy to test. Two forms are read:
- human-readable, with the AIs in brackets: (01)09501101530003(17)270315(10)AB12
- raw, as scanners send it: 01095011015300031727031510AB12, variable fields ended by the GS character
  (\x1d), optionally after a symbology prefix such as ]C1, ]d2, ]e0 or ]Q3.

The phone reads codes the same way (frontend/src/gs1.js); both are checked against the same cases in
hasr/tests/gs1_cases.json. The rules both follow:
- Every AI of the GS1 General Specifications is known, so a code with AIs hasr does not use (a weight, a
  price, a company-internal field) still gives its GTIN, batch and dates. An AI outside the table, a value
  of the wrong length or of letters where digits belong makes the whole code unreadable.
- In the raw form an AI whose first two digits are in the predefined-length table (00-04, 11-20, 31-36, 41)
  is read for its fixed length and needs no GS; every other field runs to the next GS or the end of the code.
- A date that does not exist (31 February, month 13) is left out; the rest of the code still counts.
- A two-digit year follows the GS1 century rule; day 00 means the last day of the month.
"""

import calendar
import datetime
import re

GS = "\x1d"
SPACE = " \t\r\n"  # trimmed from a scan; not str.strip(), which would also eat a leading GS

# AI:format, as in the GS1 General Specifications. N = digits, X = any GS1 character; N6 is exactly six,
# N..8 one to eight, N6..12 six to twelve. "n" in an AI stands for any digit (310n = 3100-3109).
# Composite formats (N13+X..17) are kept as one field of their total length: hasr does not read them.
# Keep this text identical to AI_SPEC in frontend/src/gs1.js (a test compares them).
AI_SPEC = (
	"00:N18 01:N14 02:N14 10:X..20 11:N6 12:N6 13:N6 15:N6 16:N6 17:N6 20:N2 21:X..20 22:X..20 "
	"235:X..28 240:X..30 241:X..30 242:N..6 243:X..20 250:X..30 251:X..30 253:X13..30 254:X..20 255:N13..25 "
	"30:N..8 31nn:N6 32nn:N6 33nn:N6 34nn:N6 35nn:N6 36nn:N6 37:N..8 "
	"390n:N..15 391n:N4..18 392n:N..15 393n:N4..18 394n:N4 395n:N6 "
	"400:X..30 401:X..30 402:N17 403:X..30 410:N13 411:N13 412:N13 413:N13 414:N13 415:N13 416:N13 417:N13 "
	"420:X..20 421:X4..12 422:N3 423:N4..15 424:N3 425:N4..15 426:N3 427:X..3 "
	"4300:X..35 4301:X..35 4302:X..70 4303:X..70 4304:X..70 4305:X..70 4306:X..70 4307:X2 4308:X..30 "
	"4309:N20 4310:X..35 4311:X..35 4312:X..70 4313:X..70 4314:X..70 4315:X..70 4316:X..70 4317:X2 "
	"4318:X..20 4319:X..30 4320:X..35 4321:N1 4322:N1 4323:N1 4324:N10 4325:N10 4326:N6 "
	"4330:X..7 4331:X..7 4332:X..7 4333:X..7 "
	"7001:N13 7002:X..30 7003:N10 7004:N..4 7005:X..12 7006:N6 7007:N6..12 7008:X..3 7009:X..10 7010:X..2 "
	"7011:X4..10 7020:X..20 7021:X..20 7022:X..20 7023:X..30 703n:X4..30 7040:X4 "
	"710:X..20 711:X..20 712:X..20 713:X..20 714:X..20 715:X..20 716:X..20 723n:X3..30 "
	"7240:X..20 7241:N2 7242:X..25 7250:N8 7251:N12 7252:N1 7253:X..40 7254:X..40 7255:X..10 7256:X..90 "
	"7257:X..70 7258:X3 7259:X..40 "
	"8001:N14 8002:X..20 8003:X14..30 8004:X..30 8005:N6 8006:N18 8007:X..34 8008:N8..12 8009:X..50 "
	"8010:X..30 8011:N..12 8012:X..20 8013:X..25 8017:N18 8018:N18 8019:N..10 8020:X..25 8026:N18 "
	"8030:X..90 8110:X..70 8111:N4 8112:X..70 8200:X..70 "
	"90:X..30 91:X..90 92:X..90 93:X..90 94:X..90 95:X..90 96:X..90 97:X..90 98:X..90 99:X..90"
)
# AIs starting with these two digits have a fixed length and are never ended by a GS in the raw form
PREDEFINED_LENGTH = set("00 01 02 03 04 11 12 13 14 15 16 17 18 19 20 31 32 33 34 35 36 41".split())
DATE_AIS = ("11", "13", "15", "17")
SYMBOLOGY_PREFIX = re.compile(r"^\][A-Za-z][0-9]")
BRACKETED = re.compile(r"\(([0-9]{2,4})\)([^()]*)")
_ALL_DIGITS = re.compile(
	r"[0-9]+"
)  # ASCII only, as on the phone: str.isdigit() also takes Arabic-Indic digits
_FORMAT = re.compile(r"^([NX])(\d*)(\.\.)?(\d*)$")


def _ai_table(spec: str) -> dict:
	"""AI → (digits only, min length, max length)."""
	table = {}
	for entry in spec.split():
		ai, fmt = entry.split(":")
		kind, first, dots, last = _FORMAT.match(fmt).groups()
		low, high = (int(first or 1), int(last)) if dots else (int(first), int(first))
		ais = [ai]
		while any("n" in a for a in ais):
			ais = [a.replace("n", str(d), 1) for a in ais for d in range(10)]
		for a in ais:
			table[a] = (kind == "N", low, high)
	return table


AIS = _ai_table(AI_SPEC)


def parse(code: str, today: datetime.date | None = None) -> dict | None:
	"""The GS1 fields of a scan, or None when it is not a GS1 code (a plain EAN or UPC is not).

	Returns {"gtin", "batch", "expiry_date", "production_date", "best_before", "serial", "count"} with only
	the fields present; dates are ISO strings. `today` fixes the century of two-digit years (default: today).
	"""
	if not code:
		return None
	code = code.strip(SPACE)
	prefixed = bool(SYMBOLOGY_PREFIX.match(code))
	if prefixed:
		code = code[3:]
	if code.startswith("("):
		fields = _parse_bracketed(code)
	elif prefixed or GS in code or _looks_raw(code):
		fields = _parse_raw(code)
	else:
		return None
	if not fields or not ({"01", "02", "10"} & fields.keys()):
		return None
	return _to_result(fields, today)


def _looks_raw(code: str) -> bool:
	# a raw GS1 code starts with AI 01 and a 14-digit GTIN followed by more AIs; a 13-digit EAN cannot
	return len(code) > 16 and code[:2] in ("01", "02") and bool(_ALL_DIGITS.fullmatch(code[2:16]))


def _parse_bracketed(code: str) -> dict | None:
	fields = {}
	pos = 0
	for m in BRACKETED.finditer(code):
		if m.start() != pos:
			return None
		ai, value = m.group(1), m.group(2).strip(SPACE + GS)
		if not _valid(ai, value):
			return None
		fields[ai] = value
		pos = m.end()
	return fields if pos == len(code) else None


def _parse_raw(code: str) -> dict | None:
	fields = {}
	i = 0
	while i < len(code):
		if code[i] == GS:
			i += 1
			continue
		ai = next((code[i : i + n] for n in (2, 3, 4) if code[i : i + n] in AIS), None)
		if not ai:
			return None
		start = i + len(ai)
		if ai[:2] in PREDEFINED_LENGTH:
			end = start + AIS[ai][2]
		else:
			end = code.find(GS, start)
			end = len(code) if end == -1 else end
		value = code[start:end]
		if not _valid(ai, value):
			return None
		fields[ai] = value
		i = end
	return fields


def _valid(ai: str, value: str) -> bool:
	if ai not in AIS:
		return False
	digits, low, high = AIS[ai]
	if not low <= len(value) <= high or GS in value:
		return False
	return bool(_ALL_DIGITS.fullmatch(value)) if digits else True


def _to_result(fields: dict, today: datetime.date | None) -> dict:
	out = {}
	gtin = fields.get("01") or fields.get("02")
	if gtin:
		out["gtin"] = gtin
	if "10" in fields:
		out["batch"] = fields["10"]
	if "21" in fields:
		out["serial"] = fields["21"]
	if fields.get("30") or fields.get("37"):
		out["count"] = int(fields.get("30") or fields["37"])
	for ai, key in (("17", "expiry_date"), ("11", "production_date"), ("15", "best_before")):
		date = parse_date(fields[ai], today) if ai in fields else None
		if date:
			out[key] = date
	return out


def parse_date(yymmdd: str, today: datetime.date | None = None) -> str | None:
	"""GS1 YYMMDD as an ISO date, or None when there is no such date. Day 00 means the last day of the month.

	The century follows the GS1 rule: with d = YY minus the current two-digit year, d from 51 to 99 is the
	previous century, d from -99 to -50 the next one, anything else this century.
	"""
	if not yymmdd or len(yymmdd) != 6 or not _ALL_DIGITS.fullmatch(yymmdd):
		return None
	yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:])
	this_year = (today or datetime.date.today()).year
	century = this_year - this_year % 100
	diff = yy - this_year % 100
	if 51 <= diff:
		century -= 100
	elif diff <= -50:
		century += 100
	year = century + yy
	if not 1 <= mm <= 12:
		return None
	last = calendar.monthrange(year, mm)[1]
	if dd == 0:
		dd = last
	if dd > last:
		return None
	return datetime.date(year, mm, dd).isoformat()


def gtin_candidates(gtin: str) -> list[str]:
	"""The forms the same GTIN may be stored in on an Item Barcode: GTIN-14, EAN-13, UPC-A, EAN-8."""
	out = [gtin]
	stripped = gtin
	while stripped.startswith("0") and len(stripped) > 8:
		stripped = stripped[1:]
		if len(stripped) in (13, 12, 8):
			out.append(stripped)
	return out
