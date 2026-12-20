export class Clarify extends Error {}

// Keep the original question verbatim. Normalize only the identifier we compare.
export const modelText = text => text.replace(/[！-～]/gu, c =>
  String.fromCharCode(c.charCodeAt(0) - 0xfee0)).toUpperCase();

export function explicitModels(text) {
  return modelText(text).match(/[A-Z]{2,}-\d{2,}[0-9A-Z-]*(?:\([A-Z0-9]+\)[0-9A-Z-]*)?/gu) ?? [];
}

/** Resolve an incomplete business request before a tool call, without inventing missing inputs. */
export function requireInput(condition, message) {
  if (!condition) throw new Clarify(message);
}
