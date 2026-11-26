"""clients 层：HTTP 传输、响应包装、异常体系。

对外只暴露 DanaClient 和几个异常类型，其余是内部实现。
"""

from .errors import (
    BusinessError,
    DanaError,
    InsufficientBalance,
    TokenExpired,
    TransportError,
)
from .http_client import DanaClient
from .response import ApiResponse

__all__ = [
    "DanaClient",
    "ApiResponse",
    "DanaError",
    "TransportError",
    "BusinessError",
    "TokenExpired",
    "InsufficientBalance",
]
