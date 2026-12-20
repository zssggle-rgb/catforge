import { Clarify } from "./task.mjs";

/** Resolve an incomplete business request before a tool call, without inventing missing inputs. */
export function requireInput(condition, message) {
  if (!condition) throw new Clarify(message);
}
