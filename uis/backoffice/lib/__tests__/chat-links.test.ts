import { describe, expect, it } from "@jest/globals";

import {
  isExternalHttpUrl,
  isSafeDirectLink,
  isSafeLinkUrl,
} from "../chat-links";

describe("isExternalHttpUrl", () => {
  it("accepts absolute http and https addresses", () => {
    expect(isExternalHttpUrl("https://nexova.example/policy")).toBe(true);
    expect(isExternalHttpUrl("http://nexova.example")).toBe(true);
  });

  it("rejects relative, anchor, mail, and unsafe schemes", () => {
    expect(isExternalHttpUrl("/knowledge/payroll")).toBe(false);
    expect(isExternalHttpUrl("#section")).toBe(false);
    expect(isExternalHttpUrl("mailto:support@nexova.example")).toBe(false);
    expect(isExternalHttpUrl("tel:+34600000000")).toBe(false);
    expect(isExternalHttpUrl("javascript:alert(1)")).toBe(false);
    expect(isExternalHttpUrl("data:text/html,<script>alert(1)</script>")).toBe(
      false,
    );
    expect(isExternalHttpUrl("file:///etc/passwd")).toBe(false);
    expect(isExternalHttpUrl("vbscript:msgbox(1)")).toBe(false);
  });

  it("rejects empty and malformed values", () => {
    expect(isExternalHttpUrl("")).toBe(false);
    expect(isExternalHttpUrl(null)).toBe(false);
    expect(isExternalHttpUrl(undefined)).toBe(false);
    expect(isExternalHttpUrl("not a url")).toBe(false);
  });
});

describe("isSafeDirectLink", () => {
  it("allows same-site paths, anchors, and mail or phone addresses", () => {
    expect(isSafeDirectLink("/knowledge/payroll")).toBe(true);
    expect(isSafeDirectLink("#payroll")).toBe(true);
    expect(isSafeDirectLink("?tab=policy")).toBe(true);
    expect(isSafeDirectLink("mailto:support@nexova.example")).toBe(true);
    expect(isSafeDirectLink("tel:+34600000000")).toBe(true);
  });

  it("does not treat an outside site or an unsafe scheme as direct", () => {
    expect(isSafeDirectLink("https://example.com")).toBe(false);
    expect(isSafeDirectLink("//example.com")).toBe(false);
    expect(isSafeDirectLink("javascript:alert(1)")).toBe(false);
  });
});

describe("isSafeLinkUrl", () => {
  it("accepts external http(s) links and safe direct links", () => {
    expect(isSafeLinkUrl("https://example.com")).toBe(true);
    expect(isSafeLinkUrl("/knowledge/payroll")).toBe(true);
    expect(isSafeLinkUrl("mailto:support@nexova.example")).toBe(true);
  });

  it("rejects unsafe and malformed values", () => {
    expect(isSafeLinkUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeLinkUrl("data:text/html,hello")).toBe(false);
    expect(isSafeLinkUrl("")).toBe(false);
    expect(isSafeLinkUrl(null)).toBe(false);
  });
});
