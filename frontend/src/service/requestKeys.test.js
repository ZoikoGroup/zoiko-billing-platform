import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withRequestKey } from "./requestKeys";
import { invoiceApi, paymentApi, governedTaxApi, creditNoteApi, refundApi } from "./billingService";

const failure = (status, code) => Object.assign(new Error("x"), { status, code });
const keyOf = (send, n) => send.mock.calls[n][0].headers["Idempotency-Key"];

describe("request keys (item 110)", () => {
  it.each([[0], [408], [500], [409, "REQUEST_IN_PROGRESS"]])("keeps the key while the outcome is unknown (%s)", async (status, code) => {
    const send = vi.fn().mockRejectedValueOnce(failure(status, code)).mockResolvedValue("done");
    const what = `unknown-${status}`;
    await expect(withRequestKey(what, { a: 1 }, send)).rejects.toThrow();
    await expect(withRequestKey(what, { a: 1 }, send)).resolves.toBe("done");
    expect(keyOf(send, 1)).toBe(keyOf(send, 0));
    await withRequestKey(what, { a: 1 }, send);                                // answered: the next press is a new one
    expect(keyOf(send, 2)).not.toBe(keyOf(send, 0));
  });

  it("a refusal, or another payload, is a new press", async () => {
    const send = vi.fn().mockRejectedValueOnce(failure(400)).mockResolvedValue("done");
    await expect(withRequestKey("refused", { a: 1 }, send)).rejects.toThrow();
    await withRequestKey("refused", { a: 1 }, send);
    await withRequestKey("refused", { a: 2 }, send);
    expect(new Set([0, 1, 2].map((n) => keyOf(send, n))).size).toBe(3);
  });
});

describe("the screens' calls", () => {
  let calls;
  beforeEach(() => {
    calls = [];
    vi.stubGlobal("fetch", vi.fn((url, opts = {}) => {
      calls.push({ url: String(url), key: opts.headers?.["Idempotency-Key"] });
      return Promise.resolve({ ok: true, status: 200, headers: { get: () => "application/json" }, json: () => Promise.resolve({ id: 1 }),
        blob: () => Promise.resolve(new Blob(["%PDF"])) });
    }));
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  it("send, record payment and create credit note carry a key; send again carries another", async () => {
    await invoiceApi.sendEmail(5);
    await invoiceApi.sendEmail(5, { again: true });
    await paymentApi.create({ amount: 1 });
    await governedTaxApi.createCredit(5, { lines: [] });
    await creditNoteApi.create({ total_amount: 1 });
    expect(calls).toHaveLength(5);
    expect(new Set(calls.map((c) => c.key)).size).toBe(5);
    expect(calls.every((c) => c.key)).toBe(true);
  });

  it("Print opens the server's PDF in a tab, and downloads it when the tab is blocked (item 104)", async () => {
    URL.createObjectURL = vi.fn(() => "blob:pdf");
    URL.revokeObjectURL = vi.fn();
    const tab = { location: { replace: vi.fn() }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab);
    await refundApi.printPdf(9, "RF-9.pdf");
    expect(calls[0].url).toMatch(/\/refunds\/9\/pdf$/);
    expect(tab.location.replace).toHaveBeenCalledWith("blob:pdf");
    open.mockReturnValue(null);
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await refundApi.printPdf(9, "RF-9.pdf");
    expect(click).toHaveBeenCalledTimes(1);
    open.mockReturnValue(tab);
    fetch.mockResolvedValueOnce({ ok: false });
    await expect(refundApi.printPdf(9, "RF-9.pdf")).rejects.toThrow("could not be downloaded");
    expect(tab.close).toHaveBeenCalled();
  });
});

describe("a PDF the server holds", () => {
  afterEach(() => vi.unstubAllGlobals());
  const held = "The e-invoice QR code couldn't be read; contact support";
  it.each([[409, { message: held }, held], [500, { message: "internal detail" }, "The PDF could not be downloaded."],
    [404, null, "The PDF could not be downloaded."]])("says why on %s, and never shows a server fault", async (status, body, shown) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(body ? JSON.stringify(body) : "", { status })));
    await expect(governedTaxApi.downloadInvoicePdf(1, "a.pdf")).rejects.toThrow(shown);
  });
});
