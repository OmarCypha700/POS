"use strict";

/** ESC/POS output, byte for byte (step 7.5 exit criterion). */

const assert = require("node:assert/strict");
const { describe, it } = require("node:test");

const { buildDrawerPulse, buildReceipt, checkDocument, encodeText, wrap } = require("../src/hardware/escpos");

const hex = (buf) => Buffer.from(buf).toString("hex").match(/../g).join(" ");
const ascii = (s) => Buffer.from(s, "ascii").toString("hex").match(/../g).join(" ");
const receipt = (input, options) => {
  const { doc, problem } = checkDocument(input);
  assert.equal(problem, undefined);
  return hex(buildReceipt(doc, options));
};

describe("text", () => {
  it("keeps plain letters and replaces the rest", () => {
    assert.equal(hex(encodeText("GHS 5.00")), ascii("GHS 5.00"));
    assert.equal(Buffer.from(encodeText("Café × 2 · ‘ok’ – done…")).toString("ascii"), "Cafe x 2 - 'ok' - done...");
    assert.equal(Buffer.from(encodeText("Ɔ ɛ ₵5")).toString("ascii"), "? ? GHS 5");
    assert.equal(Buffer.from(encodeText("a\tb\u0007")).toString("ascii"), "a?b?", "control characters never reach the printer");
  });

  it("wraps at spaces, or mid-word when it must", () => {
    assert.deepEqual(wrap("Test item with a long name", 10), ["Test item", "with a", "long name"]);
    assert.deepEqual(wrap("ABCDEFGHIJKL", 5), ["ABCDE", "FGHIJ", "KL"]);
    assert.deepEqual(wrap("", 5), [""]);
  });
});

describe("receipts", () => {
  it("makes exactly these bytes", () => {
    const bytes = receipt({
      paper: "80mm",
      lines: [
        { text: "Shop", align: "center", bold: true, size: "large" },
        { text: "Total        GHS 5.00" },
        { rule: true },
        { feed: 2 },
      ],
    });
    assert.equal(
      bytes,
      [
        "1b 40", // initialise
        "1b 61 01 1b 45 01 1d 21 11", // centre, bold, large
        ascii("Shop"),
        "0a",
        "1b 61 00 1b 45 00 1d 21 00", // back to left, normal
        ascii("Total        GHS 5.00"),
        "0a",
        ascii("-".repeat(48)),
        "0a",
        "1b 64 02", // feed 2
        "1d 56 42 03", // feed 3 and cut
      ].join(" "),
    );
  });

  it("uses the paper's width for rules and wrapping", () => {
    const bytes = receipt({ paper: "58mm", lines: [{ rule: true }], cut: false });
    assert.equal(bytes, ["1b 40", ascii("-".repeat(32)), "0a", "1b 64 03"].join(" "));
    const large = receipt({ paper: "58mm", lines: [{ text: "A".repeat(20), size: "large" }], cut: false });
    assert.ok(large.includes(`${ascii("A".repeat(16))} 0a ${ascii("AAAA")} 0a`), "large text: half as many per line");
  });

  it("opens the drawer first when asked, on the chosen pin", () => {
    assert.ok(receipt({ paper: "80mm", lines: [{ text: "x" }], drawer: true }).startsWith("1b 40 1b 70 00 19 fa"));
    assert.ok(
      receipt({ paper: "80mm", lines: [{ text: "x" }], drawer: true }, { drawerPin: 1 }).startsWith("1b 40 1b 70 01 19 fa"),
    );
    assert.equal(hex(buildDrawerPulse()), "1b 40 1b 70 00 19 fa");
    assert.throws(() => buildDrawerPulse({ drawerPin: 2 }));
  });
});

describe("what the page may send", () => {
  it("refuses anything that isn't a plain receipt", () => {
    for (const bad of [
      null,
      { paper: "A4", lines: [{ text: "x" }] },
      { paper: "80mm", lines: [] },
      { paper: "80mm", lines: Array(401).fill({ text: "x" }) },
      { paper: "80mm", lines: [{ text: "x".repeat(201) }] },
      { paper: "80mm", lines: [{ text: 5 }] },
      { paper: "80mm", lines: [{ text: "x", align: "justify" }] },
      { paper: "80mm", lines: [{ text: "x", size: "huge" }] },
      { paper: "80mm", lines: [{ text: "x", bold: "yes" }] },
      { paper: "80mm", lines: [{ feed: 50 }] },
      { paper: "80mm", lines: [{ bytes: [0x1b, 0x70] }] },
    ]) {
      assert.ok(checkDocument(bad).problem, JSON.stringify(bad)?.slice(0, 60));
    }
  });

  it("can't smuggle commands in the text", () => {
    const bytes = receipt({ paper: "80mm", lines: [{ text: "\u001bp\u0000\u0019ú" }], cut: false });
    assert.ok(!bytes.includes("1b 70"), bytes);
  });
});
