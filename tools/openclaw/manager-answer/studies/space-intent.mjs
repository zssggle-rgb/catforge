// Only a hypothetical threshold is a goal. "当前份额达到 15% 了吗" is
// still a position question. The individual studies validate both numbers.
export const assumedShare = /(?:如果|假如|假设|若).{0,12}(?:份额|占比)(?:达到|做到|拿到|提升到|提高到|升至)|(?:达到|做到|拿到|提升到|提高到|升至).{0,10}(?:份额|占比)的?中位数/u;
export const spaceGoal = new RegExp([
  /可争取空间|参考份额|还能多卖/,
  /(?:目标(?:销量)?份额|份额目标)\s*(?:为|是|按|设为|定为|:)?\s*\d+(?:\.\d{1,4})?\s*%/,
  assumedShare,
].map(cue => cue.source).join("|"), "u");
