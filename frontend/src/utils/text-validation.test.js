// BUG-14: name fields reject emoji but keep every real script and business punctuation.
import { describe, expect, it } from "vitest";
import { containsEmoji, nameFieldError } from "./text-validation";

const cp = (...points) => String.fromCodePoint(...points);
const SMILE = cp(0x1f60a);
const JOY = cp(0x1f602);

const EMOJI = [
  `Aster Technologies Private Limited${SMILE}${JOY}`,
  `${cp(0x1f1ee, 0x1f1f3)} India Exports`, // flag
  `Team ${cp(0x1f44d, 0x1f3fd)}`, // thumbs up + skin tone
  `${cp(0x31, 0xfe0f, 0x20e3)} Solutions`, // keycap 1
  `Love ${cp(0x2764, 0xfe0f)}`,
  `Family ${cp(0x1f468, 0x200d, 0x1f469, 0x200d, 0x1f467)} Ltd`, // ZWJ sequence
  `${cp(0x2600)} Sunshine`,
  `Acme${cp(0xae, 0xfe0f)}`, // (R) in emoji style
];

const VALID = [
  "Aster Technologies Private Limited",
  "AT&T (India) Pvt. Ltd., R&D / Ops - O'Brien",
  cp(0x091f, 0x093e, 0x091f, 0x093e, 0x20, 0x0915, 0x0902, 0x0938, 0x0932, 0x094d, 0x091f, 0x0947, 0x0902, 0x0938, 0x0940), // Hindi
  cp(0x534e, 0x4e3a, 0x6280, 0x672f, 0x6709, 0x9650, 0x516c, 0x53f8), // Chinese
  `Caf${cp(0xe9)} Soci${cp(0xe9)}t${cp(0xe9)} G${cp(0xe9)}n${cp(0xe9)}rale`,
  cp(0x0915, 0x094d, 0x200d, 0x0937), // Devanagari with a standalone ZWJ
  `Acme${cp(0xae)} Corp${cp(0x2122)} ${cp(0xa9)} 2026`,
  "",
];

describe("containsEmoji", () => {
  it.each(EMOJI)("flags %s", (v) => expect(containsEmoji(v)).toBe(true));
  it.each(VALID)("allows %s", (v) => expect(containsEmoji(v)).toBe(false));
  it("treats null/undefined as fine", () => {
    expect(containsEmoji(null)).toBe(false);
    expect(containsEmoji(undefined)).toBe(false);
  });
});

describe("nameFieldError", () => {
  it("names the field in the message", () => {
    expect(nameFieldError("Company name", `Aster${SMILE}`)).toBe("Company name can't contain emojis");
  });
  it("returns an empty string for a valid name", () => {
    expect(nameFieldError("Company name", "Aster Technologies")).toBe("");
  });
});
