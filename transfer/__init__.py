"""转轨学习成果文义核定工具包。

模块划分：
- store：五套标准资料的只读加载与工具自管文件的只追加读写
- lexicon：评语/教案文义规则词表（执行主体、独立程度、技能标签、修正语）
- parser：评语与教案段落解析为结构化条目
- evidence：证据线索归并、同项目重报识别、修正/补正链
- equivalence：课程目标改写后的能力等效判定
- planner：互斥抵扣、先修、同期开课约束下的补修路径枚举
- decisions：方案接受、回单追加、复评影响分析（决定只追加不覆盖）
"""

__all__ = [
    "store",
    "lexicon",
    "parser",
    "evidence",
    "equivalence",
    "planner",
    "decisions",
]
