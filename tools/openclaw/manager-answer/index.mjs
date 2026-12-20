import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { bindAnswer, candidateKey, explicitModels } from "./contract.mjs";

export default {
  id: "catforge-manager-answer",
  name: "CatForge manager answer",
  register(api) {
    api.on("before_prompt_build", event => {
      if (!process.env.CATFORGE_HANDOFF_SESSION) return;
      const models = explicitModels(event?.prompt ?? "");
      return { prependSystemContext: [
        "此会话由品牌经理简报交付程序接收。自主读取最适用的 CatForge Skill 并调用对应 MCP。",
        "冲击、抢量和跟价属竞品动态。明确了我品就必须传 own_skus 数组，不能省略。仅问成交价高低、跨渠道均价或复盘经验属单品经营，指定对手用 reference_model。多款复盘与先查谁合用一次 review。",
        "问备选、争顾客、排名、哪些竞品走选购关系 both。从我品查哪些竞品只传 own，榜单指定一对只传 competitor 并在原问中保留双方。仅当用户指定了两款要做取舍或成交比较，才调用双品比较。单品核心价值、配置、宣传主张用产品定义，哪些家庭、需求和选购难题用消费者需求。",
        "先看原问要找什么对象。找哪些竞品或对手，哪怕还要按渠道和功能取舍，也要先读 catforge-competitor-relations。单款用户的需求和难题才用 consumer_demand。产品本身的技术、价值和承诺用 product_definition。若工具提示研究对象有误，重读对应 Skill 后按完整原问纠正。",
        "先用 skills_read 阅读对应技能。四种研究均需 compact=true, plan=true, lookup=model, prompt=逐字复制本轮用户问题，保留所有条件。经营与竞争动态用 focus 和 plan=true，不填 prompt。",
        "原样保留每款完整型号（包括横线、括号和字母）。简称多款时原样传简称，遇候选立即停止，不自行选款。",
        "收到带内部选项的结果即停止查询，只返回 PICK 加三个空格分隔的序号。补充只有0时首位必须填0。只要列有追问末位必须从1开始。仅在追问为空时末位填0。程序直接交付正文、限制和建议。",
        models.length ? "本轮请求中出现的型号为 " + JSON.stringify([...new Set(models)]) : "",
      ].join("\n") };
    });
    api.on("before_agent_finalize", event => {
      const dir = process.env.CATFORGE_HANDOFF_DIR;
      if (!dir || !event.sessionId || event.sessionId !== process.env.CATFORGE_HANDOFF_SESSION ||
          !event.lastAssistantMessage?.trim()) return;
      const record = bindAnswer(event);
      if (process.env.CATFORGE_AUDIT_SKILLS === "1") {
        const messages = event.messages.slice(event.messages.findLastIndex(x => x.role === "user") + 1);
        const trace = messages.filter(m => m.role === "toolResult").map(m => {
          const detail = m.details?.result?.details ?? m.details;
          const data = detail?.structuredContent;
          return { tool: m.details?.tool?.id ?? m.toolName, failed: !!(m.isError || m.details?.result?.isError),
            question: data?.question_id, focus: data?.focus, status: data?.status };
        });
        writeFileSync(join(dir, "trace.json"), JSON.stringify(trace), { mode: 0o600 });
        if (record) {
          const reads = messages.filter(m => m.role === "toolResult" && !m.isError && !m.details?.result?.isError &&
            (m.toolName === "read" || m.details?.tool?.id === "openclaw:core:skills_read"));
          record.skillReads = reads.flatMap(m => {
            const names = JSON.stringify(m.content).match(/name: catforge-[\w-]+/g) ?? [];
            return names.map(x => x.substring(6));
          });
          record.tools = trace.map(m => m.tool);
          record.failedTools = trace.filter(m => m.failed).length;
        }
      }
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
