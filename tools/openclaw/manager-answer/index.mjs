import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { bindAnswer, candidateKey } from "./contract.mjs";

export default {
  id: "catforge-manager-answer",
  name: "CatForge manager answer",
  register(api) {
    api.on("before_agent_finalize", event => {
      const dir = process.env.CATFORGE_HANDOFF_DIR;
      if (!dir || !event.sessionId || event.sessionId !== process.env.CATFORGE_HANDOFF_SESSION ||
          !event.lastAssistantMessage?.trim()) return;
      const record = bindAnswer(event);
      // Separate attempts can have different tool results. The client uses only the
      // record matching the accepted draft in its own single-use directory.
      const key = candidateKey(event.lastAssistantMessage);
      const path = join(dir, key + ".json");
      const encoded = JSON.stringify(record ?? null);
      // A retry repeating a draft against conflicting evidence must fail closed.
      const conflict = existsSync(path) && readFileSync(path, "utf8") !== encoded;
      writeFileSync(path, conflict ? "null" : encoded, { mode: 0o600 });
    });
  },
};
