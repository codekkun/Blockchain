"""v1 离线调用边界。只加载可信的本地策略，不执行链上操作。"""
import logging
import math
from .loader import load_class
from inspect import isclass
from typing import Protocol

SIZES = (10, 20, 30, 40, 50)
LOG = logging.getLogger(__name__)


class PolicyV1(Protocol):
    def reset(self) -> None: ...

    def select_block_size(self, current_tps: float, throughput: float,
                          latency: float | None, pending_tx: int, current_size: int) -> int: ...


def valid_size(value):
    return type(value) is int and value in SIZES


def new_trial(name: str) -> PolicyV1 | None:
    try:
        cls = load_class(name)
        if not isclass(cls):
            raise TypeError("Policy must be a class")
        policy = cls()
        policy.reset()
        return policy
    except Exception:
        LOG.exception("policy_init_failed module=%s", name)
        return None


def rate(value):
    return (type(value) is int and value >= 0 or
            type(value) is float and math.isfinite(value) and value >= 0)


def decide(policy, current_tps, throughput, latency, pending_tx, current_size,
           *, monitoring_ok=True) -> int | None:
    """None 表示无可靠容量可回退，调用方必须跳过更新。"""
    if not valid_size(current_size):
        LOG.error("invalid_readback skip_update")
        return None
    if monitoring_ok is not True:
        LOG.warning("monitor_missing hold=%d", current_size)
        return current_size
    for key, ok in (
        ("current_tps", rate(current_tps)),
        ("throughput", rate(throughput)),
        ("latency", latency is None or rate(latency)),
        ("pending_tx", type(pending_tx) is int and pending_tx >= 0),
        ("policy", policy is not None),
    ):
        if not ok:
            LOG.warning("unavailable=%s hold=%d", key, current_size)
            return current_size
    try:
        value = policy.select_block_size(current_tps, throughput, latency, pending_tx, current_size)
        if valid_size(value):
            return value
        LOG.warning("invalid_return type=%s hold=%d", type(value).__name__, current_size)
    except Exception:
        LOG.exception("policy_error hold=%d", current_size)
    return current_size
