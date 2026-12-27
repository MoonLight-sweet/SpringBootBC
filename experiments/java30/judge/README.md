# Java错题离线核验

　　本工具用JDK 25与Python 3.11及以上版本运行。它按本轮提供的测试用例检查模型代码，不替代错误位置、原因、建议和知识点的内容评分。系统不会代替评分人填写人工复核信息。

## 使用方法

　　在包含cases.jsonl和blind.json的目录中运行下列命令。可用--cases、--blind和--out更换输入、输出位置。不同批次请指定不同输出目录。

    python -B judge/selftest.py
    python -B judge/verify_java.py --reference
    python -B judge/verify_java.py --blind blind.json --workers 3

　　题目文件按case_id关联，每题tests为含input和expected的对象数组。盲化结果提供blind_id、case_id及response。两者均可采用JSON数组或逐行JSON。参考答案核验结果写到reference子目录。正式运行按盲编号产生results.csv及results.jsonl。相同程序与相同测试集只运行一次，保留各自盲编号和代码摘要。

## 结果解释

（1）code_runs为1表示修正版可编译且所有给定输入运行成功、输出均与预期相同。换行符统一后允许末尾一个换行，其他空格和额外说明均不忽略。

（2）code_runs为0表示编译失败、运行异常或至少一个输出不匹配。记录在首个失败用例处停止。

（3）留空表示没有唯一的完整Main程序、请求失败、代码超出允许范围、运行超时、资源受限或核验环境异常。汇总时单列原因和覆盖率，不能按通过或失败计入正确率。

（4）只提取correctCode或回复中可唯一识别的Java程序，不补写代码，不修改类名。只允许单一Main类，仅开放基础计算、常用集合、标准输入输出等有限调用。JDK语法树检查在编译前进行，编译时关闭注解处理，编译后再检查字节码所用类和方法。运行进程使用独立临时目录、最小环境变量、48MB最大堆、每个输入4秒及每个输出流16KB上限。该方式适用于本轮简单教学程序，不提供操作系统级隔离，不应用于执行任意上传代码。
