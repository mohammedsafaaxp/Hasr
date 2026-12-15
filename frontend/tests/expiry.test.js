import { describe, expect, it } from 'vitest'
import { daysUntil, digitsToIso, displayDate, isoToDigits, slotParts } from '../src/expiry'

describe('digitsToIso', () => {
  it('reads day, month and year', () => {
    expect(digitsToIso('150327', false)).toBe('2027-03-15')
  })
  it('month only takes the last day of the month', () => {
    expect(digitsToIso('0327', true)).toBe('2027-03-31')
    expect(digitsToIso('0228', true)).toBe('2028-02-29') // leap year
    expect(digitsToIso('0227', true)).toBe('2027-02-28')
  })
  it('is empty until enough digits are typed', () => {
    expect(digitsToIso('1503', false)).toBe('')
    expect(digitsToIso('03', true)).toBe('')
  })
  it('refuses dates that do not exist', () => {
    expect(digitsToIso('311327', false)).toBeNull() // month 13
    expect(digitsToIso('310427', false)).toBeNull() // 31 April
    expect(digitsToIso('290227', false)).toBeNull() // not a leap year
    expect(digitsToIso('0027', true)).toBeNull()
  })
})

describe('isoToDigits / displayDate / slotParts', () => {
  it('round-trips with digitsToIso', () => {
    expect(isoToDigits('2027-03-15')).toBe('150327')
    expect(digitsToIso(isoToDigits('2031-12-01'), false)).toBe('2031-12-01')
    expect(isoToDigits('')).toBe('')
    expect(isoToDigits('15/03/2027')).toBe('')
  })
  it('shows a date as day/month/year', () => {
    expect(displayDate('2027-03-15')).toBe('15/03/2027')
    expect(displayDate(null)).toBe('')
  })
  it('splits typed digits into slots with blanks', () => {
    expect(slotParts('15', false)).toEqual(['15', '__', '__'])
    expect(slotParts('032', true)).toEqual(['03', '2_'])
  })
})

describe('daysUntil', () => {
  const today = new Date(2027, 2, 15) // local 15 March 2027
  it('counts whole days from today', () => {
    expect(daysUntil('2027-03-15', today)).toBe(0)
    expect(daysUntil('2027-03-16', today)).toBe(1)
    expect(daysUntil('2027-03-14', today)).toBe(-1)
    expect(daysUntil('2028-03-15', today)).toBe(366)
  })
})
