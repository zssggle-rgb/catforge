import { categories } from "./study.mjs";
import { Clarify, modelSpans, modelText } from "./study-kit.mjs";

const norm = value => value.normalize("NFKC").toUpperCase();
const messages = {
  unknown: "有机型未能按完整名称确认，请核对原型号和后缀。其他机型不会代替它。",
  ambiguous: "该型号对应多款授权产品，请在型号前补充品牌或品类。",
  conflict: "所指机型、品牌、品类或经营角色不一致，请核对比较对象。",
  changed: "产品目录版本已变化，请按当前产品重新查询。",
};

function stop(reason) {
  throw Object.assign(new Clarify(messages[reason]), {identity: reason});
}

function occurrences(text, rows) {
  const positions = new Map();
  for (const row of rows) {
    if (![row.model,row.sku,row.version,row.category_code].every(v => typeof v === "string" && v.trim()) ||
        !["own","competitor"].includes(row.role)) throw Error("invalid identity receipt");
    const value = norm(row.model);
    for (let index = text.indexOf(value); index >= 0; index = text.indexOf(value, index + value.length)) {
      const end = index + value.length;
      const tail = text.slice(end);
      if (/[A-Z0-9_+./@-]$/u.test(text.slice(0,index)) ||
          (/^[A-Z0-9_+./@-]/u.test(tail) && !/^[+-]\d+(?:\.\d+)?\s*%/u.test(tail))) continue;
      const prior = positions.get(index);
      if (!prior || end > prior.end) positions.set(index,{index,end,rows:[row]});
      else if (end === prior.end) prior.rows.push(row);
    }
  }
  const hits = [];
  for (const hit of [...positions.values()].sort((a,b) => a.index - b.index)) {
    if (hit.index >= (hits.at(-1)?.end ?? 0)) hits.push(hit);
    else if (hit.end > hits.at(-1).end) stop("ambiguous");
  }
  return hits;
}

// Resolve full literals before a number can be interpreted as a capacity.
// Short brand/capacity requests still go through the existing selection flow.
export async function confirmSubjects(prompt, lookup) {
  if (typeof prompt !== "string" || !prompt.trim() || prompt.length > 1800) throw new Clarify();
  const text = norm(prompt);
  if (!/[A-Z]/u.test(text) || !/\d/u.test(text)) return [];
  const { matches, brands } = await lookup(prompt);
  const hits = occurrences(text, matches);
  const scope = categories(prompt);
  const selected = new Map();
  for (const {index,rows} of hits) {
    const before = text.slice(0,index).trimEnd();
    const brand = brands.map(norm).filter(x => before.endsWith(x)).sort((a,b) => b.length - a.length)[0];
    const choices = rows.filter(r => (!brand || brand === norm(r.brand ?? "")) &&
      (!scope.length || scope.includes(r.category_code)));
    if (!choices.length || scope.length > 1) stop("conflict");
    if (choices.length !== 1) stop("ambiguous");
    const [item] = choices;
    const key = norm(item.model);
    if (selected.has(key) && selected.get(key).sku !== item.sku) stop("ambiguous");
    selected.set(key,item);
  }
  for (const span of modelSpans(text)) {
    if (!hits.some(h => h.index <= span.index && h.end >= span.end)) stop("unknown");
  }
  const subjects = [...selected.values()];
  if (new Set(subjects.map(s => s.category_code)).size > 1) stop("conflict");
  if (new Set(subjects.map(s => s.version)).size > 1) stop("changed");
  return subjects;
}

// Do not let argument order decide who owns a product. Reversing the two
// arguments must not reverse a comparison or expand an abbreviated name.
export function bindSubjects(task, subjects) {
  if (!subjects.length) return task;
  const {category_code,version} = subjects[0];
  const names = subjects.map(s => norm(s.model));
  const byRole = role => subjects.filter(s => s.role === role).map(s => modelText(s.model));
  const own = byRole("own"), peers = byRole("competitor");
  for (const item of [task,...(task.additional ?? []).map(x => x.task).filter(Boolean)]) {
    const {args,models,question} = item;
    if (!names.every(k => models.some(m => norm(m) === k)) ||
        (args.category_code && args.category_code !== category_code)) stop("conflict");
    if (args.version && args.version !== version) stop("changed");
    if (models.length === 2 && own.length === 1 && peers.length === 1) {
      if (question === "CR-06") Object.assign(args,{own:own[0],competitor:peers[0]});
      if (question === "CR-07") Object.assign(args,{competitor:peers[0],own_skus:own});
      if (question === "BA-05" && args.reference_model) Object.assign(args,{own:own[0],reference_model:peers[0]});
    }
    for (const [role,list] of [["own",peers],["sibling",peers],["competitor",own]]) {
      if (args[role] && list.includes(modelText(args[role]))) stop("conflict");
    }
    if ([...(args.other_own ?? []),...(args.own_skus ?? [])].some(m => peers.includes(modelText(m)))) stop("conflict");
    if (!item.study) Object.assign(args,{category_code,version});
    item.subjects = subjects;
  }
  return task;
}
