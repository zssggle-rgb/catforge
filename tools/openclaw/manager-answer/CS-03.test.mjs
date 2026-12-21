import assert from "node:assert/strict";
import test from "node:test";
import study from "./studies/CS-03.mjs";
const { plan, Clarify } = await import("./task.mjs");
const { continueWith, dispatch } = await import("./dispatch.mjs");

const ask = prompt => plan(prompt, () => { throw Error("unexpected classifier"); });
const script = "给容声505写一份面向小厨房家庭的短视频脚本。";
const signal = new AbortController().signal;

test("CS-03 uses the campaign restrictions even when a general grant follows the restriction", async () => {
  const unexpected = () => assert.fail("unexpected read or model call");
  for (const phrase of ["不得外发", "禁止发布", "不可商用", "不能对外投放"]) {
    const q = "甲牌505，" + phrase + "，短视频可用，有同款样机和素材许可，写短视频脚本";
    await assert.rejects(dispatch(q, signal, { read: unexpected, pick: unexpected, classify: unexpected }),
      error => error instanceof Clarify && /使用|发布|许可/.test(error.message), q);
  }
  for (const [q, channel] of [["只做门店导购脚本", "store"], ["只写短视频脚本", "short_video"],
    ["只选直播脚本", "livestream"], ["只做商品详情页讲解稿", "product_page"]]) {
    assert.equal((await ask("甲牌505，" + q)).args.script_brief.channel, channel);
  }
});

test("CS-03 routes the original request and records unknown resources without manufacturing a goal", async () => {
  const t = await ask(script);
  assert.equal(t.question, "CS-03");
  assert.deepEqual(t.args, {
    sku: "容声505", lookup: "model", profile_type: "content_script",
    message_focus: { terms: ["小厨房"], topics: ["小厨房"], audience: null },
    campaign_brief: { goal: null, channels: [{channel:"short_video", availability:"unknown", resources:[]}] },
    script_brief: { channel:"short_video", audience:null, scene:null },
  });
  assert.equal((await ask(script + "希望看完会量柜位")).args.campaign_brief.goal, "comparison");
  assert.equal((await ask(script + "让人学会比较")).args.campaign_brief.goal, "comparison");
  const assigned = await ask("容声505，按Q1给客群A2，场景U1写详情页文案");
  assert.equal(assigned.args.focus_need, "Q1");
  assert.deepEqual(assigned.args.script_brief, {channel:"product_page", audience:"A2", scene:"U1"});
  for (const [phrase, channel] of [["门店导购怎么讲", "store"], ["写个给小厨房家庭的详情页", "product_page"],
    ["怎么拍短视频", "short_video"], ["写一段直播讲解稿", "livestream"], ["帮我出个分镜", "short_video"],
    ["写一份导购话术", "store"], ["给租房家庭写一份直播口播", "livestream"]]) {
    const task = await ask("容声505，" + phrase);
    assert.equal(task.question, "CS-03");
    assert.equal(task.args.script_brief.channel, channel);
    if (phrase.includes("租房")) assert.equal(task.args.message_focus.audience, "租房");
  }
  assert.equal((await ask("容声505主卖点怎么调？")).question, "CS-01");
  assert.equal((await ask("容声505短视频宣传方案怎么做？")).question, "CS-02");
  assert.equal((await ask("专业电商，跟美菱502比，容声505下一代怎么改？")).question, "PI-02");
  for (const prompt of ["主卖点是什么", "主卖点怎么调整", "短视频主卖点怎么讲", "短视频投放后效果如何",
    "怎么宣传", "宣传方案怎么做", "短视频和门店怎么配合", "怎么选", "下一代改款方案"])
    assert.equal(study.match({prompt, models:["容声505"]}), 0, prompt);
  assert.throws(() => study.verify({}, {args:{}}));
});

test("CS-03 rejects conflicting scope and permission before calling the tool", async () => {
  const unsupported = ["写宣传册文案","写夜班护士专用的家庭短视频脚本","写给夜班护士的短视频脚本",
    "按A2和U1写直播口播","写短视频和门店的脚本","做一份内容脚本","写一份短视频脚本，保证能装下",
    "写一份短视频脚本，目标是提高销量","写一份短视频脚本，想记住卖点也要完成比较",
    "写Q1和Q2的门店话术","短视频脚本，短视频可用，有同款样机和素材许可，但不允许实拍",
    "短视频脚本，短视频可用，有同款样机和素材许可，后来两者都不能使用",
    "短视频脚本，完成比较，短视频可用，有同款样机和素材许可，但素材只能内部看",
    "短视频脚本，完成比较，短视频可用，有同款样机和素材许可，但用途只限培训",
    "门店讲解稿，门店可用，有同款展机和素材许可，完成比较，后续仅供内部使用",
    "直播脚本，直播可用，有直播间和主播，有同款样机和素材许可，记住卖点，试用效果演示给大家看",
    "短视频脚本，记住卖点，短视频可用，有同款样机和素材许可，实拍装入效果",
    "请写短视频脚本，机身宽不超过600毫米","专业电商写短视频脚本","写一份短视频脚本，按最近四周销量",
    "写一份短视频脚本，针对小厨房或大厨房"];
  for (const suffix of unsupported)
    await assert.rejects(dispatch("容声505，" + suffix, signal, {read: () => assert.fail(suffix)}), Clarify, suffix);
});

test("CS-03 never treats a restricted licence or a request to film results as ordinary consent", async () => {
  for (const [channel, assets] of [["短视频","同款样机"], ["门店","同款展机"],
    ["直播","同款样机、直播间和主播"], ["详情页","页面位"]]) {
    const base = "容声505，写" + channel + "脚本，完成比较，" + channel + "可用，有" + assets + "和素材许可";
    const [declared] = (await ask(base)).args.campaign_brief.channels;
    assert.equal(declared.availability, "available");
    assert.ok(declared.resources.includes("素材许可"));
    for (const tail of ["素材只允许内部审核","仅用于内部评审","仅供本店使用","拍开门效果",
      "素材仅门店使用","只准给员工看","此素材专供经销商","本店专用","限在本周培训","使用范围是预审",
      "开门效果帮我拍进去","拍一下开门","用一镜展示能取出抽屉","拍实物演示不串味","想看除味实验"]) {
      const text = base + "，" + tail;
      await assert.rejects(dispatch(text, signal, {read: () => assert.fail(text)}),
        error => error instanceof Clarify && error.question === "CS-03", text);
    }
  }
  assert.equal((await ask("容声505，只做短视频，写个脚本")).args.script_brief.channel, "short_video");
  assert.equal((await ask("容声505，短视频脚本，只看Q1")).args.focus_need, "Q1");
  assert.deepEqual((await ask("容声505，短视频脚本，只讲串味")).args.message_focus.topics, ["串味"]);
  assert.deepEqual((await ask("容声505，短视频脚本，厨房空间有限")).args.message_focus.topics, ["小厨房"]);
  const one = await ask("容声505，短视频脚本，只有同款样机");
  assert.deepEqual(one.args.campaign_brief.channels[0].resources, ["同款样机"]);
});

test("CS-03 preserves the same media, asset state, focus and topic after model selection", async () => {
  const options = ["A","B"].map(s => ({sku: s, model: "BCD-505" + s, brand:"容声", version:"v1", category_code:"REFRIGERATOR"}));
  const sample = "短视频可用，有同款样机和素材许可";
  for (const [condition, usable, withdrawn] of [
    [sample, ["同款样机","素材许可"], []],
    [sample + "，样机已撤走", ["素材许可"], ["同款样机"]],
    [sample + "，素材许可已过期", ["同款样机"], ["素材许可"]],
    [sample + "，但样机待确认", ["素材许可"], []],
    ["短视频可用，没有素材许可", [], ["素材许可"]],
    ["短视频可用，有同款样机和素材许可，但样机被调走，仍有资料核对表", ["素材许可","资料核对表"], ["同款样机"]],
  ]) {
    const prompt = script + "Q1，学会比较，" + condition;
    const before = await ask(prompt);
    const [media] = before.args.campaign_brief.channels;
    assert.deepEqual(media.resources, usable, prompt);
    assert.deepEqual(media.withdrawn ?? [], withdrawn, prompt);
    const selected = await dispatch(prompt, signal, {read:()=>({status:"choose_model", field:"sku", options})});
    const next = prompt.replace(selected.requested, selected.models[1]);
    const binding = continueWith(selected, selected.models[1]);
    const after = await plan(next, undefined, binding);
    assert.deepEqual(after.args, {...before.args, sku:"BCD-505B", version:"v1"});
    assert.equal(after.study.picks[0].sku,"B");
    await assert.rejects(plan(next.replace("学会比较","记住卖点"), undefined, binding), Clarify);
  }
});
