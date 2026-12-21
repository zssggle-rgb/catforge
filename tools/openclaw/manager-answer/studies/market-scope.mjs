// MR-04 and BA-04 share the same tool and catalog. A label identifies the
// market, never the roster whose sales should be measured inside it.
export const marketName = /(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"]([^」”"]+)[」”"]/gu;
export const portfolio = /组合|产品线|同门|新老款|新[品款].*老[品款]|老[品款].*新[品款]|各系列.*贡献/;

// Only normalize for this check. Send the registered name itself to MCP.
export function isChannelList(name) {
  const compact = name.replace(/[\p{P}\p{S}\s]/gu, "").replace(/还是|以及|或者|[和与及或跟、]/gu, "");
  return /^(?:(?:平台|专业)电商)+$/u.test(compact);
}
