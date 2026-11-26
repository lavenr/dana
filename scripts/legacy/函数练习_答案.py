# -*- coding: utf-8 -*-
"""
函数练习_答案.py — Python 函数练习 1-4：答案 + 冒烟测试
运行：python3 function_exercises.py
"""

# ========== 练习 1：判断偶数 ==========
def is_even(number):
    # % 是取余运算符：number % 2 得到 number 除以 2 的余数
    # 偶数能被 2 整除 → 余数是 0；奇数 → 余数是 1
    # 关键认知：number % 2 == 0 这个"比较表达式"本身就会算出 True/False
    # 所以直接把它的结果 return 回去，不需要 if...else 中转
    return number % 2 == 0


# ========== 练习 2：三个数取最大 ==========
def get_max(a, b, c):
    # 擂台法：先假设 a 是擂主（最大值）
    max_value = a
    # b 来攻擂：比擂主大就取代擂主
    if b > max_value:
        max_value = b
    # c 再来攻擂
    if c > max_value:
        max_value = c
    # 三轮比完，台上站着的必然是最大值
    # 这个"假设一个初始答案，再不断用比较更新"的模式后面到处会用
    return max_value


# ========== 练习 3：计算 BMI ==========
def calculate_bmi(weight, height):
    # BMI = 体重(kg) ÷ 身高(m) 的平方
    # ** 是幂运算符：height ** 2 等价于 height * height
    # 注：** 的优先级比 / 高，不加括号结果也对；
    # 但加括号让公式一眼可读——可读性优先
    return weight / (height ** 2)


# ========== 练习 4：列表平均值 ==========
def calculate_average(numbers):
    # 【守卫】空列表没有平均值，先拦截
    # 如果不拦截，最后会变成 0 / 0 → ZeroDivisionError 直接崩溃
    if len(numbers) == 0:
        return None

    # 【累加器】从 0 开始记账
    total = 0
    # 循环变量 num（单数）和参数 numbers（复数）刻意不同名
    # —— 上一题踩过的坑：for number in number 会把列表名覆盖成整数
    for num in numbers:
        total += num  # 等价于 total = total + num

    # 【计算】此时 numbers 依然是原始列表，len() 是安全的
    # Python 3 的 / 是真除法，结果永远是 float：270 / 3 = 90.0（不是 90）
    return total / len(numbers)


# ========== 冒烟测试 ==========
if __name__ == "__main__":
    print("== 练习 1 is_even ==")
    print(is_even(4))     # 预期 True
    print(is_even(7))     # 预期 False
    print(is_even(0))     # 预期 True（0 是偶数）
    print(is_even(-4))    # 预期 True（负偶数）

    print("== 练习 2 get_max ==")
    print(get_max(3, 9, 5))     # 预期 9（最大值在中间）
    print(get_max(10, 2, 8))    # 预期 10（最大值在开头）
    print(get_max(1, 2, 30))    # 预期 30（最大值在末尾）
    print(get_max(-5, -1, -9))  # 预期 -1（负数也成立）
    print(get_max(5, 5, 5))     # 预期 5（全部相等）

    print("== 练习 3 calculate_bmi ==")
    print(round(calculate_bmi(70, 1.75), 2))  # 预期 22.86

    print("== 练习 4 calculate_average ==")
    print(calculate_average([80, 90, 100]))  # 预期 90.0
    print(calculate_average([]))             # 预期 None
    print(calculate_average([5]))            # 预期 5.0（单元素列表）
    print(calculate_average([1.5, 2.5]))     # 预期 2.0（小数列表）
