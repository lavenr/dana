"""练习.py — Python 基础练习题草稿（历史遗留，非测试代码）。

用途：
    早期学习 Python 时写的练习片段（字符串比较、条件判断、循环等），
    绝大部分代码被注释掉了，保留仅作记录。

说明：
    不属于自动化测试资产，不影响任何用例执行。
"""

# string = "123"
# string1 = '1234'
#
# print({string}=={string1})
# print({string}!={string1})
# print(f"'{string1}' == '{string1}': {string1 == string1}")
#
# name = "Python"
# print(f"name.lower() == 'python':{name.lower()=='python'}")
# print(f"name.lower() == 'PYTHON':{name.lower()=='PYTHON'}")

# age =18
# if age <4:
#     price=0
# elif age <18:
#     price=5
# else:
#     price=10
# print("Your admisson cost is $"+str(price)+".")

# alien_color = 'red'
# if alien_color == 'red':
#     print(5)
# if alien_color == 'green':
#     print("no,you have noting")

# if alien_color == 'green':
#     print(5)
# else:
#     print(10)

# if alien_color == 'green':
#     dianshu=5
# elif alien_color == 'yellow':
#     dianshu=10
# else:
#     dianshu=15
# print('你的点数'+str(dianshu)+".")

# age =25
# if age<2:
#     print('is baby')
# elif age<4:
#     print('学走路')
# elif age<13:
#     print('儿童')
# elif age<20:
#     print('青少年')
# elif age<65:
#     print('成年人')
# else:
#     print("老东西")
#
# favorite_fruits = ['apple', 'banana', 'orange']
# if 'apple' in favorite_fruits:
#     print('you really like apple')
# if 'oo' in favorite_fruits:
#     print('you really like oo')
money = 5000000
name= ''
"""要求客户输入姓名"""
name = input('请输入你的姓名:')
#定义一个查询余额函数
def check(show_header):
    """显示当前余额"""
    if show_header:
        print("-------查询余额-----------")
    print(f"你好,{name},你当前余额为：{money}元")


#定义存款函数
def save(num):
    """存款操作"""
    global money   #声明要修改为全局变量
    money += num
    print("--------存款---------")
    print(f"{name},你好，你存款{num}元成功")
#调用save函数查询余额
    save(False)
#定义取款函数
def main():
    print("--------主菜单---------")
    print(f"{name},您好，欢迎来到")
#主菜单函数





































