import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import study from "./studies/PR-01.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const original = "容声冰箱反复提供的核心产品价值是什么？";
const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const base = { category_code: "REFRIGERATOR", brand: "容声", view: "solutions", limit: 15 };
const ctx = prompt => ({ prompt, category: "REFRIGERATOR", models: [], channels: [], dates: [] });

test("brand extraction preserves the spelling and rejects role, subset, price and region qualifiers", () => {
  for (const category of ["冰箱", "洗衣机", "空调"]) for (const brand of ["上菱", "美的", "TCL"]) {
    for (const topic of ["一直在讲什么价值", "主打哪些产品价值", "有哪些价值是多款重复的", "反复提供的核心产品价值是什么"]) {
      const prompt = brand + category + topic;
      assert.equal(study.args(ctx(prompt)).brand, brand);
      for (const prefix of ["我方", "部分", "3000元以下", "广东", "自家", "仅看", "线下", "除去", "高价",
        "上海市", "华东", "广东省", "京东", "旗舰店", "三门", "平台电商", "仅查", "高端", "最近两周"]) {
        assert.throws(() => study.args(ctx(prefix + prompt)), Clarify, prefix + prompt);
        assert.throws(() => study.args(ctx(category + prefix + brand + topic)), Clarify, category + prefix + brand + topic);
      }
    }
  }
  for (const word of ["到底", "目前", "主要", "现在", "一般", "通常", "究竟", "都在", "各自"]) {
    const prompt = "冰箱" + word + "主打哪些产品价值";
    assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
  }
});

test("a restriction beside a brand is not part of its name and may not widen to the category", async () => {
  const qualifiers = ["今年以来", "上个月", "东北", "西南", "对开门", "直营店的", "在售的", "除开", "只要", "仅考虑",
    "上季度", "前两个月", "近半年", "年初至今", "去年同期", "北方", "西北", "华中", "十字门", "法式多门",
    "线上直营", "自营店", "旗舰款", "不考虑", "不包括", "仅挑", "只选", "去掉", "剩下的", "只要高端"];
  for (const name of ["美的", "西门子", "容声", "上菱"]) {
    const prompt = name + "冰箱反复提供的核心产品价值编码 VH-1";
    assert.deepEqual((await route(prompt)).args, { ...base, brand: name, value_code: "VH-1" });
    for (const qualifier of qualifiers) {
      for (const question of [qualifier + name + "冰箱主打哪些产品价值", "冰箱" + qualifier + name + "一直在讲什么价值",
        name + qualifier + "冰箱有哪些价值是多款重复的"]) {
        assert.throws(() => study.args(ctx(question)), Clarify, question);
        await assert.rejects(dispatch(question, new AbortController().signal, {
          classify: () => assert.fail("classification"), read: () => assert.fail("read"), pick: () => assert.fail("pick"),
        }), Clarify, question);
      }
    }
  }
});

test("item references qualify the subject, while repetition after the brand is an analysis goal", async () => {
  const subjects = ["这台", "我的这台", "这两款", "我的", "自有", "自己的", "同门", "本公司的", "我买的",
    "我用的", "我的那款", "一台", "单台", "一款", "那几款", "上述两款", "这3台", "那一款", "第2款",
    "这两个型号", "那种", "我司的", "他们的", "自用", "咱们家", "本公司", "同品牌款", "其中一款"];
  for (const name of ["美的", "上菱", "容声"]) {
    const tail = "冰箱有哪些价值是多款重复的";
    assert.equal(study.args(ctx(name + tail)).brand, name);
    for (const subject of subjects) {
      for (const prompt of [subject + name + tail, "冰箱" + subject + name + "主打哪些产品价值"]) {
        assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
        await assert.rejects(dispatch(prompt, new AbortController().signal, {
          classify: () => assert.fail(prompt), read: () => assert.fail(prompt), pick: () => assert.fail(prompt),
        }), Clarify, prompt);
      }
    }
  }
});

test("channel and category scopes are not brands, including after a layout clarification", async () => {
  const installed = existsSync(new URL("./studies/PR-04.mjs", import.meta.url));
  const gap = "有哪些价值需求我们没有合适的产品覆盖？";
  for (const [name, category] of [["冰箱", "REFRIGERATOR"], ["空调", "AC"], ["洗衣机", "WASHER"]]) {
    const question = name + gap;
    assert.equal(study.match(ctx(question)), 0);
    if (installed) await assert.rejects(route(question), err =>
      err.question === "PR-04" && /渠道/u.test(err.message), question);
    for (const channel of ["专业电商", "平台电商"]) {
      for (const prefix of [channel + name, channel + "，" + name, name + channel, name + "，" + channel + "，"]) {
        for (const topic of [gap, "我方有哪些价值需求没有产品接得住？", "哪些价值需求是我们还没覆盖到的？",
          "我方哪些价值还没有产品覆盖？", "有哪些产品价值？"]) {
          assert.equal(study.match(ctx(prefix + topic)), 0, prefix + topic);
        }
        if (installed) {
          const task = await route(prefix + gap);
          assert.equal(task.question, "PR-04");
          assert.deepEqual(task.args, { category_code: category, view: "layout", layout_insights: true,
            channel, section: "coverage" });
        }
      }
    }
    for (const scope of ["全部授权范围", "整个品类", "只看专业电商"]) {
      assert.equal(study.match(ctx(scope + name + "有哪些产品价值")), 0);
    }
    assert.deepEqual((await route(name + "，美的反复提供哪些核心产品价值")).args,
      { ...base, brand: "美的", category_code: category });
  }
});

test("PR-01 binds one registered brand and category, preserving repetition and series questions", async () => {
  for (const prompt of [original, "冰箱，容声的品牌产品价值画像", "容声冰箱有哪些核心价值？", "容声品牌的冰箱反复提供哪些价值",
    "容声冰箱哪些系列、技术和产品支撑这些核心价值？", "容声冰箱的核心价值，哪些只靠一款支撑？",
    "容声冰箱，去掉任意一款后，核心产品价值还成立吗？", "容声冰箱反复提供的核心产品价值，对应哪些技术方案？",
    "容声冰箱持续为消费者提供哪几类价值？分别由哪些系列、技术和产品支撑？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "PR-01", prompt);
    assert.equal(task.tool, "get_product_value_map");
    assert.deepEqual(task.args, base);
  }
  assert.deepEqual((await route("美的冰箱反复提供的核心产品价值是什么")).args, { ...base, brand: "美的" });
  assert.deepEqual((await route("海尔洗衣机反复提供的核心产品价值是什么")).args,
    { ...base, brand: "海尔", category_code: "WASHER" });
});

test("a verified value code is distinct from a product or solution title", async () => {
  const t = await route("容声冰箱核心产品价值编码 Value_1 的支撑机型");
  assert.deepEqual(t.args, { ...base, value_code: "Value_1", view: "members" });
  for (const prompt of ["容声冰箱一直在讲什么价值", "容声冰箱主打哪些产品价值", "容声冰箱有哪些价值是多款重复的"]) {
    assert.equal(study.match(ctx(prompt)), 2);
    assert.deepEqual(study.args(ctx(prompt)), base);
  }
  for (const prompt of ["这个品牌冰箱一直在讲什么价值", "容声冰箱主打的核心价值“节能”",
    "容声冰箱品牌产品价值编码 C1 和价值编码 C2", "容声冰箱核心价值使用零度保鲜技术吗"]) {
    assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
  }
});

test("no broadening on missing brands, brand pairs, channels, time, model or subgroup", async () => {
  for (const prompt of ["冰箱品牌产品价值画像", "冰箱的核心产品价值有哪些？", "冰箱哪几款核心产品价值反复出现",
    "容声和海尔冰箱核心产品价值是什么", "容声多门冰箱反复提供的核心产品价值",
    "容声冰箱平台电商反复提供的核心产品价值", "容声冰箱最近四周反复提供的核心产品价值",
    "容声冰箱核心产品价值，仅限甲系列", "容声冰箱核心产品价值只看500升", "容声冰箱和洗衣机反复提供的核心产品价值"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      classify: () => assert.fail("unexpected classifier"), read: () => assert.fail("unexpected read"),
      pick: () => assert.fail("unexpected picker"),
    }), Clarify, prompt);
  }
});

test("separate full map, individual model, perception, positioning, and same-tier comparison", () => {
  for (const prompt of ["冰箱产品价值地图", "冰箱各个产品价值覆盖的生意有多大", "冰箱有哪些产品价值",
    "容声冰箱的产品价值比海尔更强吗", "容声冰箱品牌认知是什么", "容声品牌定位和布局",
    "容声冰箱的核心价值有什么短板", "顾客怎样评价容声冰箱的产品价值", "容声冰箱主要服务谁",
    "容声冰箱品牌价值估值", "冰箱市场为「核心产品价值」的成交规模", "冰箱价值「多款共同价值」有哪些方案"]) {
    assert.equal(study.match(ctx(prompt)), 0, prompt);
  }
  assert.equal(study.match({ ...ctx("BCD-500冰箱的核心产品价值"), models: ["BCD-500"] }), 0);
});
