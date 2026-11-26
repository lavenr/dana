"""test_matrix_permission.py — 数据驱动：权限矩阵（角色 × 动作）。

数据源：``api_tests/data/permission_matrix.yaml``
每条用例只描述「谁、做什么、期望什么」，不写流程代码。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import yaml

from clients import BusinessError
from domains import MicDomain, RoomDomain
from flows import RoomSession

MATRIX = yaml.safe_load(
    (Path(__file__).resolve().parents[1] / "data" / "permission_matrix.yaml").read_text(encoding="utf-8")
)
CASES = MATRIX["cases"]
ACCOUNTS = MATRIX["accounts"]


def case_id(c: dict) -> str:
    return f"role{c['role']}-{c['action']}" + (f"-{c.get('target')}" if c.get("target") else "")


@pytest.mark.parametrize("case", CASES, ids=case_id)
def test_permission_matrix(case, owner, guest, victim):
    role = str(case["role"])
    action = case["action"]
    expect = case["expect"]
    expect_code = case.get("code")

    actor = owner if role == "9" else guest
    target_map = {"normal": guest, "owner": owner, "victim": victim}

    with RoomSession(owner) as s:
        rid = s.rid
        if actor is not owner:
            s.join(actor)

        # 造角色
        if role != "9":
            s.room.set_admin(rid, actor.uid, role)
            time.sleep(0.6)
            actual_role = str(_role_of(owner, rid, actor.uid))
            assert actual_role == role, f"角色未设置成功: 期望 {role} 实际 {actual_role}"

        # 踢人场景需要有人站在麦上
        if action == "kick_user":
            s.join(victim)
            s.sit(victim, 8)

        fn = _build_action(s, action, actor, target_map.get(case.get("target", ""), None))

        try:
            if expect == "ok":
                fn()
            else:
                with pytest.raises(BusinessError) as exc:
                    fn()
                if expect_code is not None:
                    assert exc.value.code == expect_code, \
                        f"期望码 {expect_code}，实际 {exc.value.code} ({exc.value.msg})"
        finally:
            # 复原被改动的房间状态（静音/封麦）
            if action == "mute_seat":
                MicDomain(owner).mute_seat(rid, 4, 0)
            elif action == "block_seat":
                MicDomain(owner).block_seat(rid, 5, 0)

        # 复原角色
        if role != "9":
            try:
                s.room.set_admin(rid, actor.uid, "1")
            except BusinessError:
                pass


def _role_of(owner, rid: str, uid: str) -> str | None:
    return owner.post("/api/v1/account/user/getRoomUser",
                      body={"uid": uid, "rid": rid}).data.get("role")


def _build_action(s: RoomSession, action: str, actor, target):
    rid = s.rid
    if action == "take_mic":
        return lambda: MicDomain(actor).voice_up(rid, 3)
    if action == "mute_seat":
        return lambda: MicDomain(actor).mute_seat(rid, 4, 1)
    if action == "block_seat":
        return lambda: MicDomain(actor).block_seat(rid, 5, 1)
    if action == "switch_mode":
        return lambda: RoomDomain(actor).switch_mode(rid, 20)
    if action == "set_admin":
        return lambda: RoomDomain(actor).set_admin(rid, target.uid, "1")
    if action == "kick_user":
        return lambda: MicDomain(actor).voice_down(rid, target.uid)
    raise ValueError(f"未知 action: {action}")
