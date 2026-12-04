import { describe, it, expect } from 'vitest';
import { amountDecimalsError, unitRateDecimalsError, unitRateInputProps, UNIT_RATE_STEP } from './currency';

describe('typed amount checks (R3-3)', () => {
  it('JPY takes whole numbers only', () => {
    expect(amountDecimalsError('10', 'JPY')).toBeNull();
    expect(amountDecimalsError('10.0', 'JPY')).toBeNull();            // trailing zeros are fine
    expect(amountDecimalsError('10.5', 'JPY', 'Fee')).toBe('Fee must be a whole number for JPY.');
  });

  it('KWD takes three decimals, GBP two', () => {
    expect(amountDecimalsError('1.250', 'KWD')).toBeNull();
    expect(amountDecimalsError('1.2345', 'KWD', 'Fee')).toBe('Fee can have at most 3 decimal places for KWD.');
    expect(amountDecimalsError('1.25', 'GBP')).toBeNull();
    expect(amountDecimalsError('1.005', 'GBP', 'Fee')).toBe('Fee can have at most 2 decimal places for GBP.');
  });

  it('blank and non-numeric text are not decimal errors (the form has its own required check)', () => {
    expect(amountDecimalsError('', 'KWD')).toBeNull();
    expect(amountDecimalsError(null, 'KWD')).toBeNull();
    expect(amountDecimalsError('abc', 'KWD')).toBeNull();
    expect(amountDecimalsError(5, 'JPY')).toBeNull();
    expect(amountDecimalsError(5.5, 'JPY')).not.toBeNull();
  });

  it('a unit rate allows up to 4 decimals whatever the currency', () => {
    expect(UNIT_RATE_STEP).toBe('0.0001');
    expect(unitRateInputProps()).toMatchObject({ step: '0.0001', min: '0' });
    expect(unitRateDecimalsError('0.0005')).toBeNull();
    expect(unitRateDecimalsError('1.23456', 'Price')).toBe('Price can have at most 4 decimal places.');
    expect(unitRateDecimalsError('')).toBeNull();
  });
});
