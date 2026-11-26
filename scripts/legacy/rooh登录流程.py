"""rooh登录流程.py — Rooh Live 测试环境的注册/登录流程脚本（历史遗留）。

用途：
    批量生成随机账号，走 Rooh Live 的注册与登录接口，拿到 token 后交给
    token_manager 统一管理（供其他脚本取用）。

说明：
    这是从早期项目带过来的遗留代码，接口域名是 https://test-api.roohlive.com，
    与当前 dana 测试环境无关，仅作参考保留，勿在 dana 用例里引用。
"""

import requests
import random
import string
import json
import time
from token_manager import TokenManager


class RoohLiveUserRegistration:
    def __init__(self, host="https://test-api.roohlive.com"):
        self.host = host
        self.session = requests.Session()
        self.token_manager = TokenManager()
        self.session.headers.update({
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

    def generate_random_username(self):
        """生成8位随机数字作为用户名"""
        return ''.join(random.choices(string.digits, k=8))

    def generate_random_nickname(self):
        """生成英文+数字的随机昵称"""
        letters = ''.join(random.choices(string.ascii_letters, k=random.randint(3, 5)))
        numbers = ''.join(random.choices(string.digits, k=random.randint(3, 5)))
        return f"Rooh{letters}{numbers}"

    def extract_token_from_response(self, response):
        """从响应中提取token"""
        try:
            response_data = response.json()

            # 尝试从常见字段中提取token
            token_fields = ['token', 'access_token', 'accessToken', 'Authorization', 'auth_token']

            for field in token_fields:
                if field in response_data:
                    token = response_data[field]
                    if isinstance(token, str) and token.startswith('Bearer '):
                        token = token[7:]
                    return token

            # 深度搜索
            def find_token_in_dict(d):
                for key, value in d.items():
                    if isinstance(value, dict):
                        result = find_token_in_dict(value)
                        if result:
                            return result
                    elif isinstance(value, str) and ('token' in key.lower() or 'access' in key.lower()):
                        if len(value) > 20 and '.' in value:
                            return value
                return None

            return find_token_in_dict(response_data)

        except Exception as e:
            print(f"提取token时出错: {str(e)}")

        return None

    def update_session_token(self, token):
        """更新session的token头"""
        if token:
            self.session.headers.update({'Authorization': f'Bearer {token}'})
            return True
        return False

    def login_and_save_token(self, username=None, country_code="966", password="1234"):
        """登录并保存token到文件"""
        if username is None:
            username = self.generate_random_username()

        url = f"{self.host}/auth/login"
        payload = {
            "authType": "SMS_CODE",
            "countryCode": country_code,
            "password": password,
            "username": username
        }

        print(f"尝试登录，用户名: {username}")

        response = self.session.post(url, json=payload)

        if response.status_code == 200:
            print(f"登录成功！用户名: {username}")

            # 提取token
            token = self.extract_token_from_response(response)
            if token:
                # 保存token到文件
                self.token_manager.save_token(username, token)
                # 更新当前session的token
                self.update_session_token(token)
                return username, token, True
            else:
                print("警告：未能在响应中找到token")
                return username, None, False
        else:
            print(f"登录失败，状态码: {response.status_code}")
            return username, None, False

    def set_password(self, phone_no, country_code="966", verify_code="1234",
                     new_password="123456", confirm_password="123456", login_state=True):
        """设置密码接口"""
        url = f"{self.host}/services/uaa/api/account/change-passwords"
        payload = {
            "confirmPassword": confirm_password,
            "countryCode": country_code,
            "loginState": login_state,
            "newPassword": new_password,
            "phoneNo": phone_no,
            "type": "login_set_password",
            "verifyCode": verify_code
        }

        print(f"设置密码，手机号: {phone_no}")
        response = self.session.post(url, json=payload)

        if response.status_code == 200:
            print("密码设置成功！")
        else:
            print(f"密码设置失败，状态码: {response.status_code}")

        return response

    def update_user_info(self, nickname=None, birthday="946684800",
                         country="SA", gender=1):
        """更新个人信息接口"""
        if nickname is None:
            nickname = self.generate_random_nickname()

        url = f"{self.host}/services/uaa/api/user-info/update"
        payload = {
            "birthday": birthday,
            "country": country,
            "gender": gender,
            "nickname": nickname
        }

        print(f"更新用户信息，昵称: {nickname}")
        response = self.session.post(url, json=payload)

        if response.status_code == 200:
            print(f"用户信息更新成功！昵称: {nickname}")
        else:
            print(f"用户信息更新失败，状态码: {response.status_code}")

        return nickname, response

    def complete_registration_flow(self):
        """完整的注册流程"""
        print("=" * 50)
        print("开始用户注册流程")
        print("=" * 50)

        # 步骤1: 登录并保存token
        username, token, login_success = self.login_and_save_token()

        if not login_success or not token:
            print("登录步骤失败，终止流程")
            return False

        # 步骤2: 设置密码
        set_password_response = self.set_password(phone_no=username)

        # 步骤3: 更新个人信息
        nickname, update_response = self.update_user_info()

        print("=" * 50)
        print("用户注册流程完成！")
        print(f"生成的用户信息:")
        print(f"  用户名/手机号: {username}")
        print(f"  昵称: {nickname}")
        print(f"  Token已保存到文件: {self.token_manager.token_file}")
        print("=" * 50)

        return {
            "username": username,
            "nickname": nickname,
            "token": token,
            "token_file": self.token_manager.token_file
        }


def batch_registration(count=3):
    """批量注册用户"""
    results = []
    for i in range(count):
        print(f"\n{'=' * 60}")
        print(f"开始注册第 {i + 1} 个用户")
        print(f"{'=' * 60}")

        registration = RoohLiveUserRegistration()
        result = registration.complete_registration_flow()

        if result:
            results.append(result)
            time.sleep(1)  # 避免请求过于频繁

    print(f"\n批量注册完成，共注册 {len(results)} 个用户")
    return results


def main():
    """主函数"""
    print("RoohLive 用户注册系统")
    print("1. 单个用户注册")
    print("2. 批量用户注册")
    print("3. 查看已保存的token")
    print("4. 清除所有token")

    choice = input("请选择操作 [1/2/3/4]: ").strip()

    token_manager = TokenManager()

    if choice == "1":
        registration = RoohLiveUserRegistration()
        result = registration.complete_registration_flow()

        if result:
            print(f"\n注册成功！Token已保存到文件")
            print(f"用户名: {result['username']}")
            print(f"Token: {result['token'][:30]}...")

    elif choice == "2":
        count = input("请输入要注册的用户数量 [默认3]: ").strip()
        count = int(count) if count.isdigit() else 3
        batch_registration(count)

    elif choice == "3":
        tokens = token_manager.get_all_tokens()
        if tokens:
            print(f"\n已保存的token ({len(tokens)} 个):")
            for username, info in tokens.items():
                print(f"用户名: {username}")
                print(f"Token: {info['token'][:30]}...")
                print(f"保存时间: {time.ctime(info['timestamp'])}")
                print("-" * 40)
        else:
            print("没有保存的token")

    elif choice == "4":
        confirm = input("确定要清除所有token吗？(y/n): ").strip().lower()
        if confirm == 'y':
            token_manager.clear_tokens()


if __name__ == "__main__":
    main()