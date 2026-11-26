"""room_session.py — 房间会话场景：进房 → 上麦 → 动作 → 复原。

用法::

    with RoomSession(owner) as s:
        s.join(guest)
        s.sit(guest, 1)
        assert s.seat_of(guest) == "1"
    # 退出 with 时自动下麦、退房、恢复房型

设计原则：
  - 进入时记录房型，退出时恢复（避免污染测试房）
  - 所有清理都是 best-effort，单步失败不影响其余步骤
"""

from __future__ import annotations

import time

from clients import DanaClient
from domains import MicDomain, RoomDomain


class RoomSession:
    def __init__(
        self,
        owner: DanaClient,
        *,
        rid: str | None = None,
        restore_layout: bool = True,
    ):
        self.owner = owner
        self.room = RoomDomain(owner)
        self.mic = MicDomain(owner)
        self.rid = rid
        self.restore_layout = restore_layout
        self._original_layout: int | None = None
        self._participants: list[DanaClient] = []
        self._joined = False
        # 状态缓存：inRoom 很重，短 TTL 缓存可显著降低请求量（服务端对突发流量敏感）
        self._state_cache: dict | None = None
        self._state_at = 0.0
        self._cache_ttl = 0.4

    # ── 生命周期 ────────────────────────────────────────
    def __enter__(self) -> "RoomSession":
        if self.rid is None:
            self.rid = self.room.my_room().get("rid") or self.owner.uid
        state = self.room.enter(self.rid)
        self._joined = True
        self._original_layout = int(state.get("seatLayout") or 30)
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        for cli in reversed(self._participants):
            self._safe(lambda c=cli: MicDomain(c).voice_down(self.rid))
            self._safe(lambda c=cli: RoomDomain(c).leave(self.rid))
        if self.restore_layout and self._original_layout:
            self._safe(lambda: self.room.switch_mode(self.rid, self._original_layout))
        if self._joined:
            self._safe(lambda: self.room.leave(self.rid))
        self._participants.clear()

    @staticmethod
    def _safe(fn) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 - 清理阶段不抛
            pass

    # ── 参与者 ──────────────────────────────────────────
    def join(self, client: DanaClient) -> dict:
        """让某个客户端进房，并登记到清理列表。"""
        state = RoomDomain(client).enter(self.rid)
        self.invalidate()
        if all(c is not client for c in self._participants):
            self._participants.append(client)
        return state

    def sit(self, client: DanaClient, seat: int, *, timeout: float = 3.0) -> bool:
        """上麦，并等到服务端确认麦位生效。"""
        MicDomain(client).voice_up(self.rid, seat)
        self.invalidate()
        return self.wait_seat(client, seat, timeout=timeout)

    def stand(self, client: DanaClient, *, timeout: float = 3.0) -> bool:
        """下麦，并等到服务端确认离开麦位。"""
        MicDomain(client).voice_down(self.rid)
        self.invalidate()
        return self.wait_seat(client, None, timeout=timeout)

    # ── 状态 ────────────────────────────────────────────
    def invalidate(self) -> None:
        self._state_cache = None

    def state(self, *, force: bool = False) -> dict:
        now = time.time()
        if not force and self._state_cache is not None and now - self._state_at < self._cache_ttl:
            return self._state_cache
        data = self.room.enter(self.rid)
        self._state_cache, self._state_at = data, now
        return data

    def online_num(self) -> int:
        return int(self.state().get("onlineUserNum") or 0)

    def seat_of(self, client: DanaClient) -> str | None:
        return RoomDomain.seat_of(self.state(), client.uid)

    def on_mic(self, client: DanaClient) -> bool:
        return RoomDomain.is_on_mic(self.state(), client.uid)

    def wait_seat(self, client: DanaClient, seat: int | None, timeout: float = 3.0) -> bool:
        """轮询直到某人的麦位状态等于期望值。seat=None 表示期望不在麦上。"""
        deadline = time.time() + timeout
        expected = None if seat is None else str(seat)
        while time.time() < deadline:
            if self.seat_of(client) == expected:
                return True
            time.sleep(0.4)
        return self.seat_of(client) == expected

    def wait_until(self, predicate, timeout: float = 3.0, interval: float = 0.3) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(interval)
        return bool(predicate())
