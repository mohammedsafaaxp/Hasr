import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const { barcodeRows, conversionText, orderedText } = await import('../src/uom')
const { lang } = await import('../src/i18n')

beforeEach(() => {
  lang.value = 'en'
})

describe('conversionText', () => {
  it('says how many stock units one unit holds', () => {
    expect(conversionText('Box', 12, 'Nos')).toBe('1 Box = 12 Nos')
  })
})

describe('orderedText', () => {
  it('shows stock units only when the order is in stock units', () => {
    expect(orderedText({ pending_qty: 48, stock_uom: 'Nos', uom: 'Nos', conversion_factor: 1 })).toBe('48 Nos')
    expect(orderedText({ pending_qty: 5, stock_uom: 'Nos' })).toBe('5 Nos')
  })
  it('shows the order unit with stock units in brackets', () => {
    expect(orderedText({ pending_qty: 48, stock_uom: 'Nos', uom: 'Box', conversion_factor: 12 })).toBe('4 Box (48 Nos)')
  })
  it('keeps fractions readable', () => {
    expect(orderedText({ pending_qty: 10, stock_uom: 'Nos', uom: 'Box', conversion_factor: 4 })).toBe('2.5 Box (10 Nos)')
  })
})

describe('barcodeRows', () => {
  const line = {
    stock_uom: 'Nos',
    uoms: [
      { uom: 'Nos', conversion_factor: 1 },
      { uom: 'Box', conversion_factor: 12 },
    ],
    barcodes: [{ barcode: '111' }, { barcode: '222', uom: 'Box' }, { barcode: '333', uom: 'Pallet' }],
  }
  it('gives each barcode the unit it counts', () => {
    expect(barcodeRows(line)).toEqual([
      { barcode: '111', unit: 'Nos', cf: 1 },
      { barcode: '222', unit: 'Box ×12', cf: 12 },
      { barcode: '333', unit: 'Pallet', cf: 1 }, // a unit the item does not convert counts as one
    ])
  })
  it('copes with a line without barcodes', () => {
    expect(barcodeRows({ stock_uom: 'Nos' })).toEqual([])
  })
})
