"""domains 层：业务原子能力。

设计约定：
  - 每个方法对应契约表里的一个 ID，方法名尽量与业务动作同名
  - 成功时返回 ``data``（dict / list / 标量），失败由客户端抛异常
  - 需要看原始信封（做异常用例）时，直接用 ``DanaClient`` 的 get/post
"""

from .activity_box import ActivityBoxDomain
from .activity_gift import DrawGiftDomain, EggSmashDomain
from .activity_room import (ActivityHomeDomain, CpDomain, RoomActivityDomain,
                            SevenDayDomain)
from .activity_spin import ActivitySpinDomain
from .agent import AgentDomain
from .asset import AssetDomain
from .auth import AuthDomain
from .diwali import DiwaliDomain
from .dress import DressDomain
from .family import FamilyDomain
from .gift import GiftDomain
from .guild import GuildDomain
from .medal import MedalDomain
from .mic import MicDomain
from .profile import ProfileDomain
from .red_packet import RedPacketDomain
from .room import RoomDomain
from .room_admin import RoomAdminDomain
from .room_background import RoomBackgroundDomain
from .payment import PaymentDomain
from .social import SocialDomain
from .svip import SvipDomain
from .title import TitleDomain
from .wallet import WalletDomain

__all__ = ["AgentDomain", "AuthDomain", "DiwaliDomain", "RoomDomain", "RoomAdminDomain",
           "RoomBackgroundDomain", "RedPacketDomain", "SocialDomain", "AssetDomain", "DressDomain", "PaymentDomain",
           "GuildDomain", "FamilyDomain", "MedalDomain", "TitleDomain", "ProfileDomain", "SvipDomain",
           "ActivityBoxDomain", "ActivitySpinDomain", "DrawGiftDomain", "EggSmashDomain",
           "RoomActivityDomain", "CpDomain", "SevenDayDomain", "ActivityHomeDomain",
           "MicDomain", "GiftDomain", "WalletDomain"]
