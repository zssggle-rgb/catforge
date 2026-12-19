---
name: catforge-market-map
description: 用 CatForge MCP 查询一个品类的基础市场、定价期价格带、价值战场、选购问题及授权成员，支持从单款反查和两个战场交叉对照。
---

# 品类市场地图

1. 先确认工具列表有 get_market_map。用 category_code 查目录，必要时先用 query_monitored_products 确认授权品类。按返回的 market_map.markets 选基础市场和战场编码。不要自行划价、改写产品类别或跨市场拼编码。
2. 看细分市场时传 market 全名。看成员时再传 fields 数组，两个战场可用 intersection、union、left_only、right_only。价格带查询同时使用目录里的 channel 和 band 标签。按 next_offset 翻页时沿用原参数及 version。完整型号反查仅传品类、sku、lookup=model，可加渠道。
3. 先给品牌经理讲清授权范围和划分依据，再说明每个战场涉及的选购问题、机型数及交集。目录计数属于整个授权基础市场，选中范围看 matches 和 overlap，本页名单看 members。示例问题仅对应 example_sku。单款只引用该机型在各战场直接关联的问题，不能由战场名倒推出产品功能。
4. 单列仅基础市场、未归属和冲突。缺少关联不能说明产品缺乏某种能力。不得把机型数换算成消费者人数、销量份额或竞争强度。缺少有效分界、同周同渠道正销量与正销额时，不以报价、其他周或其他渠道代替。
5. 展示工具返回的三组追问。继续追问请保持原条件，带回 version 和本页 analysis_id。需要进一步查某款的选购标准与卖点时，用同版 get_sku_profile 的 consumer_demand 和 product_definition。

## 市场容量、增长与份额

1. 容量问题使用同品类、同版本的 `get_market_size`。从地图取得 `market` 和战场编码。看两个战场合计时传 `operation=union`。
2. 先给出本期、对比期、观察渠道及成员覆盖，然后展示销量、销额和构成。增长需带出 `growth.matched_skus` 和两期同样本量额。说份额时交代所选范围和同渠道分母。
3. 按需切换 `dimension` 查看品牌、机型或价带。跨渠道合计需要确认渠道可加。缺数据保留未知，披露未分档、未归属和仅基础市场的覆盖情况。不要以战场容量推断购买动机或产品可获得的销量。

## 单款市场位置

1. 核对完整型号和授权角色后，用 `get_market_map` 的 `view=position`。核对同版销售窗口与渠道，需要与 BA-05 近期结果对照时用四周窗口。
2. 逐渠道先说所属基础市场及战场，再说本款量额、观察份额及名次。用 `places.size.current` 说明本期观察分母，用 `ranked_units_skus` 和 `ranked_revenue_skus` 说明排位覆盖。市场增速按两期完整量额同成员计算。
3. 缺成交或市场归属时保留未知。只在基础市场有依据时照实说明。重叠战场的位置分别解读，勿加总份额。
