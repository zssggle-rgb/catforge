import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { modelText, requireInput } from "../study-kit.mjs";
import strategy from "./CS-01.mjs";

const labels = { short_video: "短视频", product_page: "商品详情页", livestream: "直播", store: "门店" };
const channelNames = { 短视频: "short_video", 商品详情页: "product_page", 详情页: "product_page",
  直播: "livestream", 直播间: "livestream", 门店: "store", 线下店: "store" };
const media = /短视频|商品详情页|详情页|直播间?|门店|线下店/g;
const goals = [
  ["recall", /记住|记忆|复述|记牢/],
  ["comparison", /完成比较|完成(?:条件|适配)?核对|比较目标|看懂适(?:用|配)条件|目标(?:是|为)?比较/],
  ["qualified_inquiry", /合格咨询|有效咨询|带(?:着)?(?:条件|尺寸)咨询/],
];
const approvals = [
  ["budget", /预算/], ["calendar", /档期|日历|排期/], ["review", /产品审核/],
  ["measurement", /观察窗、基线及停止阈值/],
];
const licence = /素材(?:使用)?(?:许可|授权|使用权)|拍摄授权|授权|许可/;
const resources = [
  ["同款展机", /(?:同款|同型号)?展机/], ["同款样机", /(?:同款|同型号)?样机/],
  ["素材许可", licence], ["页面位", /页面位|详情页位/],
  ["直播间", /直播间/], ["主播", /主播|直播人员/], ["资料核对表", /(?:资料)?核对表/],
  ["同款安装图", /(?:同款|同型号)?安装图/],
];
const removed = "失效|过期|到期|作废|收回|下架|归还|退还|退回|还回去|借出|损坏|调走|用不了|关闭|暂停|撤(?:下|走|掉|回|销|场)?";
const deny = "(?:" + removed + "|不可用|不能用|不能使用|无法使用|不再(?:可用|使用|有效|提供|有)|不在|不安排|不投放?|不做|不走|不使用|不用|不要|不开放|不考虑|禁用|停用|没有|没了?|暂无|无效|无|排除|取消)";
const beforeDeny = new RegExp(deny + "(?:了|的)?(?:这台|那台|该|这份|那份)?$");
const afterDeny = new RegExp("^(?:现已|现在|已经|目前|暂时|已|被|又|均|都|也|被人)*" + deny + "(?:了|的|掉)?$");
const unresolvedChange = new RegExp(removed + "|不可用|停用|不再有效|不能用|无法使用|授权取消");
const assetName = resources.map(([, cue]) => cue.source).join("|");
const assetList = new RegExp("(?:(?:" + assetName + ")(?:和|及|与|、|以及))+$");
const channelList = /(?:(?:短视频|商品详情页|详情页|直播|门店)(?:和|及|与|、|以及))+$/;
const only = /(?:只|仅)(?:做|用|限|有|选|投|走)?(短视频|商品详情页|详情页|直播|门店)(?!和|及|与|、|以及)/;
const pending = /待核|待定|待确认|未|还没|没有确认|不确定|申请中|有待|待审批|需确认|可能|是否|能否|尚不明确/;
const confirmed = /(?:已(?:经)?(?:确认|通过|批准|落实|取得|获批)|确认可用)/;

function match({ prompt, models }) {
  if (models.length > 1 || /脚本|分镜|口播|逐句|讲解稿|写.{0,4}文案|逐镜|投放后|宣传后|效果如何|效果怎么样|效果复盘|复盘投放/.test(prompt)) return 0;
  const text = prompt.replace(/\s+/g, "");
  if (/(?:宣传|传播|推广)(?:的)?(?:方案|计划|安排|节奏|物料|渠道分工)|投放节奏/.test(text)) return 2;
  if (!models.length && !/这款|这台|冰箱/.test(text)) return 0;
  return /(?:如何|怎么|咋)(?:组织|做|搞|安排)?(?:一波|一次)?(?:宣传|传播|推广)|(?:宣传|传播|推广)(?:该|要)?(?:怎么|咋|如何)|(?:渠道|物料).{0,6}(?:分工|分配|先做|安排|准备)|(?:短视频|详情页|直播|门店).{1,14}(?:怎么配合|如何分工|怎么分工)/.test(text) ? 2 : 0;
}

const ambiguous = "请明确哪一个渠道或哪项素材被撤回或仍待确认。";
// All declarations share the modelText-normalized input from withoutSubject.
const clauses = text => text.split(/[,。.!?;\n]|但是?|不过|然而|可是|后来/).filter(Boolean);
const collective = /以上|上述|前述|前面|此前|之前|这些|它们|这批|那批|这俩|那俩|两者|二者|双方|各项|[二两三四五六七八九\d]+(?:样|件|项|个|份)|全部|一概|统统|一律|均|都/;
const uncertainUse = /不|未|无|没|否|待|停|撤|禁|取消|暂停|暂缓|暂时|暂且|暂缺|拒绝|限制|失效|到期|过期|收回|退回|作废|冻结|存疑|受限|再议|待定|另议|搁置|有变|另说|有问题|再确认|先等等|作罢|勿|别/;
const coordinatedAssets = new RegExp("^(?:(?:和|及|与|、|以及)(?:" + assetName + "))*$");
const ownerOnly = new RegExp("^(?:已有|有|没有|撤掉|撤下|的)?(?:" + assetName + ")");
const currentPrefix = /^(?:目前|现在|仍然|仍|现|仅限|仅|只|也|还|已经|已){0,3}$/;
const resourceOwner = new RegExp("(?:" + media.source + ")(?:的)?");
const isApproval = part => approvals.some(([, cue]) => cue.test(part)) ||
  (!resources.some(([, cue]) => cue.test(part)) && /审核|审批/.test(part));

function availability(before, after, room) {
  if (pending.test(before + after)) return "unknown";
  if (beforeDeny.test(before.replace(channelList, "")) || afterDeny.test(after) ||
      /^(?:不可用|不能用|不再可用|禁用|停用)/.test(after)) return "unavailable";
  if (/筹备|计划开|拟用|准备开/.test(before.slice(-4)) || /^(?:在)?(?:筹备|计划|准备中)/.test(after)) return "planned";
  const prefix = before.replace(channelList, "");
  const modifier = prefix.match(/(?:可用的?|已开通的?|已确认的?|现有)$/);
  if (!room && (modifier && !after && currentPrefix.test(prefix.slice(0, modifier.index)) ||
      currentPrefix.test(prefix) && /^(?:均|都|已|已经)?(?:可用|能用|已开通|开通|已确认可用)(?:了|的)?$/.test(after))) return "available";
  return null;
}

function recordResource(row, name, state) {
  if (state === "available") {
    requireInput(!row.withdrawn?.includes(name), "同一素材既被排除又被声明可用，请确认当前状态。");
    if (!row.resources.includes(name)) row.resources.push(name);
  } else {
    row.resources = row.resources.filter(x => x !== name);
    if (state === "unavailable" && !row.withdrawn?.includes(name)) (row.withdrawn ??= []).push(name);
  }
}

function resourceState(part, hit) {
  const before = part.slice(0, hit.index).replace(assetList, ""), after = part.slice(hit.index + hit[0].length);
  if (pending.test(before + after)) return "unknown";
  if (beforeDeny.test(before) || afterDeny.test(after) ||
    /^(?:已|已经|被)?(?:撤下|撤走|撤掉|撤回|撤销|停用|取消|收回|不可用|失效|过期|作废)/.test(after)) return "unavailable";
  const prefix = before.replace(resourceOwner, "");
  const modifier = prefix.match(/(?:已有|有|备好|已提供|已取得|已获得|已确认|具备)$/);
  if (!/^(?:许可|授权)$/.test(hit[0]) &&
      (modifier && currentPrefix.test(prefix.slice(0, modifier.index)) && coordinatedAssets.test(after) ||
        currentPrefix.test(prefix) && /^(?:已确认|齐全|可用|已就绪|已到位|已获批)(?:了)?$/.test(after))) return "available";
  return null;
}

function readChannels(text) {
  const rows = new Map(), declared = new Set();
  const pendingLicences = new Set();
  const parts = clauses(text);
  const names = [...new Set([...text.matchAll(media)].map(hit => channelNames[hit[0]]))];
  for (const channel of names) rows.set(channel, { channel, availability: "unknown", resources: [] });
  let current, previous = [], priorApproval = false;
  for (const part of parts) {
    const mentions = [...part.matchAll(media)];
    const local = [...new Set(mentions.map(hit => channelNames[hit[0]]))];
    if (local.length) current = local.length === 1 ? local[0] : undefined;
    for (const hit of mentions) {
      const word = hit[0], channel = channelNames[word];
      const rest = part.slice(hit.index + word.length);
      const linked = rest.replace(/^(?:(?:和|与|及|、|以及)(?:商品详情页|详情页|短视频|直播|门店))+/, "");
      const status = availability(part.slice(0, hit.index), linked, word === "直播间");
      // A second mention is evidence about the current state. Only a clear
      // owner label ("门店有展机") can repeat without requalifying a channel.
      if (status === null) {
        requireInput(!declared.has(channel) || word === "直播间" || ownerOnly.test(linked), ambiguous);
        continue;
      }
      const row = rows.get(channel);
      requireInput(!declared.has(channel) || row.availability === status,
        `${labels[channel]}的使用条件前后不一致，请确认该渠道目前能否使用。`);
      declared.add(channel);
      row.availability = status;
    }
    const assets = [];
    for (const [name, cue] of resources) {
      for (const hit of part.matchAll(new RegExp(cue, "g"))) {
        const known = names.filter(key => rows.get(key).resources.includes(name));
        let state = resourceState(part, hit);
        if (name === "素材许可" && state === null) state = "unknown";
        if (state === "available" && name.startsWith("同款") && !/^同(?:款|型号)/.test(hit[0])) state = null;
        // A later unrecognised qualification cannot inherit permission from
        // an earlier affirmative clause. Preserve a unique referent for ellipsis.
        if (state === null && known.length) state = "unknown";
        if (state === null) {
          assets.push({ name });
          continue;
        }
        // An explicit withdrawal can refer back to a previously named asset.
        // With multiple possible owners never attribute it to the last channel.
        const inferred = state !== "available" && !local.length && known.length;
        requireInput(!inferred || known.length === 1, ambiguous);
        const owner = inferred ? known[0] : current ?? (names.length === 1 ? names[0] : undefined);
        requireInput(owner && local.length <= 1, "请分别说明每种素材属于哪个渠道及是否获准使用。");
        const row = rows.get(owner);
        if (name === "素材许可") {
          requireInput(state !== "available" || !pendingLicences.has(owner),
            "同一渠道的素材许可仍有待核条件，请先确认当前使用范围。");
          if (state === "unknown") pendingLicences.add(owner);
        }
        if (state !== "available" && /同款[样展]机/.test(name) && !row.resources.includes(name))
          requireInput(!row.resources.some(key => /同款[样展]机/.test(key)), ambiguous);
        recordResource(row, name, state);
        assets.push({ row, name, state });
      }
    }
    // A collective or unnamed restriction can reach back beyond the last
    // clause. Never treat an unassigned negative as continuing permission.
    const implicitReview = priorApproval && /^(?:现|目前|现在)?(?:未|没|不)通过$/.test(part);
    const unnamed = !assets.length && !local.length && !isApproval(part) && !implicitReview;
    if ([...rows.values()].some(row => row.resources.length)) {
      if (collective.test(part) && (unnamed || uncertainUse.test(part)))
        requireInput(!uncertainUse.test(part) && /(?:都|均)(?:仍|已)?(?:可用|有效|获批|就绪)$/.test(part), ambiguous);
      else if (unnamed && uncertainUse.test(part)) requireInput(afterDeny.test(part), ambiguous);
    }
    priorApproval = approvals.some(([, cue]) => cue.test(part));
    if (unresolvedChange.test(part) && !isApproval(part)) {
      requireInput(assets.some(a => a.state === "unavailable" || a.state === "unknown") ||
        local.some(key => rows.get(key).availability === "unavailable") || afterDeny.test(part), ambiguous);
    }
    if (assets.length || local.length) {
      previous = assets.length ? assets : local.map(key => ({ row: rows.get(key) }));
    } else if (afterDeny.test(part) || /^(?:目前|还|仍然?)?(?:待核|未确认|待确认|尚未确认)(?:可用)?$/.test(part)) {
      requireInput(previous.length === 1 && previous[0].row, ambiguous);
      const [{ row, name }] = previous;
      const status = afterDeny.test(part) ? "unavailable" : "unknown";
      if (name) recordResource(row, name, status);
      else {
        // A correction can refer to a channel that was only named in a script request.
        declared.add(row.channel);
        row.availability = status;
      }
      previous = [];
    } else {
      requireInput(!previous.length || isApproval(part) ||
        !/^(?:已|现|刚|被|又|还没|待|未|暂|不能|无法|用不|不再)/.test(part), ambiguous);
      previous = [];
    }
  }
  const locked = text.match(only)?.[1];
  requireInput(!locked || [...rows.values()].every(r => r.channel === channelNames[locked] ||
    r.availability === "unavailable"), "已限定单一渠道，请确认其他提到的渠道是否排除。");
  return [...rows.values()];
}

function readApprovals(text) {
  const accepted = new Set();
  const keys = new RegExp(approvals.map(([, pattern]) => pattern.source).join("|"), "g");
  let previous = [];
  for (const part of clauses(text)) {
    const named = approvals.filter(([, cue]) => cue.test(part)).map(([key]) => key);
    if (!named.length) {
      // A bare later review or an omitted subject can cancel a confirmation.
      // It cannot establish a missing approval.
      if (isApproval(part)) accepted.delete("review");
      else if (previous.length && /^(?:现|目前|已|刚|被|又|还没|没|待|未|暂|不|取消|撤)/.test(part) &&
          !resources.some(([, cue]) => cue.test(part)) && ![...part.matchAll(media)].length)
        for (const key of previous) accepted.delete(key);
      previous = [];
      continue;
    }
    const list = part.replace(keys, "#").replace(/#(?:(?:、|和|及|与)#)+/g, "#");
    const granted = !pending.test(part) && !/不|无|撤|取消|没/.test(part) &&
      new RegExp("^(?:现|目前)?(?:" + confirmed.source + "#|#" + confirmed.source + ")(?:了)?$").test(list);
    for (const key of named) {
      if (granted) accepted.add(key);
      else accepted.delete(key);
    }
    previous = named;
  }
  return approvals.map(([key]) => key).filter(key => accepted.has(key));
}

// A chosen label is "brand full-code". Consume the subject as a whole only
// at a clause boundary. Keep qualifiers such as 不保证 attached to the predicate.
function withoutSubject(prompt, model) {
  const text = modelText(prompt).replace(/\s/g, ""), code = modelText(model).replace(/\s/g, "");
  const start = text.indexOf(code);
  if (start < 0) return text;
  const prefix = text.slice(0, start);
  const label = /^[A-Z]+-\d/.test(code) && prefix.match(/(?:^|[,.!?;。、])(\p{Script=Han}{2,8}|[A-Z]{2,14})$/u)?.[1];
  const trim = label && !/不|无|没|未|仅|只|待|禁止|暂|原来|据说|可能|能否|是否/.test(label) &&
    ![...label.matchAll(media)].length && !resources.some(([, cue]) => cue.test(label));
  return (trim ? prefix.slice(0, -label.length) : prefix) + text.slice(start + code.length);
}

// A channel selection can narrow a brief. A licence tied to that channel
// cannot: the brief has no fields for permitted uses, recipients or regions.
const campaign = "(?:宣传|传播|推广)(?:方案|计划)";
const channelChoice = new RegExp("^(?:" + campaign + ")?[只仅](?:做|写|要|用|限|有|选|投|走)?" +
  "(?:" + media.source + ")(?:(?:和|及|与|、|以及)(?:" + media.source + "))*" +
  "(?:可用|能用|已开通|已确认可用|(?:导购)?(?:脚本|文案|话术|分镜|口播)|" + campaign + ")?$");
const useLimit = /只|仅|限|专供|专用|专属|用途|(?:使用|授权|可用)范围|内部|内审|非商用|(?:地区|本地|线上|线下|本店|电商|平台)使用|另行授权/;
const distribution = /公开|对外|外发|外传|外宣|外用|商用|商业使用|发布|分发|传播(?!方案|计划)|转(?:载|发|授权)|扩散|出街|剪辑|印刷|推广(?!方案|计划)|用于|广告|投流|购买流量/;
const unclearRights = /未获(?:得)?(?:使用)?(?:授权|许可)|(?:许可|授权)未获|不含.{0,6}投放|不允许投放|使用权存疑|(?:素材|物料).{0,6}不能使用/;

// Channel availability and a withdrawn asset are representable states.
// A restriction on *using* that asset in a medium is not. Inspect the
// whole clause before readChannels can assign a later general permission.
const singleState = new RegExp("^(?:" + deny + ")(?:" + media.source + "|" + assetName + ")$");
const namedMedia = new RegExp(media.source);
const useObject = /素材(?!许可|授权|使用权)|物料|图片|资料|内容|文案|海报|照片|视频素材/;
const useAction = /使用(?!权|许可)|投放|上网|上线|上传|播放|播出|投播|刊登|推送|发送|发到|放到|放在/;
const forbidden = /禁止|禁用|严禁|不准|不得|不许|不允|不能|不可|不让|无法|未经|未获|未取得|没有|无权|勿|别在/;

function restrictedMaterial(clause) {
  const part = clause.replace(/素材使用权/g, "素材许可");
  if (singleState.test(part)) return false;
  if (uncertainUse.test(part) && /投放权|传播权|使用权|发布权/.test(part)) return true;
  if (!forbidden.test(part)) return false;
  if (useObject.test(part) || useAction.test(part)) return true;
  const rest = part.replace(media, "").replace(/可用|能用/g, "");
  return namedMedia.test(part) && /在|到|向|上|用|发|投|放|传|播/.test(rest);
}

function conditionalUse(part) {
  // Evaluate exceptions in either order, including "短视频不在授权内".
  if (/授权|许可|版权|使用权/.test(part) &&
      /(?:不|未|没)(?:含|包|涵盖|覆盖|适用|在|涉及|支持|允许)|排除|除外/.test(part)) return true;
  const approval = /审批|审核|申请|审查|获批|批准|同意|另审|再审/;
  const condition = /需|须|要|另|重新|再|单独|先|才可|方可|征得|等候|通过后/;
  // A status of an identified asset ("素材许可需续约") still belongs to
  // readChannels; it does not imply a separate approval for publishing.
  if (!condition.test(part)) return false;
  if (approval.test(part) && (distribution.test(part) || !approvals.some(([, cue]) => cue.test(part)))) return true;
  return /许可|授权/.test(part) && (distribution.test(part) || /投放|使用(?!许可|权)|制作|拍摄|演示/.test(part));
}

// A permission is a resource only when the entire clause denotes its
// state. In particular an audience inside a usage term is not a channel.
const rights = /权|许可|有效期|使用期|归属|用途|用于|商用|使用范围/;
const pendingLicence = new RegExp("^(?:(?:" + licence.source +
  ")(?:待核|待审核|待确认|需续约|审批中|临时冻结|未确认|申请中)|据说有(?:" + licence.source + "))$");
const deniedList = new RegExp("^(?:" + deny + ")(?:" + assetName +
  ")(?:(?:和|及|与|、|以及)(?:" + assetName + "))*$");

function supportedLicence(part) {
  if (!rights.test(part)) return true;
  // An owner label must precede the declaration, never interrupt it.
  const body = part.replace(new RegExp("^(?:" + media.source + ")(?:的)?"), "");
  const hits = [...body.matchAll(new RegExp(licence, "g"))];
  if (hits.length !== 1) return false;
  const [hit] = hits;
  if (pendingLicence.test(body) || deniedList.test(body)) return true;
  if (!hit.index && afterDeny.test(body.slice(hit[0].length))) return true;
  return resourceState(body, hit) === "available" &&
    !resourceOwner.test(body.slice(0, hit.index).replace(assetList, ""));
}

// Free prose cannot silently qualify a grant. Account for the other
// clauses using the brief vocabulary, including CS-01's parsed focus.
// These tokens cannot establish permission or availability themselves.
const briefWords = new RegExp([
  assetName, media.source, ...goals.map(([, cue]) => cue.source), ...approvals.map(([, cue]) => cue.source),
  /宣传|传播|推广|方案|计划|物料|安排|渠道|分工|配合|节奏|投放|组织|准备|先做|一次|一波/,
  /帮我|给我|麻烦|请问|请|给|如何|怎么|咋|哪些|什么|写|拟|编|出|一份|一版|一条|一段|一个|做|搞/,
  /导购|脚本|逐镜|分镜|口播|文案|话术|逐句|讲解稿|卖点|品牌|产品|这款|这台|本款|这件/,
  /问题|只看|只讲|面向|面对|针对|关注|担心|在意|家庭|用户|顾客|消费者|目标|为了|希望|记住|想|让/,
  /可用|能用|开通|已有|仍有|具备|仅限|仅|目前|现在|现|已经|已|被|这台|那台|后来|仍|都|均/,
  /确认|通过|另议|审核|结果|有问题|待核|待定|待确认|未确认|未通过|未|筹备中|等调度|维修中|在外地|原来有|拿不准/,
  /用不了|是否|确定|[尚还](?=未)/,
  /以及|和|与|及|是|为|有|了|的|吗|呢|个|[、:()]/,
].map(word => word.source ?? word).join("|"), "gu");
const questionReference = /(?<![A-Z\d])(?:按|围绕|聚焦)?(Q[1-9]\d*)(?![A-Z\d])/gu;
function checkGrantContext(text, { focus_need, message_focus }) {
  for (const part of clauses(text)) {
    if (rights.test(part) || channelChoice.test(part) || singleState.test(part) || afterDeny.test(part)) continue;
    // Consume only CS-01's locked selector. Standalone 按 can introduce a usage condition.
    const clause = part.replace(questionReference, (phrase, code) => code === focus_need ? "" : phrase);
    const body = message_focus.terms.reduce((s, word) => s.replaceAll(word, ""), clause);
    const rest = body.replace(briefWords, "");
    requireInput(!rest || (resources.some(([, cue]) => cue.test(part)) && afterDeny.test(rest)),
      "素材许可还有未能核对的附加条件，请分开说明用途、可用渠道和当前状态。");
  }
}

function requireSupportedUse(text) {
  // Check the whole request before assigning assets to media. Otherwise a
  // late qualifier can start a new channel, or an earlier one can disappear.
  for (const part of clauses(text)) {
    const use = part.replace(/拍摄授权/g, "素材许可");
    if (channelChoice.test(use)) continue;
    const scope = use.replace(/厨房(?:空间)?有限/g, "小厨房").replace(/只(?=讲|看)/g, "")
      .replace(/^(?:只|仅仅?)(?:要|想|希望)(?:让)?(?:顾客|用户|消费者)?(?=记住|复述|完成比较|带着条件咨询)/, "")
      .replace(/[只仅]有(?=(?:同款|同型号)?(?:样机|展机|安装图)|素材许可|素材授权|主播|直播间)/g, "");
    const demo = /拍|录制|出镜|演示|展示|展出|试用|示范|摄像|录像|上镜|出样|实操/.test(use);
    requireInput(supportedLicence(use) && !useLimit.test(scope) && !unclearRights.test(use) && !conditionalUse(use) && !restrictedMaterial(use) &&
      !(distribution.test(use) && uncertainUse.test(use)) &&
      !(demo && (uncertainUse.test(use) || /难以|避免|仅|只/.test(use))),
    "请分别说明各渠道能使用哪些素材，是否允许拍摄、演示和公开发布。仅供内审的素材暂不安排对外制作。");
  }
}

function args(ctx) {
  const { prompt, models } = ctx, text = prompt.replace(/\s/g, "");
  requireInput(models.length === 1, "请指定一款产品，再按同款主张和素材准备宣传方案。");
  requireInput(!ctx.channels?.length && !ctx.dates?.length && !ctx.dimension &&
    !/抖音|小红书|公众号|电梯广告|户外广告|微博|朋友圈|电视广告|海报投放|[0-9一二三四五六七八九十百]+(?:万元?|元|天|周|月|日)|保证适配/.test(text),
    "请明确本次适用的渠道及资源，本题不安排具体金额、日期或未经验证的适配承诺。");
  const choices = goals.filter(([, cue]) => cue.test(text));
  requireInput(choices.length <= 1 && !/销量|销售额|转化率|提高成交|促成下单|不(?:要|以|做|是).{0,4}(?:记住|比较|咨询|复述)/.test(text),
    "请先选一个主要行动，例如复述卖点、完成条件比较或产生合格咨询。");
  const declarationsText = withoutSubject(prompt, models[0]);
  requireSupportedUse(declarationsText);
  const brief = { goal: choices[0]?.[0] ?? null, channels: readChannels(declarationsText) };
  const checks = readApprovals(declarationsText);
  if (checks.length) brief.confirmed = checks;
  // Delegate customer constraints and the question-number lock to CS-01.
  const declarations = [media.source, ...resources.map(([, cue]) => cue.source), ...approvals.map(([, cue]) => cue.source)];
  const filtered = text.replace(new RegExp("(?:" + deny + ")?(?:" + declarations.join("|") + ")(?:" + deny + ")?", "g"), "")
    .replace(/、(?:担心|关注|在意)(?=串味|分区|保鲜)/g, "和");
  const base = strategy.args({ ...ctx, prompt: filtered });
  if (brief.channels.some(row => row.resources.includes("素材许可")))
    checkGrantContext(declarationsText, base);
  return { ...base, profile_type: "campaign_plan", campaign_brief: brief };
}

function check(condition) {
  if (!condition) throw Error("宣传方案与本次目标、渠道资源或卖点原件不一致。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object")
    return "{" + Object.keys(value).sort().map(key => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
  return JSON.stringify(value);
}

// Recompute the server's typed projection after the MCP wire round trip.
function verifyBinding(plan) {
  const projected = structuredClone(plan);
  delete projected.delivery.binding;
  delete projected.product.facts;
  if (projected.message) {
    const point = projected.message.point;
    point.specifications = point.specifications.map(s => [s.material.evidence_id, s.caution]);
  }
  check(createHash("sha256").update(canonical(projected)).digest("hex") === plan.delivery.binding);
}

function verifyClaim(plan) {
  const d = plan.delivery, claim = d.claim, message = plan.message;
  if (!claim) {
    check(!message && ["missing", "choose"].includes(d.selection) &&
      !plan.pace.length && !Object.keys(plan.sources).length && plan.state !== "draft");
    return;
  }
  const { route: r, point: p } = message;
  const audience = Object.keys(r.local_audiences).length ? Object.keys(r.local_audiences) : r.audiences.map(a => a.local);
  const ids = [...new Set([...p.quotes.map(q => q.evidence_id), ...r.audiences.flatMap(a => a.source_ids)])];
  check(d.selection === "selected" && claim.product_node === plan.product.node && claim.point_node === p.node &&
    r.need_node === claim.need_node && r.criterion_node === claim.criterion_node &&
    (!plan.focus_need || r.need_number === plan.focus_need) && p.quotes.length && r.scenes.length && audience.length &&
    r.benefits.some(b => b.section !== "endorsement" && b.point_codes.includes(p.code)) &&
    same([...claim.audience_ids].sort(), audience.sort()) && same(claim.scene_nodes, r.scenes.map(s => s.node)) &&
    same(claim.source_ids, ids) && same(Object.keys(plan.sources).sort(), [...ids].sort()) &&
    message.angle === claim.suggestion && d.core.includes(message.angle) && claim.limits.every(x => d.core.includes(x)));
  for (const q of p.quotes) {
    const source = plan.sources[q.evidence_id];
    check(source?.evidence_id === q.evidence_id && ["selling_point", "positioning"].includes(source.kind) &&
      q.excerpt && [source.value, source.label, source.tag].some(x => typeof x === "string" && x.includes(q.excerpt)));
  }
  check(r.audiences.every(a => a.source_ids.every(id => plan.sources[id]?.kind === "audience_text")));
}

function verifyRows(data) {
  const p = data.campaign, d = p.delivery, goal = p.brief.goal;
  const rows = data.report.findings, refs = data.provenance.evidence;
  let i = 0;
  function row(label, detail, path, conditional) {
    const item = rows[i], ref = refs[i], id = "E" + (++i);
    check(item.label === label && item.detail === detail && same(item.evidence_refs, [id]) &&
      item.confidence === (conditional ? "conditional" : "coverage") &&
      ref.evidence_id === id && ref.field_path === "/campaign/" + path && ref.excerpt === detail);
    return id;
  }
  const core = row("核心信息与边界", d.core, p.message ? "message" : "delivery/selection", p.message);
  const objective = row(goal ? "传播目标" : "目标待选", d.objective, goal ? "brief/goal" : "goal_options", goal);
  const preparation = row("先做什么", d.preparation, "delivery/preparation", true);
  const channels = p.channels.map((item, j) => {
    const task = item.task, declared = p.brief.channels.find(c => c.channel === item.channel);
    const active = ["trial", "prepare"].includes(task.status);
    check(labels[item.channel] && task.claim_binding === (d.claim?.binding ?? null) &&
      !d.excluded.includes(item.channel) && (!task.demonstration || active));
    if (declared) {
      check(item.origin === "brief" && declared.availability === item.availability &&
        same(task.withdrawn, declared.withdrawn ?? []) &&
        same(declared.resources.filter(key => !task.withdrawn.includes(key)), item.resources) &&
        same(task.missing, task.required.filter(key => !item.resources.includes(key) || task.withdrawn.includes(key))));
    } else check(item.origin === "option" && !p.brief.channels.length && task.status === "option");
    if (active) check(declared && goal && p.message && item.availability === "available" &&
      !task.missing.length && task.required.includes("素材许可"));
    if (task.status === "trial") check(p.brief.confirmed?.length === approvals.length);
    return row(labels[item.channel] + (declared ? "" : "（备选）"), task.instruction, "channels/" + j, active);
  });
  const release = row("投放条件和顺序", d.release, "delivery/release", true);
  const metric = goal ? row("观察指标", p.measurement, "measurement", true) : objective;
  const stop = row("停止条件", d.stop, "delivery/stop", true);
  check(rows.length === i && refs.length === i);
  const answer = (question, body, evidence_refs) => ({ question, answer: [...body].slice(0, 1200).join(""), evidence_refs });
  check(same(data.follow_ups, [
    answer("这次向谁讲什么？", d.core, [core]),
    answer("哪些物料可以先准备？", d.preparation + p.channels.map(c => c.task.instruction).join("") + d.release,
      [preparation, ...channels, release]),
    answer("如何观察，什么情况下先停？", (p.measurement ?? d.objective) + d.stop, [metric, stop]),
  ]));
}

function verify(data, ctx) {
  const p = data.campaign, req = ctx.args, d = p?.delivery;
  check((!ctx.question || ctx.question === "CS-02") && req.profile_type === "campaign_plan" && req.lookup === "model" &&
    p?.question_id === "CS-02" && p.method_version === "1.1" && p.source_method_version === "1.1" &&
    p.version === data.version && (!req.version || req.version === p.version) && data.analysis_id &&
    same(data.scope, p.scope) && p.scope.snapshot === data.provenance.snapshot_id && p.scope.project_id &&
    (!req.category_code || req.category_code === p.scope.category_code) && p.state === data.status &&
    same(p.gaps, data.gaps) && d?.summary === data.summary && same(p.brief, req.campaign_brief) &&
    same(d.message_focus, req.message_focus) && p.focus_need === (req.focus_need ?? null));
  if (ctx.prompt && ctx.models) {
    const { version, ...rest } = req;
    check(same(args(ctx), rest));
  }
  const clean = x => x.normalize("NFKC").replace(/\s/g, "").toUpperCase();
  const name = clean(req.sku), model = clean(p.product.model), brand = clean(p.product.brand ?? "");
  const capacity = model.match(/^[A-Z]+-(\d+)/)?.[1];
  check(name === model || name === brand + model || (p.scope.category_code === "REFRIGERATOR" && brand &&
    capacity && name.replace(/(?:L|升)?(?:冰箱)?$/, "") === brand + capacity));
  const channel = c => c.channel;
  check(same(d.excluded, p.brief.channels.filter(c => c.availability === "unavailable").map(channel)) &&
    new Set(p.channels.map(channel)).size === p.channels.length && (!p.brief.channels.length ||
      same(p.channels.map(channel).sort(), p.brief.channels.map(channel).filter(k => !d.excluded.includes(k)).sort())) &&
    (p.state === "draft") === !!p.pace.length && !!p.pace.length === p.channels.some(c => c.task.status === "trial"));
  verifyBinding(p);
  verifyClaim(p);
  verifyRows(data);
  return true;
}

function present(data, ctx) {
  verify(data, ctx);
  const [core, objective, prepare, ...remaining] = data.report.findings;
  return { subjects: [data.campaign.product.model], primary: [core, prepare, ...remaining], optional: [objective],
    actions: ["建议先核对同款主张、使用前提与渠道许可。", "建议资源变化后重查物料清单和停止条件。"] };
}

export default { match, args, verify, present };
