"""token_manager.py — 管理token的读写"""
# token_manager.py
import json
import os
import time


class TokenManager:
    def __init__(self, token_file='tokens.json'):
        self.token_file = token_file
        self.tokens = self.load_tokens()

    def load_tokens(self):
        """从文件加载token"""
        if os.path.exists(self.token_file):
            try:
                with open(self.token_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                return {}
        return {}

    def save_tokens(self):
        """保存token到文件"""
        with open(self.token_file, 'w', encoding='utf-8') as f:
            json.dump(self.tokens, f, indent=2, ensure_ascii=False)

    def save_token(self, username, token, expires_in=None):
        """保存单个用户的token"""
        self.tokens[username] = {
            'token': token,
            'username': username,
            'timestamp': int(time.time()),
            'expires_in': expires_in
        }
        self.save_tokens()
        print(f"Token已保存到 {self.token_file}，用户名: {username}")

    def get_token(self, username=None):
        """获取token"""
        if not self.tokens:
            return None

        if username and username in self.tokens:
            return self.tokens[username]['token']

        # 如果没有指定用户名，返回最新的token
        if self.tokens:
            latest_user = max(self.tokens.keys(), key=lambda k: self.tokens[k]['timestamp'])
            return self.tokens[latest_user]['token']

        return None

    def get_all_tokens(self):
        """获取所有token信息"""
        return self.tokens

    def clear_tokens(self):
        """清除所有token"""
        self.tokens = {}
        self.save_tokens()
        print("所有token已清除")