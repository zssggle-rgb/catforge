// Host-local adapter for the classic PostgreSQL GBrain installation created by team_brain.
// All mutations use the installed GBrain importer and relationship engine.
import { realpath } from "node:fs/promises";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";
import { createInterface } from "node:readline";
import { createReadStream } from "node:fs";

const [binary, brainId, source, pages, edges] = process.argv.slice(2);
const core = join(dirname(await realpath(binary)), "core");
const moduleAt = (file: string) => import(pathToFileURL(join(core, file)).href);
const { loadConfig, toEngineConfig } = await moduleAt("config.ts");
const { createEngine } = await moduleAt("engine-factory.ts");
const { importFromContent } = await moduleAt("import-file.ts");
const config = toEngineConfig(loadConfig());
if (config.engine !== "postgres") throw new Error("Expected target PostgreSQL engine");
const engine = await createEngine(config);
await engine.connect(config);

async function* batches(file: string, size: number) {
  let batch = [];
  const lines = createInterface({ input: createReadStream(file), crlfDelay: Infinity });
  for await (const line of lines) {
    batch.push(JSON.parse(line));
    if (batch.length === size) {
      yield batch;
      batch = [];
    }
  }
  if (batch.length) yield batch;
}

try {
  const [identity] = await engine.executeRaw("SELECT brain_id, enabled FROM persistence_brain WHERE singleton=1");
  if (identity?.brain_id !== brainId || identity.enabled !== false) {
    throw new Error("Target identity or persistence mode differs");
  }
  for await (const batch of batches(pages, 8)) {
    await Promise.all(batch.map(async ({ slug, content }) => {
      const result = await importFromContent(engine, slug, content, {
        sourceId: source, noEmbed: true, ingested_via: "catforge", source_kind: "file",
      });
      if (result.slug !== slug || result.status !== "imported" && result.status !== "skipped"
          || result.error || result.skip_reason || result.refusal) {
        throw new Error("GBrain declined an input page: " + slug);
      }
    }));
  }
  for await (const batch of batches(edges, 250)) await engine.addLinksBatch(batch);
} finally {
  await engine.disconnect();
}
