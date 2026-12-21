import assert from "node:assert/strict";
import test from "node:test";
import { Clarify } from "./study-kit.mjs";
import study from "./studies/CS-02.mjs";

const ctx = phrase => ({ prompt: "容声505" + phrase, models: ["容声505"] });
const brief = phrase => study.args(ctx(phrase + "，宣传方案怎么做？")).campaign_brief;

test("a locked question can qualify a campaign or script without qualifying the licence", async () => {
  const { plan } = await import("./task.mjs");
  for (const [question, action] of [["CS-02", "宣传方案怎么做"], ["CS-03", "写详情页文案"]]) {
    const ask = clause => plan("甲牌505，" + clause + action +
      "，完成比较，详情页可用，有同款样机和素材许可", assert.fail);
    for (const [clause, code] of [["按Q1，", "Q1"], ["围绕Q12，", "Q12"], ["聚焦ｑ２，", "Q2"], ["按 Q1", "Q1"]]) {
      const task = await ask(clause);
      assert.equal(task.question, question);
      assert.equal(task.args.focus_need, code);
      assert.deepEqual(task.args.campaign_brief.channels[0].resources, ["同款样机", "素材许可"]);
    }
    for (const clause of ["按地区限制", "按授权用途", "按渠道", "围绕门店", "按Q1，按用户", "按Q1，Q2",
      "按Q1商用须另签", "按Q1，按地区限制", "按Q0", "按Q1A"])
      await assert.rejects(ask(clause), Clarify, clause);
  }
});

test("CS-02 routes the original campaign request with no invented operational inputs", async () => {
  const { plan } = await import("./task.mjs");
  const p = "容声505面向小厨房家庭的宣传方案怎么做？";
  for (const prompt of [p, "面对小厨房家庭，BCD-505Q50CZLBD 如何组织一次传播？",
    "容声505想记住卖点，短视频和详情页可用，怎么分工？", "容声505怎么搞一波宣传？",
    "这台容声505做传播方案，物料先做哪些？"]) {
    const task = await plan(prompt, () => { throw Error("unexpected fallback"); });
    assert.equal(task.question, "CS-02");
    assert.equal(task.args.profile_type, "campaign_plan");
  }
  assert.deepEqual(study.args(ctx("面向小厨房家庭的宣传方案怎么做？")), {
    sku: "容声505", lookup: "model", profile_type: "campaign_plan",
    message_focus: { topics: ["小厨房"], audience: null, terms: ["小厨房"] },
    campaign_brief: { goal: null, channels: [] },
  });
  const conditions = study.args(ctx("，问题Q3，面对小厨房、担心串味的家庭，品牌宣传方案怎么做？"));
  assert.equal(conditions.focus_need, "Q3");
  assert.deepEqual(conditions.message_focus.topics, ["小厨房", "串味"]);
  for (const prompt of ["卖点是什么？", "主卖点怎么调？", "主卖点要不要换", "主卖点怎么调整？",
    "帮我写短视频口播", "用宣传方案写一版脚本", "宣传后销量涨了吗？", "调价后怎么样？", "投放后效果如何？"])
    assert.equal(study.match(ctx(prompt)), 0);
});

test("CS-02 separates goal, availability, equipment, permission and business approvals", () => {
  const recall = brief("面向小厨房，记住卖点，短视频和详情页可用");
  assert.equal(recall.goal, "recall");
  assert.deepEqual(recall.channels, [
    { channel: "short_video", availability: "available", resources: [] },
    { channel: "product_page", availability: "available", resources: [] },
  ]);
  const noEquipment = brief("完成比较，有直播间");
  assert.deepEqual(noEquipment.channels, [{ channel: "livestream", availability: "unknown", resources: ["直播间"] }]);
  assert.equal(noEquipment.goal, "comparison");
  const known = brief("仅门店可用，目标是合格咨询，有同款展机和素材许可，产品审核已通过，预算未确认");
  assert.equal(known.goal, "qualified_inquiry");
  assert.deepEqual(known.channels[0].resources, ["同款展机", "素材许可"]);
  assert.deepEqual(known.confirmed, ["review"]);
  assert.deepEqual(brief("门店可用，有展机，素材授权待确认").channels[0].resources, []);
  const withdrawn = brief("门店可用，没有同款展机和素材许可").channels[0];
  assert.deepEqual(withdrawn.resources, []);
  assert.deepEqual(withdrawn.withdrawn, ["同款展机", "素材许可"]);
  assert.deepEqual(brief("不做门店和直播").channels.map(c => c.availability), ["unavailable", "unavailable"]);
  assert.equal(brief("门店可用，预算已确认，预算取消").confirmed, undefined);
  const planned = brief("短视频筹备中，直播不可用，门店待定");
  assert.deepEqual(planned.channels.map(c => c.availability), ["planned", "unavailable", "unknown"]);
  for (const term of ["撤掉展机", "没有展机", "展机已撤下", "展机不可用"]) {
    const store = brief("合格咨询，仅门店，" + term);
    assert.deepEqual(store.channels, [{ channel: "store", availability: "unknown", resources: [], withdrawn: ["同款展机"] }]);
  }
  const all = brief("门店可用，合格咨询，有同款展机和素材许可，已确认预算、档期、产品审核、观察窗、基线及停止阈值");
  assert.deepEqual(all.confirmed, ["budget", "calendar", "review", "measurement"]);
});

test("CS-02 clarifies unsupported scopes, conflicts and ambiguous attribution", () => {
  for (const phrase of ["目标提高销量", "既要记住卖点又要合格咨询", "同款小厨房，保证适配", "只做抖音", "只做门店，直播也可用",
    "短视频和门店可用，有同款样机", "直播可用，直播不可用", "不考虑制冰", "面向露营家庭", "预算两千元，投放10天"])
    assert.throws(() => brief(phrase), Clarify, phrase);
  for (const extra of [{ models: [] }, { models: ["A", "B"] }, { channels: ["专业电商"] }, { dates: ["最近三周"] }])
    assert.throws(() => study.args({ ...ctx("宣传方案"), ...extra }), Clarify);
  assert.throws(() => study.verify({}, { args: {} }));
  assert.throws(() => study.present({}, { args: {} }));
});


test("a channel correction without a repeated name cannot be erased by a later grant", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const signal = new AbortController().signal;
  const unexpected = () => assert.fail("resolve the channel conflict before any model or tool call");
  for (const [ask, medium] of [["XY-505A宣传方案怎么做？门店可用", "门店"],
    ["容声505写短视频脚本，短视频可用", "短视频"], ["甲牌505写短视频脚本", "短视频"]]) {
    for (const status of ["已撤回", "已失效", "已过期", "不可用", "待确认", "还未确认"]) {
      const question = ask + "，" + status + "，" + medium + "可用，目标是完成比较，有同款样机和素材许可";
      await assert.rejects(dispatch(question, signal, { read: unexpected, classify: unexpected, pick: unexpected }),
        e => e instanceof Clarify && e.message.startsWith(medium) && /能否使用/.test(e.message), question);
    }
  }
  assert.equal(brief("门店可用，已撤回，门店不可用").channels[0].availability, "unavailable");
  assert.equal(brief("短视频可用，待确认").channels[0].availability, "unknown");
  assert.deepEqual(brief("短视频可用，已撤回，门店可用，门店可用").channels.map(c => c.availability),
    ["unavailable", "available"]);
});

test("CS-02 reconciles later withdrawals before dispatch, separately from uncertain availability", async () => {
  const { plan } = await import("./task.mjs");
  const request = async text => (await plan("容声505宣传方案怎么做，" + text,
    () => { throw Error("unexpected classifier"); })).args.campaign_brief.channels[0];
  const store = "门店可用，目标是合格咨询，有同款展机和素材许可";
  const positive = await request(store);
  assert.deepEqual(positive.resources, ["同款展机", "素材许可"]);
  for (const phrase of [store + "，但展机已撤走", "门店可用，有同款展机但不可用，有素材许可",
    "门店可用，有同款展机，但已撤下，素材许可已确认", store + "，撤掉展机", store + "，展机已归还",
    store + "，但已撤掉这台展机", store + "，展机已不在了", store + "，展机后来已撤走"]) {
    const row = await request(phrase);
    assert.deepEqual(row, { ...positive, resources: ["素材许可"], withdrawn: ["同款展机"] }, phrase);
  }
  for (const phrase of ["素材许可已失效", "素材授权过期", "许可已被收回", "素材许可不可用"]) {
    const row = await request("短视频可用，有同款样机和素材许可，但" + phrase);
    assert.deepEqual(row.resources, ["同款样机"]);
    assert.deepEqual(row.withdrawn, ["素材许可"]);
  }
  for (const prefix of ["尚未确认可用的门店", "门店是否可用还未确认", "还未确定可用的门店"]) {
    const row = await request(prefix + "，有同款展机和素材许可");
    assert.equal(row.availability, "unknown");
    assert.deepEqual(row.resources, positive.resources);
  }
  assert.deepEqual(await request(store + "，但素材许可待核"), { ...positive, resources: ["同款展机"] });
  for (const s of [store + "，但已撤走", "门店可用，有同款展机和素材许可，短视频可用，有素材许可，素材许可已过期",
    "门店可用，没有展机，后来有同款展机", store + "，但那台已经撤走", store + "，但样机已退还"])
    await assert.rejects(request(s), Clarify);
});


test("CS-02 honours the last qualification or clarifies before the first read", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const prefix = "容声505宣传方案怎么做，门店可用，目标是合格咨询，有同款展机和素材许可";
  const stop = new Error("recorded request");
  async function inspect(suffix) {
    let sent;
    try {
      await dispatch(prefix + suffix, new AbortController().signal, {
        read: (_, args) => { sent = args.campaign_brief; throw stop; },
        pick: () => assert.fail("must not present without an authorized receipt"),
      });
    } catch (error) {
      if (error !== stop) assert.ok(error instanceof Clarify, String(error));
    }
    return sent;
  }
  const positive = await inspect("");
  assert.deepEqual(positive.channels[0].resources, ["同款展机", "素材许可"]);
  for (const status of ["展机已被调走", "展机用不了", "展机目前在外地", "展机等调度", "展机维修中",
    "原来有同款展机", "拿不准同款展机可用"]) {
    const row = (await inspect("，但" + status)).channels[0];
    assert.deepEqual(row.resources, ["素材许可"], status);
  }
  for (const status of ["素材许可待审核", "素材许可需续约", "许可审批中", "素材许可临时冻结", "据说有素材许可"])
    assert.deepEqual((await inspect("，但" + status)).channels[0].resources, ["同款展机"], status);
  for (const status of ["门店已关闭", "门店已经暂停", "门店正在装修", "门店状态另议", "不保证门店可用"])
    assert.equal(await inspect("，但" + status), undefined, status);
  assert.deepEqual((await inspect("，产品审核已通过")).confirmed, ["review"]);
  for (const status of ["现审核未通过", "产品审核另议", "审核结果有问题", "现未通过"])
    assert.equal((await inspect("，产品审核已通过，" + status)).confirmed, undefined, status);
  const fallback = await inspect("，展机已被调走，仍有资料核对表");
  assert.deepEqual(fallback.channels, [{ channel: "store", availability: "available",
    resources: ["素材许可", "资料核对表"], withdrawn: ["同款展机"] }]);
});

test("CS-02 preserves every declared condition across direct and group SKU choices", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const { createHandler } = await import("../feishu-expert/index.mjs");
  const alias = "容声505";
  const options = ["BCD-505A", "BCD-505Q50CZLBD"].map(model => ({
    category_code: "REFRIGERATOR", brand: "容声", model, sku: model, version: "selection",
  }));
  const stop = new Error("checked request");
  for (const type of ["direct", "group"]) {
    for (const phrase of ["门店、短视频和详情页都可用，怎么组织一次传播？",
      "门店可用，目标是合格咨询，有同款展机和素材许可，宣传方案怎么做？",
      "门店可用，目标是合格咨询，有同款展机和素材许可，展机已被调走，宣传方案怎么做？"]) {
      const calls = [];
      const handler = createHandler({ agentId: "expert" }, {
        ask: async (_, prompt, signal, resume) => {
          try {
            return await dispatch(prompt, signal, {
              read: (_, args) => {
                calls.push(args);
                if (calls.length === 2) throw stop;
                return { status: "choose_model", field: "sku", requested: alias, options };
              },
            }, resume);
          } catch (error) {
            if (error !== stop) throw error;
            return { clarification: "止于读取前" };
          }
        },
        send: async () => "om_choice",
      });
      const send = (text, id) => handler({ sendPolicy: "allow", ctx: {
        Provider: "feishu", ChatType: type, SenderId: "test", To: "fixture", SessionKey: "agent:expert:feishu:" + type,
        CommandBody: text, MessageSid: "om_" + id,
      } }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {}, dispatcher: { sendFinalReply() {} } });
      await send(alias + phrase, 1);
      await send("2", 2);
      assert.equal(calls.length, 2);
      const [before, after] = calls;
      assert.ok(before.campaign_brief.channels.every(row => row.availability === "available"));
      assert.equal(before.campaign_brief.channels.length, phrase.includes("详情页") ? 3 : 1);
      assert.deepEqual(after, { ...before, sku: options[1].model, version: options[1].version });
    }
  }
  for (const prefix of ["不保证", "据说", "无法确认", "待核实"])
    assert.notEqual(brief("，" + prefix + "门店可用").channels[0].availability, "available");
});

test("CS-02 keeps declarations and later restrictions after either width of punctuation", async () => {
  const { plan } = await import("./task.mjs");
  for (const model of ["容声505", "容声 BCD-505Q50CZLBD"]) {
    for (const mark of ["？", "?", "！", "!", "，", ",", "。", ".", "；", ";"]) {
      const prompt = model + "面向小厨房家庭的宣传方案怎么做" + mark +
        "门店可用，目标是合格咨询，有同款展机和素材许可" + mark + "产品审核已通过";
      const before = (await plan(prompt)).args.campaign_brief;
      assert.deepEqual(before, { goal: "qualified_inquiry", confirmed: ["review"],
        channels: [{ channel: "store", availability: "available", resources: ["同款展机", "素材许可"] }] });
      const changed = (await plan(prompt + mark + "现审核未通过" + mark + "但展机已被调走")).args.campaign_brief;
      assert.equal(changed.confirmed, undefined);
      assert.deepEqual(changed.channels[0].resources, ["素材许可"]);
      await assert.rejects(plan(prompt + mark + "这两项均不能使用"), Clarify);
    }
  }
});

test("CS-02 cannot use a general licence for restricted footage or demonstrations", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const video = "短视频可用，目标是记住卖点，有同款样机和素材许可";
  const store = "门店可用，目标是合格咨询，有同款展机和素材许可";
  for (const [base, cases] of [
    [video, ["不允许实拍", "实物拍摄暂时不允许", "不能录制样机", "禁止出镜", "拍摄待批", "只准用图片",
      "以上两项均不可再使用", "两者都不能使用", "这些素材都不允许再用", "两项目前都已取消", "全部冻结",
      "之前的两个先等等", "都没批下来", "已无法再用", "目标是记住卖点，前述资源受限", "它们待确认", "有一项过期",
      "两样先放一放", "都已撤走", "以上两项均待审核"]],
    [store, ["只允许用核对表", "不允许现场演示", "展示暂停", "仅限文字说明", "只能用资料稿"]],
  ]) {
    assert.equal(brief(base).channels[0].resources.length, 2);
    for (const phrase of cases) {
      let read = false;
      await assert.rejects(dispatch("容声505宣传方案怎么做，" + base + "，但" + phrase,
        new AbortController().signal, { read: () => { read = true; } }), Clarify);
      assert.equal(read, false);
    }
  }
});

test("CS-02 stops before a licence restricted by use, channel or recipient can become a general grant", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const signal = new AbortController().signal;
  const unexpected = () => assert.fail("restricted materials must be clarified before a read or model call");
  const ops = { read: unexpected, classify: unexpected, pick: unexpected };
  const campaign = "甲牌505宣传方案怎么做？";
  const video = "短视频可用，有同款样机和素材许可";
  const store = "门店可用，有同款展机和素材许可";
  for (const [base, restrictions] of [
    [video, ["仅限内部", "只用于培训", "只允许在南京使用", "素材许可仅用于门店", "仅线下", "只对门店开放",
      "不可商用", "授权只给经销商", "不允许公开", "使用范围待确认", "禁止发布", "限于试用",
      "素材限门店使用", "限经销商使用", "授权不含广告", "未获使用许可", "不能用于广告", "禁止在电商使用"]],
    [store, ["仅供经销商培训", "仅限某渠道", "仅限新品", "只做线上", "仅限内审", "内部专用",
      "不得外发", "仅限本店使用", "不能对外投放", "用途受限", "非商用", "只能内部看",
      "许可未获批准", "不得转发", "禁止转授权", "使用需另行授权", "素材受限"]],
  ]) {
    for (const phrase of restrictions) {
      for (const question of [phrase + "，" + base, base + "。但" + phrase, base + "，" + phrase + "，产品审核已通过"]) {
        await assert.rejects(dispatch(campaign + question, signal, ops),
          error => error instanceof Clarify && /使用|发布/.test(error.message), question);
      }
    }
  }
  const normal = brief("仅门店可用，有同款展机和素材许可");
  assert.deepEqual(brief("仅限门店可用，有同款展机和素材许可"), normal);
  assert.deepEqual(brief("只做门店，有同款展机和素材许可").channels[0].resources, normal.channels[0].resources);
  assert.deepEqual(brief("只讲小厨房，" + store), normal);
  assert.deepEqual(brief("宣传方案只做门店").channels.map(row => row.channel), ["store"]);
  assert.equal(brief("只要顾客记住卖点").goal, "recall");
  assert.deepEqual(brief("厨房空间有限，" + store), normal);
  assert.deepEqual(brief("短视频可用，只有同款样机").channels[0].resources, ["同款样机"]);
  const expired = brief(video + "，素材使用权已过期").channels[0];
  assert.deepEqual(expired.resources, ["同款样机"]);
  assert.deepEqual(expired.withdrawn, ["素材许可"]);
});

test("neither campaign nor script can treat conditional publication as general approval", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const signal = new AbortController().signal;
  const unexpected = () => assert.fail("no tool or model before clarification");
  const general = "短视频可用，有同款样机和素材许可，目标是合格咨询";
  for (const request of ["宣传方案怎么做", "帮我写短视频口播"]) {
    for (const restriction of ["对外发布须另行审批", "公开发布需要重新获批", "转发需再授权", "需单独取得投放许可",
      "素材授权不包括短视频", "许可不覆盖线上", "版权不涵盖线上", "未包含投流授权", "素材授权排除了直播",
      "禁止投放广告", "不得投放广告", "使用前要征得同意", "视频投放另审", "外发要另获批准", "需另行审批"]) {
      for (const parts of [restriction + "，" + general, general + "，但" + restriction]) {
        const q = "甲牌505" + request + "？" + parts;
        await assert.rejects(dispatch(q, signal, { read: unexpected, pick: unexpected, classify: unexpected }),
          e => e instanceof Clarify && /使用|发布|许可/.test(e.message), q);
      }
    }
  }
  const scope = brief(general + "，产品审核已通过，不投放门店");
  assert.deepEqual(scope.confirmed, ["review"]);
  assert.deepEqual(scope.channels.map(row => row.availability), ["available", "unavailable"]);
});

test("rights, duration and intended recipients are never campaign channels or unrestricted licences", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const signal = new AbortController().signal;
  const unexpected = () => assert.fail("clarify the licence before any read");
  const general = "短视频可用，有同款样机和素材许可，目标是合格咨询";
  for (const ask of ["宣传方案怎么做", "帮我写短视频口播"]) {
    for (const clause of ["素材许可是门店培训用的", "版权方拒绝授权", "没有获得素材授权",
      "素材授权有效期已过", "外发权仍归版权方", "素材用于展会", "投放权被回收", "模板用于渠道培训",
      "图片权利归他方", "使用期已结束", "授权合同尚未签署", "样片供店员学习", "权利人拒签",
      "非我方所有", "素材许可和版权方尚有争议", "有素材许可和授权", "商用权待核",
      "这些图供门店参考", "素材是给经销商看的", "外发要签协议", "投放需协商", "原素材归客户",
      "要先补签合同", "上架需甲方书面同意", "本次不包括现场口播"]) {
      for (const text of [clause + "，" + general, general + "，但" + clause]) {
        const q = "甲牌505" + ask + "？" + text;
        await assert.rejects(dispatch(q, signal, {read: unexpected, classify: unexpected, pick: unexpected}), Clarify, q);
      }
    }
  }
  for (const status of ["素材许可待确认", "素材许可需续约", "据说有素材许可", "许可审批中"]) {
    assert.throws(() => brief("短视频可用，" + status + "，有同款样机和素材许可"), Clarify);
    assert.deepEqual(brief(general + "，" + status).channels[0].resources, ["同款样机"]);
  }
  assert.deepEqual(brief("短视频可用，同款样机可用，素材许可过期").channels[0],
    {channel: "short_video", availability: "available", resources: ["同款样机"], withdrawn: ["素材许可"]});
  assert.deepEqual(brief("门店可用，门店有同款展机和素材许可，短视频可用，短视频有素材使用权").channels
    .map(row => row.resources), [["同款展机", "素材许可"], ["素材许可"]]);
});

test("a ban on using material on a channel survives an earlier or later general permission", async () => {
  const { dispatch } = await import("./dispatch.mjs");
  const signal = new AbortController().signal;
  const stop = () => assert.fail("read or agent call before clarifying media rights");
  for (const medium of ["短视频", "门店", "直播", "详情页"]) {
    const base = medium + "可用，有同款样机和素材许可，目标是合格咨询";
    for (const request of ["甲牌505宣传方案怎么做？", "甲牌 BCD-505Z(E)帮我写" + medium + "口播？"]) {
      for (const phrase of ["禁止在" + medium + "使用素材", "素材不得在" + medium + "使用",
        "不允许在" + medium + "使用素材", "不能在" + medium + "用这份素材", "禁止在" + medium + "中用该素材",
        "素材不可上网", "严禁在网上使用", "视频投放权未获批", "物料不得在" + medium + "播放",
        "不允许向" + medium + "投放", "禁止将这份内容放到" + medium, "不准上" + medium,
        "没有在" + medium + "使用素材的授权", "禁用此素材", "不让投" + medium]) {
        for (const body of [phrase + "，" + base, base + "，但" + phrase]) {
          await assert.rejects(dispatch(request + body, signal, { read: stop, classify: stop, pick: stop }),
            e => e instanceof Clarify && /使用|发布|许可/.test(e.message), request + body);
        }
      }
    }
  }
  const row = "短视频可用，有同款样机和素材许可";
  for (const body of ["不投放门店，" + row, row + "，不投放门店"]) {
    const { channels } = brief(body);
    assert.equal(channels.find(c => c.channel === "store").availability, "unavailable");
    assert.deepEqual(channels.find(c => c.channel === "short_video").resources, ["同款样机", "素材许可"]);
  }
  assert.deepEqual(brief(row + "，不能使用同款样机").channels[0].resources, ["素材许可"]);
});
