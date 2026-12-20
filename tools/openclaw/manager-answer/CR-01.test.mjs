import test from "node:test";
import assert from "node:assert/strict";
import adapter from "./studies/CR-01.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const route = prompt => plan(prompt, () => assert.fail(prompt));
const original = "美菱冰箱在哪些价带和战场重点布局？";
const args = { category_code: "REFRIGERATOR", view: "competitor_profile", brand: "美菱", weeks: 1 };

test("CR-01 binds brand, observation window and exact market without guessing a price tier", async () => {
  const ctx = { prompt: "美菱冰箱产品布局如何", category: "REFRIGERATOR", models: [] };
  assert.equal(adapter.match(ctx), 2);
  assert.deepEqual(adapter.args(ctx), args);
  for (const prompt of [original, "美菱冰箱主要铺在哪一档？", "冰箱，美菱主要在哪些价格带布局？",
    "美菱冰箱去掉主力款后，价带和战场布局还成立吗？", "竞争品牌美菱冰箱争取哪些人群、主打哪些价值？重点放在哪些系列和价格带？"]) {
    const result = await route(prompt);
    assert.equal(result.question, "CR-01", prompt);
    assert.equal(result.tool, "get_market_size");
    assert.deepEqual(result.args, args);
  }
  assert.deepEqual((await route("美的洗衣机主要铺在哪些价位")).args, { ...args, category_code: "WASHER", brand: "美的" });
  assert.deepEqual((await route("上菱空调价带布局和主打价值")).args, { ...args, category_code: "AC", brand: "上菱" });
  assert.deepEqual((await route("美菱多门冰箱在平台电商最近四周重点布局哪些战场")).args,
    { ...args, weeks: 4, channel: "平台电商", market: "多门冰箱" });
  for (const market of ["多门冰箱", "单门与两门冰箱", "对开门冰箱", "三门冰箱"]) {
    for (const name of [market, market + "市场", "市场「" + market + "」"]) {
      const result = await route("美菱冰箱在" + name + "的价带布局如何？");
      assert.deepEqual(result.args, { ...args, market });
    }
  }
  assert.deepEqual((await route("专业电商，美菱冰箱市场为「厨房」，截至26W02，价带布局如何？")).args,
    { ...args, market: "厨房", week: "26W02", channel: "专业电商" });
  assert.deepEqual((await route("截至26W02，最近三周，平台电商的上菱冰箱在多门冰箱市场的价带布局如何？")).args,
    { ...args, brand: "上菱", weeks: 3, market: "多门冰箱", week: "26W02", channel: "平台电商" });
});

test("ambiguous brand, extra restrictions or unsupported fields stop before any read", async () => {
  for (const prefix of ["今年以来", "自营店", "东北", "西南", "部分", "在售的", "这两款", "仅考虑", "我的那台", "两款", "同门"]) {
    assert.throws(() => adapter.args({prompt: prefix + original, models: [], category: "REFRIGERATOR"}), Clarify);
  }
  for (const prompt of ["对手主要铺在哪一档", "冰箱在哪些价带和战场重点布局", "美菱和容声冰箱在哪些价带布局",
    "美菱冰箱重点布局哪些价位，只看高端", "美菱冰箱重点布局哪些战场，限 M4-01", "广东美菱冰箱重点布局哪些战场",
    "美菱冰箱最近十四周重点布局哪些价位", "美菱冰箱26W55的战场布局", "美菱冰箱专业电商和平台电商的价带布局",
    "美菱冰箱在多门冰箱和三门冰箱的价带布局", "美菱洗衣机在多门冰箱市场的价带布局",
    "美菱冰箱市场「甲」市场「乙」的战场布局", "美菱冰箱和洗衣机的价带布局", "美菱冰箱价位布局只算3000元以下"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      classify: () => assert.fail(prompt), read: () => assert.fail(prompt), pick: () => assert.fail(prompt),
    }), Clarify, prompt);
  }
});

test("scope qualifiers cannot become a competitor lookup or be dropped", async () => {
  for (const prefix of ["昨天", "限于", "均价", "一级能效", "国补", "江浙沪", "海南", "陕西", "进口", "中档",
    "今天", "排除", "限量", "热销", "促销", "南京", "湖北", "东北地区", "3000元以下", "大容量"]) {
    for (const brand of ["上菱", "美的", "TCL"]) {
      const prompt = prefix + brand + "冰箱重点布局哪些价位";
      await assert.rejects(dispatch(prompt, new AbortController().signal, {
        classify: () => assert.fail(prompt), read: () => assert.fail(prompt), pick: () => assert.fail(prompt),
      }), Clarify, prompt);
    }
  }
});

test("a festival or demonstrative next to a brand cannot default to the last week", async () => {
  const ctx = { category: "REFRIGERATOR", models: [] };
  for (const label of ["双十一", "双11期间", "双十二", "双１２", "618", "春节前", "国庆", "活动期间", "大促", "节后", "本台", "本机"]) {
    for (const subject of [label + "美菱", "美菱" + label, "美的" + label]) {
      for (const topic of ["产品布局如何", "主要铺在哪个价位，哪些战场"]) {
        const prompt = subject + "冰箱" + topic;
        assert.throws(() => adapter.args({ ...ctx, prompt }), /品牌.*业务周/u, prompt);
        await assert.rejects(dispatch(prompt, new AbortController().signal, {
          classify: () => assert.fail(prompt), read: () => assert.fail(prompt), pick: () => assert.fail(prompt),
        }), Clarify, prompt);
      }
    }
  }
  for (const prompt of ["美菱最近四周冰箱产品布局如何", "冰箱，美菱最近四周的产品布局如何"]) {
    assert.deepEqual(adapter.args({ ...ctx, prompt }), { ...args, weeks: 4 });
  }
  assert.deepEqual(adapter.args({ ...ctx, prompt: "美菱冰箱在市场为「活动期间」的价带布局如何" }),
    { ...args, market: "活动期间" });
  assert.deepEqual(adapter.args({ ...ctx, prompt: "美菱冰箱的价带布局，哪些同款证据支撑？" }), args);
  assert.throws(() => adapter.args({ ...ctx, prompt: "同款美菱冰箱的价带布局" }), Clarify);
});

test("CR-01 leaves layout qualifiers and channel clarification with PR-04", async () => {
  for (const prefix of ["想知道", "展示", "列出", "梳理", "对照", "告诉我", "本期", "同档", "参考款", "同价位",
    "档位", "不同", "成交记录", "我方", "分析下", "能不能"]) {
    const prompt = prefix + "冰箱产品布局如何";
    assert.equal(adapter.match({ prompt, models: [] }), 0, prompt);
    await assert.rejects(route(prompt), e => e.question === "PR-04" && e.missing?.values?.length === 2, prompt);
    for (const channel of ["专业电商", "平台电商"]) {
      const result = await route(channel + "，" + prompt);
      assert.equal(result.question, "PR-04", prompt);
      assert.equal(result.args.channel, channel);
    }
  }
  for (const prefix of ["美菱或容声", "美菱以及容声", "容声等", "高价位", "行业", "公司", "大盘", "中端", "本家"]) {
    for (const prompt of [prefix + "冰箱产品布局如何", "冰箱，" + prefix + "的产品布局如何"]) {
      const ctx = { prompt, category: "REFRIGERATOR", models: [] };
      assert.equal(adapter.match(ctx), 0, prompt);
      assert.throws(() => adapter.args(ctx), Clarify);
    }
  }
});

test("leave adjacent and quoted questions with their studies", () => {
  for (const channel of ["专业电商", "平台电商", ""]) {
    for (const brand of ["美的", "上菱", "TCL", "能率"]) for (const prefix of [brand + "冰箱", "冰箱，" + brand + "的"]) {
      for (const header of [channel, "想知道" + (channel ? channel + "的" : "")]) {
        const prompt = header + prefix + "产品布局如何";
        const ctx = { prompt, models: [], category: "REFRIGERATOR", channel, channels: channel ? [channel] : [] };
        assert.equal(adapter.match(ctx), 2, prompt);
        assert.deepEqual(adapter.args(ctx), { ...args, brand, ...(channel && { channel }) });
      }
    }
    for (const prompt of ["冰箱产品布局如何", "冰箱的产品布局怎么样", "冰箱我方产品布局如何", "冰箱自己的产品布局如何",
      "多门冰箱产品布局如何", "冰箱市场为「战场产品布局」的机型", "冰箱有哪些战场"]) {
      assert.equal(adapter.match({ prompt: channel + prompt, models: [] }), 0, prompt);
    }
  }
  for (const prompt of ["美菱冰箱份额第一吗", "美菱冰箱近期上新与价位布局变化", "美菱冰箱主要服务谁",
    "美菱冰箱反复提供的核心产品价值", "美菱冰箱哪个战场有优势", "全品类冰箱战场竞争强度",
    "冰箱市场为「对手的价带布局」的份额", "哪些价值需求我方没有覆盖", "竞争对手近期策略变化",
    "美菱冰箱价格体系有没有倒挂", "美的空调调价后的价带布局", "我品最近哪些价位布局重叠"]) {
    assert.equal(adapter.match({ prompt, models: [] }), 0, prompt);
  }
  for (const model of ["X1", "BCD-618", "美菱618L"]) {
    assert.equal(adapter.match({ prompt: model + original, models: [model] }), 0);
  }
  assert.throws(() => adapter.verify({ question_id: "CR-02" }, { args }));
});
