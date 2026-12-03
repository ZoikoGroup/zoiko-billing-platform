import { describe, it, expect } from 'vitest';
import {
  getCurrencyDecimals, currencyStep, currencyMin, currencyPlaceholder, amountInputProps, roundToCurrency,
  formatAmountPlain,
} from './currency';

describe('currency decimals helper (R2-15)', () => {
  it('knows 0, 2 and 3 decimal currencies', () => {
    expect(['JPY', 'KRW', 'CLP'].map(getCurrencyDecimals)).toEqual([0, 0, 0]);
    expect(['GBP', 'USD', 'INR', 'XXX', '', null].map(getCurrencyDecimals)).toEqual([2, 2, 2, 2, 2, 2]);
    expect(['KWD', 'BHD', 'OMR', 'JOD', 'TND', 'kwd'].map(getCurrencyDecimals)).toEqual([3, 3, 3, 3, 3, 3]);
  });
  it('step, min and placeholder follow the decimals', () => {
    expect(currencyStep('JPY')).toBe('1');
    expect(currencyStep('GBP')).toBe('0.01');
    expect(currencyStep('KWD')).toBe('0.001');
    expect(currencyMin('KWD')).toBe('0.001');
    expect(currencyPlaceholder('JPY')).toBe('0');
    expect(currencyPlaceholder('GBP')).toBe('0.00');
    expect(currencyPlaceholder('OMR')).toBe('0.000');
  });
  it('amountInputProps', () => {
    expect(amountInputProps('KWD')).toMatchObject({ step: '0.001', min: '0', inputMode: 'decimal' });
    expect(amountInputProps('JPY', { allowZero: false })).toMatchObject({ step: '1', min: '1', inputMode: 'numeric' });
  });
  it('roundToCurrency has no float noise and rounds half up', () => {
    expect(roundToCurrency('1.005', 'GBP')).toBe('1.01');
    expect(roundToCurrency('10.0005', 'KWD')).toBe('10.001');
    expect(roundToCurrency('100.5', 'JPY')).toBe('101');
    expect(roundToCurrency('', 'JPY')).toBe('');
    expect(roundToCurrency('abc', 'GBP')).toBe('');
  });
  it('formatAmountPlain uses the currency decimals', () => {
    expect(formatAmountPlain(1234.5, 'GBP')).toBe('1,234.50');
    expect(formatAmountPlain(1234.5, 'JPY')).toBe('1,235');
    expect(formatAmountPlain(1234.5675, 'KWD')).toBe('1,234.568');
  });
});
