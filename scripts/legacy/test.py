"""test.py — 大模型调用学习示例（dashscope 对话 + langchain 天气工具），不是测试用例。

文件名的 test 是历史命名，内容与 Dana 测试无关；保留仅为留档，勿当用例运行。
"""
import json
import os
import dashscope
from dashscope.api_entities.dashscope_response import Role
# 从环境变量中，获取 DASHSCOPE_API_KEY
api_key = os.environ.get('DASHSCOPE_API_KEY')
# 还可以将key直接配置在此处
# # dashscope.api_key = "sk-e****93d4****"
# # 封装模型响应函数
# def get_response(city):
#     prompt = f"请回答{city}今日的天气情况，并根据天气给出出行建议，包括是否带伞、穿衣建议。"
#     messages=[
#         {"role": "user", "content": prompt}
#     ]
#     response = dashscope.Generation.call(
#         model='deepseek-v3',
#         messages=messages,
#         result_format='message'  # 将输出设置为message形式
#     )
#     return response
# # 测试
# print("纯大模型输出结果：")
# response = get_response("北京")
# # response.output.choices[0].message.content
# print(response)
# response.output.choices[0].message.content


import requests
from langchain.tools import tool


# 定义天气查询工具（Agent可调用的外部工具）
@tool
def get_real_time_weather(city: str) -> str:
    """
    获取指定城市的实时天气数据（核心工具函数）
    :param city: 城市名称（如北京、上海）
    :return: 结构化的天气信息字符串
    """
    api_key = os.getenv("WEATHER_API_KEY")
    url = f"https://www.tianqiapi.com/api/?version=v6&appid=你的APPID&appsecret={api_key}&city={city}"

    try:
        response = requests.get(url, timeout=10)
        data = response.json()
        if data["errcode"] != 0:
            return f"天气查询失败：{data['errmsg']}"

        # 提取关键天气信息
        weather = data["wea"]  # 天气状况（晴/雨/多云）
        temp = data["tem"]  # 当前气温
        tem_high = data["tem1"]  # 最高温
        tem_low = data["tem2"]  # 最低温
        wind = data["win"]  # 风向

        return (
            f"实时天气信息（{city}）：\n"
            f"- 天气状况：{weather}\n"
            f"- 当前气温：{temp}℃\n"
            f"- 最高气温：{tem_high}℃\n"
            f"- 最低气温：{tem_low}℃\n"
            f"- 风向：{wind}"
        )
    except Exception as e:
        return f"天气查询异常：{str(e)}"
