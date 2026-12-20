import { isDeepStrictEqual as same } from "node:util";
import { modelText, requireInput } from "../study-kit.mjs";
import campaign from "./CS-02.mjs";
import { verifyScript } from "./CS-03-verify.mjs";

const format = /脚本|分镜|口播|逐镜|逐句|解说词|讲解稿|台词|话术|宣传册|折页|旁白/;
const media = /短视频|直播|详情页|导购|门店|线下店/;
const write = /怎么(?:拍|写|讲|说)|如何(?:拍|写|讲|说)|咋(?:拍|写|讲|说)|写|拍一|文案|讲稿|怎么开场|怎么收尾/;

// CS-02 validates a topic, a requested format and the named resources. A
// licence scoped to a purpose, recipient or location cannot travel as a grant.
function restrictedUse(text) {
  const remaining = text
    .replace(/只(?=讲|看)/g, "")
    .replace(/[只仅](?:做|写|选|要)(?=短视频|直播|(?:商品)?详情页|门店|导购)/g, "")
    .replace(/厨房(?:空间)?有限/g, "")
    .replace(/[只仅]有(?=(?:同款|同型号)?(?:样机|展机|安装图)|素材许可|核对表|资料核对表|页面位|主播|直播间)/g, "");
  return /只|仅|限|专供|专用|专属|用途|使用范围|授权范围|内部|内审|非商用|不得外发|禁止外传/.test(remaining);
}

function effectDemo(text) {
  const action = /拍|摄|录制|镜头|特写|测试|试用|演示|展示|验证|证明|模拟|实验|试验|呈现|展现/;
  const result = /装入|装好后|安装后|放得下|齐平|留缝|除菌|除味|串味|静音|开门|取出抽屉/;
  return /效果|实效|实测/.test(text) ||
    text.split(/[,。.!?;]/).some(part => action.test(part) && result.test(part));
}

function match({ prompt, models }) {
  const text = prompt.replace(/\s/g, "");
  if (!models.length && !/冰箱|这款|这台|本品|这件产品/.test(text)) return 0;
  if (/投放后|发布后|效果如何|效果怎么样|成交效果|复盘|迭代|改款|新品定义|下一代/.test(text)) return 0;
  if (!format.test(text) && !/文案/.test(text) && /卖点|利益点|宣传方案|传播方案|投放节奏|宣传计划/.test(text)) return 0;
  return format.test(text) || media.test(text) && write.test(text) ||
    /(?:写|拟|出|编).{0,8}文案|文案(?:怎么|如何|咋)写/.test(text) ? 2 : 0;
}

function selectedCodes(raw) {
  const codes = kind => [...new Set(raw.match(new RegExp("(?<![A-Z0-9])" + kind + "[1-9][0-9]*(?![A-Z0-9])", "g")) ?? [])];
  const people = codes("A"), scenes = codes("U");
  requireInput(people.length <= 1 && scenes.length <= 1, "请一次选一个客群和场景，分别核对同题原文。");
  const text = raw.replace(/(?:面向|针对|选择|选定|给|用)?(?:人群|客群|场景)?(?:编号)?[:为是]?[AU][1-9][0-9]*(?![A-Z0-9])/g, "");
  requireInput(!/[AU]\d|(?:场景|人群|客群)编号/.test(text) && !/(?:别|不|排除|除了|不要|不用).{0,4}[AU]\d/.test(raw),
    "请核对本款选购问题下的客群和场景编号。");
  return { text, audience: people[0] ?? null, scene: scenes[0] ?? null };
}

function args(ctx) {
  const { prompt, models } = ctx;
  requireInput(models.length === 1, "请指定一款要写脚本的完整型号或品牌加容量。");
  const normalize = s => modelText(s).replace(/\s/gu, "");
  const code = normalize(models[0]);
  const raw = normalize(prompt).replaceAll(code, "\u0001");
  requireInput(!/宣传册|手册|折页|海报|图册|宣传单|小红书|抖音|公众号|微博|短信/.test(raw),
    "目前支持短视频、直播、商品详情页和门店导购。其他稿型需单独确认，不能直接替换。");
  requireInput(!restrictedUse(raw), "请明确本渠道能使用的素材。仅限内部或特定用途的许可不能用于一般制作。");
  requireInput(!effectDemo(raw), "目前只能核对同款说明和铭牌。请先提供与效果演示对应的同条件实测和使用许可。");
  requireInput(!/\d+(?:秒|分钟|字|镜|条|段|篇)|百分之百|保证|绝对|一定(?:能|可以)|永不|绝不|下单|转化率|引流|涨粉/.test(raw),
    "请核实制作要求与目标。当前只能按同款资料写分段稿，不能承诺具体效果、时长或篇幅。");
  const { text, audience, scene } = selectedCodes(raw);
  // Share CS-02's channel-local grants and withdrawal rules. Only translate
  // the requested format and unambiguous consumer action, never a permission.
  let request = text.replace(/讲解稿|讲稿|解说词/g, "脚本")
    .replace(/学会比较|学会量柜位|会量柜位|学会核对|学会对比|看懂怎么比/g, "完成比较")
    .replace(/给(?!我|这[款台]|[^,。!?]*\u0001)(?=[\p{Script=Han}]{2,15}(?:的|写|讲))/gu, "面向");
  if (!/门店|线下店/.test(request)) request = request.replace(/导购(?=脚本|话术|怎么讲|怎么说|口播)/, "门店");
  if (!/短视频|直播|详情页|门店|线下店/.test(request) && /分镜|逐镜/.test(request)) request += "，短视频";
  // A repeated format name on the writing request does not revise the
  // availability already given in a separate clause.
  request = request.replace(/(?<=写|编|拟|出)(短视频|直播|(?:商品)?详情页|门店)(?=的?(?:脚本|分镜|口播|话术|文案))/g,
    (word, channel, offset) => request.slice(0, offset).includes(channel) ? "" : word);
  const input = campaign.args({ ...ctx, prompt: request.replaceAll("\u0001", code) });
  const channels = input.campaign_brief.channels;
  requireInput(channels.length === 1, "请一次选一种稿型，可选短视频、直播、商品详情页或门店导购。");
  requireInput(!(audience || scene) || input.focus_need, "请同时写明本款选购问题编号，避免跨题沿用客群或场景编号。");
  requireInput(input.campaign_brief.goal || !/目标(?:是|为)|为了|希望(?:大家|顾客|观众)|看完让/.test(text),
    "请确认收尾希望顾客记住卖点、完成比较还是带条件咨询。");
  return { ...input, profile_type: "content_script", script_brief: { channel: channels[0].channel, audience, scene } };
}

function verify(data, ctx) {
  const { version, ...rest } = ctx.args;
  if (!same(args(ctx), rest)) throw Error("脚本条件与原问不一致。");
  return verifyScript(data, ctx);
}

function present(data) {
  return { subjects: [data.content_script.product.model], primary: data.report.findings,
    actions: ["建议按本款原文逐句核准，确认渠道和素材使用许可。", "建议目标、客群、场景或资源变化时重新核对脚本。"] };
}

export default { match, args, verify, present };
