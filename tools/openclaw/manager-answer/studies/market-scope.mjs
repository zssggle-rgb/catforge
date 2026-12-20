// MR-04 and BA-04 share the same tool and catalog. A label identifies the
// market, never the roster whose sales should be measured inside it.
export const marketName = /(?:基础市场|细分市场|市场)\s*[是为：:]?\s*[「“"]([^」”"]+)[」”"]/gu;
export const portfolio = /组合|产品线|同门|新老款|新[品款].*老[品款]|老[品款].*新[品款]|各系列.*贡献/;
