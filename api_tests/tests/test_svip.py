"""test_svip.py — SVIP 域用例（PR-13 ~ PR-15）。只读。

等级门槛来自配置；低于 SVIP5 发弹幕返回 600166。
"""

from __future__ import annotations

import pytest

from domains import SvipDomain


@pytest.fixture(scope="module")
def svip(owner) -> SvipDomain:
    return SvipDomain(owner)


@pytest.mark.profile
def test_config(svip):
    """PR-13：SVIP 等级配置按门槛递增。"""
    rows = svip.config()
    assert rows, "SVIP 配置为空"
    levels = [int(x["level"]) for x in rows]
    assert levels == sorted(levels)
    thresholds = [float(x["rechargeThreshold"]) for x in rows]
    assert thresholds == sorted(thresholds), thresholds


@pytest.mark.profile
def test_my_detail(svip):
    """PR-14：我的 SVIP 详情（level=0 表示未开通）。"""
    detail = svip.detail()
    assert "level" in detail
    assert int(detail["level"]) >= 0
    assert svip.level() == int(detail["level"])


@pytest.mark.profile
def test_can_send_bullet(svip):
    """PR-15：发弹幕权限与等级一致（不足 5 级返回 600166）。"""
    allowed, code = svip.can_send_bullet()
    if allowed:
        assert svip.level() >= 5
    else:
        assert code == 600166
