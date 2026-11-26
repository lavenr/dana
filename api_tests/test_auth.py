"""test_auth.py — 认证模块测试 — 登录/Token 相关"""

import pytest

from config import BASE_URL, TEST_ACCOUNTS
from utils.helpers import build_headers, assert_code_ok, assert_token_format


class TestLogin:
    """邮箱验证码登录"""

    def test_login_success(self, session):
        """正常登录：邮箱 1003@qq.com + 验证码 123456 → code=200, token 非空 Base64"""
        acc = TEST_ACCOUNTS["host"]
        url = f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login"
        params = {"username": acc["username"], "code": acc["code"]}

        resp = session.get(url, params=params, headers=build_headers(token=None))
        assert resp.status_code == 200, f"登录失败: {resp.status_code}"

        data = resp.json()
        assert_code_ok(data)
        token = data.get("data")
        assert_token_format(token)

    @pytest.mark.parametrize("username,code,expected_code", [
        pytest.param("1003@qq.com", "wrong", 400, id="wrong_code"),
        pytest.param("nonexist@qq.com", "123456", 400, id="nonexist_user"),
    ])
    def test_login_fail(self, session, username, code, expected_code):
        """异常登录：错误验证码/不存在用户 → code != 200"""
        url = f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login"
        params = {"username": username, "code": code}

        resp = session.get(url, params=params, headers=build_headers(token=None))
        assert resp.status_code in (200, 400, 401)

        data = resp.json()
        code_val = data.get("code")
        assert code_val != 200 or code_val is None, f"不应该登录成功: code={code_val}"

    @pytest.mark.parametrize("username", [
        "1001@qq.com",
        "1050@qq.com",
        "1099@qq.com",
    ])
    def test_login_boundary(self, session, username):
        """账号池边界：1001 和 1099 属于有效测试账号"""
        url = f"{BASE_URL}/api/v1/account/session/captcha/emailapp/login"
        params = {"username": username, "code": "123456"}

        resp = session.get(url, params=params, headers=build_headers(token=None))
        assert resp.status_code == 200, f"边界账号 {username} 登录失败"

        data = resp.json()
        assert_code_ok(data)
        assert_token_format(data["data"])
