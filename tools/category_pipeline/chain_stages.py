"""Stage registry for checks and deterministic updates from a frozen semantic decision set."""
import chain_check
import field_links
import field_verify
import market_roles
import peer_links
import peer_verify
import role_verify
import segment_market
import segment_verify
import value_induction
import value_verify
from intake import require

HANDLERS = {
    "values": (value_induction.generate, value_verify.verify),
    "markets": (segment_market.generate, segment_verify.verify),
    "fields": (field_links.generate, field_verify.verify),
    "peers": (peer_links.generate, peer_verify.verify),
    "roles": (market_roles.generate, role_verify.verify),
    "chain": (chain_check.generate, chain_check.verify),
}


def no_model(*args, **kwargs):
    raise RuntimeError("确定性阶段不可调用模型")


def rebuild(data, stages):
    require(set(stages) <= HANDLERS.keys() - {"chain"}, "无效重算阶段")
    current = dict(data, value_plan=data["values"]["plan"])
    result = {}
    for name, (generate, verify) in HANDLERS.items():
        if name in stages:
            node = generate(current, no_model, 1)
            verify(node, current)
            current[name] = result[name] = node
    return result
