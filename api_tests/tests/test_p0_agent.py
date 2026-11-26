"""test_p0_agent.py — P0 代理充值（造数用）：转账、汇率、三类限制。

实测结论（2026-11-11）：
    POST /api/v1/account/coinMerchant/sellDiamond  {diamond, obtainId}
    代理 diamond -N，目标用户 diamond +N，并落一笔充值订单
    23000 金币 = 1 美金

限制：
    跨国家组   → 600185 "You can only transfer coins to users in the same country group"
    转给代理   → 600019 "Unable to transfer coins to coin agent"
    转给自己   → 600019（自己也是代理）

账号国家组（实测）：
    代理 1007(TR) 可转 1004(PK)、IN 用户；不可转 1001(SA)、1002(TR 但也是代理)
"""

from __future__ import annotations

import pytest

from clients import BusinessError
from domains import AgentDomain
from support import ZoneDirectory, query

USD = 23000
SAME_GROUP_TARGET = "1004@qq.com"   # PK → en 组，与代理注册国 AG(en) 同组


def _record_count(obtain_id: str) -> int:
    import pymysql

    conn = pymysql.connect(host="192.168.0.233", user="tester", password="test123",
                           database="partynow", connect_timeout=8)
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*) from user_coin_merchant_record where obtain_id=%s",
                        (obtain_id,))
            return int(cur.fetchone()[0])
    finally:
        conn.close()


@pytest.mark.action
def test_transfer_same_group(agent, fourth):
    """同组转账成功：代理 -23000，目标 +23000，并生成订单。"""
    a = AgentDomain(agent)
    t = AgentDomain(fourth)

    a_before, t_before = a.diamond(), t.diamond()
    count_before = _record_count(fourth.uid)

    assert a.sell_diamond(USD, fourth.uid) is True

    assert a.diamond() == a_before - USD, "代理钻石未按 23000 扣减"
    assert t.diamond() == t_before + USD, "目标用户钻石未按 23000 增加"
    assert _record_count(fourth.uid) == count_before + 1, "未生成充值订单"


def _find_cross_group_target(agent_uid: str) -> str | None:
    """找一个"非代理、且国家组与代理注册国不同"的用户。"""
    z = ZoneDirectory()
    merchant_group = z.merchant_group(agent_uid)
    rows = query(
        "select u.user_id, u.country from user_info u "
        "left join user_coin_merchant m on m.uid = u.user_id "
        "where m.uid is null limit 500"
    )
    for uid, country in rows:
        code = str(country).rsplit("zone_", 1)[-1].split(".")[0] if "zone_" in str(country) else None
        if code and z.group_of(code) != merchant_group:
            return str(uid)
    return None


@pytest.mark.action
def test_transfer_cross_group_rejected(agent):
    """跨国家组被拒：600185，且代理余额不变。

    目标用户从数据库动态挑（测试账号的国家会被改动，不能写死）。
    """
    a = AgentDomain(agent)
    target = _find_cross_group_target(agent.uid)
    if not target:
        pytest.skip("当前没有跨国家组的普通用户可用于该用例")

    a_before = a.diamond()
    with pytest.raises(BusinessError) as exc:
        a.sell_diamond(USD, target)
    assert exc.value.code == 600185
    assert "country group" in exc.value.msg.lower()
    assert a.diamond() == a_before, "失败不应扣款"


@pytest.mark.action
def test_transfer_to_agent_rejected(agent, guest):
    """转给另一个代理被拒：600019。"""
    a = AgentDomain(agent)
    a_before = a.diamond()

    with pytest.raises(BusinessError) as exc:
        a.sell_diamond(USD, guest.uid)
    assert exc.value.code == 600019
    assert "agent" in exc.value.msg.lower()
    assert a.diamond() == a_before


@pytest.mark.action
def test_transfer_to_self_rejected(agent):
    """转给自己被拒：600019。"""
    a = AgentDomain(agent)
    with pytest.raises(BusinessError) as exc:
        a.sell_diamond(USD, agent.uid)
    assert exc.value.code == 600019
    assert "agent" in exc.value.msg.lower()


@pytest.mark.action
def test_lookup_by_dana_id(agent):
    """按 danaId 查用户，能拿到 uid 与国家（国家以接口为准，不写死）。"""
    user = AgentDomain(agent).user_by_dana_id("1001")
    assert user.get("uid") == "1101229"
    code = user.get("countryCode")
    assert code and len(code) == 2, code


@pytest.mark.action
def test_zone_groups_from_config(agent):
    """国家分组取自 zone_config，且代理的组由其注册国决定。"""
    z = ZoneDirectory()
    assert z.group_of("SA") == "ar"
    assert z.group_of("PK") == "en"
    assert z.group_of("TR") == "tr"
    assert z.same_group("PK", "IN") is True
    assert z.same_group("SA", "PK") is False

    a = AgentDomain(agent)
    assert a.merchant_country() == "AG"
    assert a.merchant_group() == "en"

    # 预判结果必须与实际国家组一致（账号国家会被改动，不写死）
    z = ZoneDirectory()
    target = "1101235"
    expected = z.same_group(a.merchant_country(), z.user_country(target))
    assert a.can_transfer_to(target) is expected
