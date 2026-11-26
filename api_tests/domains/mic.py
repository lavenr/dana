"""mic.py — 麦位域（MIC-01 ~ MIC-09）。

服务端只有一个动作通道 ``/room/action/sendmsg``，用 ``uri`` 路由。
**``body`` 字段是字符串化的 JSON**（二次编码），这里由 :meth:`MicDomain.send` 负责序列化。

三个独立状态位（不要混）：
  - 封麦   ``block_seat``   按麦位
  - 静音   ``mute_seat``    按麦位
  - 关语音 ``voice_close``  按人
"""

from __future__ import annotations

import json

from clients import DanaClient

# uri 常量，避免拼错
URI_VOICE_UP = "voice_up"
URI_VOICE_DOWN = "voice_down"
URI_VOICE_INVITE = "voice_invite"
URI_VOICE_CLOSE = "voice_voiceClose"
URI_MIC_MUTED = "mic_muted"
URI_INVITE_AGREE = "voice_inviteAgree"
URI_PRIV_FREE_SEAT = "priv_freeSeat"


class MicDomain:
    def __init__(self, client: DanaClient):
        self.c = client

    # ── 统一通道 ────────────────────────────────────────
    def send(self, rid: str, uri: str, payload: dict | None = None):
        """发送房间动作。``payload`` 会被序列化成字符串放进 ``body``。"""
        return self.c.post("/api/v1/room/action/sendmsg", body={
            "rid": rid,
            "uri": uri,
            "body": json.dumps(payload or {}, ensure_ascii=False),
        }).data

    # ── 麦位动作 ────────────────────────────────────────
    def voice_up(self, rid: str, seat: int | str):
        """MIC-01：上麦。"""
        return self.send(rid, URI_VOICE_UP, {"seat": str(seat)})

    def voice_down(self, rid: str, tuid: str | None = None):
        """MIC-02/03：不带 tuid = 自己下麦；带 tuid = 把别人踢下麦。"""
        return self.send(rid, URI_VOICE_DOWN, {"tuid": str(tuid)} if tuid else {})

    def kick(self, rid: str, tuid: str):
        """MIC-03：踢人下麦（voice_down 的语义别名）。"""
        return self.voice_down(rid, tuid)

    def invite(self, rid: str, seat: int | str, tuid: str):
        """MIC-04：邀请某人上麦。对方接受走 ``voice_inviteAgree``。"""
        return self.send(rid, URI_VOICE_INVITE, {"seat": str(seat), "tuid": str(tuid)})

    def invite_agree(self, rid: str, seat: int | str = ""):
        """MIC-10：被邀请方同意上麦。"""
        return self.send(rid, URI_INVITE_AGREE, {"seat": str(seat)})

    def free_seat(self, rid: str, status: int | str):
        """MIC-11：自由麦位开关。``status=2`` 为抓包中的取值。"""
        return self.send(rid, URI_PRIV_FREE_SEAT, {"status": str(status)})

    def voice_close(self, rid: str, tuid: str, status: int | str):
        """MIC-05：开/关某人语音（不影响麦位状态）。status: 1/2。"""
        return self.send(rid, URI_VOICE_CLOSE, {"tuid": str(tuid), "status": str(status)})

    def mute_seat(self, rid: str, seat: int | str, status: int | str = 1):
        """MIC-06：静音/取消静音某麦位。status: 1=静音, 0=取消。"""
        return self.send(rid, URI_MIC_MUTED, {"seat": str(seat), "status": str(status)})

    def unmute_seat(self, rid: str, seat: int | str):
        return self.mute_seat(rid, seat, 0)

    # ── 封麦 ────────────────────────────────────────────
    def block_seat(self, rid: str, bid: int | str, status: int | str = 1) -> bool:
        """MIC-07：封禁/解封某麦位。bid = 麦位号。"""
        return bool(self.c.post("/api/v1/room/action/wheatBlockadeSave", body={
            "rid": rid, "bid": str(bid), "status": str(status),
        }).data)

    def unblock_seat(self, rid: str, bid: int | str) -> bool:
        return self.block_seat(rid, bid, 0)

    # ── 布局 / 心跳 ─────────────────────────────────────
    def seat_layouts(self, rid: str) -> list:
        """MIC-08：当前房间可选的麦位布局，如 ``["9","10","15","20","30"]``。"""
        return self.c.post("/api/v1/room/action/micListV2", body={"rid": rid}).data or []

    def heartbeat(self, ruid: str, mic: int | str | None = None):
        """MIC-09：心跳（10s 一次）。上麦后 ``mic`` 必带，这是"在麦上"的服务端证据。"""
        params = {"ruid": ruid, "uid": self.c.uid}
        if mic is not None:
            params["mic"] = str(mic)
        return self.c.post("/api/v1/room/action/heartbeat", params=params, body={}).data
