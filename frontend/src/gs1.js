// GS1 codes on the phone, so a carton's GS1 code matches a line without asking the server (also offline).
// The server reads them the same way (hasr/gs1.py) and decides; this only finds the line and the date.
// Both are checked against the same cases (hasr/tests/gs1_cases.json); the rules are described in hasr/gs1.py.

const GS = '\x1d'
// trimmed from a scan, the same characters as the server (a leading GS stays: it marks a raw code)
const trimCode = (s) => s.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, '')
const trimValue = (s) => s.replace(/^[ \t\r\n\x1d]+|[ \t\r\n\x1d]+$/g, '')

// AI:format from the GS1 General Specifications. Keep this text identical to AI_SPEC in hasr/gs1.py.
export const AI_SPEC =
  '00:N18 01:N14 02:N14 10:X..20 11:N6 12:N6 13:N6 15:N6 16:N6 17:N6 20:N2 21:X..20 22:X..20 ' +
  '235:X..28 240:X..30 241:X..30 242:N..6 243:X..20 250:X..30 251:X..30 253:X13..30 254:X..20 255:N13..25 ' +
  '30:N..8 31nn:N6 32nn:N6 33nn:N6 34nn:N6 35nn:N6 36nn:N6 37:N..8 ' +
  '390n:N..15 391n:N4..18 392n:N..15 393n:N4..18 394n:N4 395n:N6 ' +
  '400:X..30 401:X..30 402:N17 403:X..30 410:N13 411:N13 412:N13 413:N13 414:N13 415:N13 416:N13 417:N13 ' +
  '420:X..20 421:X4..12 422:N3 423:N4..15 424:N3 425:N4..15 426:N3 427:X..3 ' +
  '4300:X..35 4301:X..35 4302:X..70 4303:X..70 4304:X..70 4305:X..70 4306:X..70 4307:X2 4308:X..30 ' +
  '4309:N20 4310:X..35 4311:X..35 4312:X..70 4313:X..70 4314:X..70 4315:X..70 4316:X..70 4317:X2 ' +
  '4318:X..20 4319:X..30 4320:X..35 4321:N1 4322:N1 4323:N1 4324:N10 4325:N10 4326:N6 ' +
  '4330:X..7 4331:X..7 4332:X..7 4333:X..7 ' +
  '7001:N13 7002:X..30 7003:N10 7004:N..4 7005:X..12 7006:N6 7007:N6..12 7008:X..3 7009:X..10 7010:X..2 ' +
  '7011:X4..10 7020:X..20 7021:X..20 7022:X..20 7023:X..30 703n:X4..30 7040:X4 ' +
  '710:X..20 711:X..20 712:X..20 713:X..20 714:X..20 715:X..20 716:X..20 723n:X3..30 ' +
  '7240:X..20 7241:N2 7242:X..25 7250:N8 7251:N12 7252:N1 7253:X..40 7254:X..40 7255:X..10 7256:X..90 ' +
  '7257:X..70 7258:X3 7259:X..40 ' +
  '8001:N14 8002:X..20 8003:X14..30 8004:X..30 8005:N6 8006:N18 8007:X..34 8008:N8..12 8009:X..50 ' +
  '8010:X..30 8011:N..12 8012:X..20 8013:X..25 8017:N18 8018:N18 8019:N..10 8020:X..25 8026:N18 ' +
  '8030:X..90 8110:X..70 8111:N4 8112:X..70 8200:X..70 ' +
  '90:X..30 91:X..90 92:X..90 93:X..90 94:X..90 95:X..90 96:X..90 97:X..90 98:X..90 99:X..90'

// AIs starting with these two digits have a fixed length and are never ended by a GS in the raw form
const PREDEFINED_LENGTH = new Set(['00', '01', '02', '03', '04', '11', '12', '13', '14', '15', '16', '17', '18', '19', '20', '31', '32', '33', '34', '35', '36', '41'])

/** AI → [digits only, min length, max length] */
export const AIS = (() => {
  const table = {}
  for (const entry of AI_SPEC.split(' ')) {
    const [ai, fmt] = entry.split(':')
    const [, kind, first, dots, last] = fmt.match(/^([NX])(\d*)(\.\.)?(\d*)$/)
    const range = dots ? [Number(first || 1), Number(last)] : [Number(first), Number(first)]
    let ais = [ai]
    while (ais.some((a) => a.includes('n'))) ais = ais.flatMap((a) => [...'0123456789'].map((d) => a.replace('n', d)))
    for (const a of ais) table[a] = [kind === 'N', ...range]
  }
  return table
})()

/** GS1 YYMMDD as an ISO date, or null when there is no such date. Day 00 is the last day of the month. */
export function parseDate(v, today) {
  if (!v || !/^\d{6}$/.test(v)) return null
  const thisYear = today ? Number(String(today).slice(0, 4)) : new Date().getFullYear()
  const yy = Number(v.slice(0, 2))
  const diff = yy - (thisYear % 100)
  let century = thisYear - (thisYear % 100)
  if (diff >= 51) century -= 100
  else if (diff <= -50) century += 100
  const year = century + yy
  const month = Number(v.slice(2, 4))
  if (month < 1 || month > 12) return null
  const last = new Date(year, month, 0).getDate()
  const day = Number(v.slice(4)) || last
  if (day > last) return null
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function valid(ai, value) {
  const spec = AIS[ai]
  if (!spec) return false
  const [digits, low, high] = spec
  if (value.length < low || value.length > high || value.includes(GS)) return false
  return digits ? /^\d+$/.test(value) : true
}

function fields(code) {
  const out = {}
  if (code.startsWith('(')) {
    let pos = 0
    for (const m of code.matchAll(/\((\d{2,4})\)([^()]*)/g)) {
      const value = trimValue(m[2])
      if (m.index !== pos || !valid(m[1], value)) return null
      out[m[1]] = value
      pos = m.index + m[0].length
    }
    return pos === code.length ? out : null
  }
  let i = 0
  while (i < code.length) {
    if (code[i] === GS) {
      i++
      continue
    }
    const ai = [2, 3, 4].map((n) => code.slice(i, i + n)).find((a) => a in AIS)
    if (!ai) return null
    const start = i + ai.length
    let end
    if (PREDEFINED_LENGTH.has(ai.slice(0, 2))) end = start + AIS[ai][2]
    else {
      end = code.indexOf(GS, start)
      if (end === -1) end = code.length
    }
    const value = code.slice(start, end)
    if (!valid(ai, value)) return null
    out[ai] = value
    i = end
  }
  return out
}

/**
 * The GS1 fields of a code, or null for an ordinary barcode: { gtin, batch, expiry } always (null when absent),
 * plus expiry_date, best_before, production_date, serial and count when the code has them. `expiry` is the
 * expiry date, else the best-before date. `today` (ISO date) fixes the century of two-digit years.
 */
export function parseGs1(code, today) {
  if (!code) return null
  code = trimCode(code)
  const prefixed = /^\][A-Za-z]\d/.test(code)
  if (prefixed) code = code.slice(3)
  const raw = prefixed || code.includes(GS) || (code.length > 16 && /^0[12]\d{14}/.test(code))
  if (!code.startsWith('(') && !raw) return null
  const f = fields(code)
  if (!f || !(f['01'] || f['02'] || f['10'])) return null
  const out = { gtin: f['01'] || f['02'] || null, batch: f['10'] || null }
  if (f['21']) out.serial = f['21']
  if (f['30'] || f['37']) out.count = Number(f['30'] || f['37'])
  for (const [ai, key] of [['17', 'expiry_date'], ['11', 'production_date'], ['15', 'best_before']]) {
    const date = parseDate(f[ai], today)
    if (date) out[key] = date
  }
  out.expiry = out.expiry_date || out.best_before || null
  return out
}

/** The forms a GTIN may be stored in as an item barcode: GTIN-14, EAN-13, UPC-A, EAN-8. */
export function gtinCandidates(gtin) {
  const out = [gtin]
  let s = gtin
  while (s.startsWith('0') && s.length > 8) {
    s = s.slice(1)
    if ([13, 12, 8].includes(s.length)) out.push(s)
  }
  return out
}
