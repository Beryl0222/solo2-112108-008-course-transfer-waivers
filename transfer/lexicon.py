"""文义核定规则词表。

只依赖标准库，面向资料说明中出现的合成评语风格设计；规则全部显式声明，
两校可在不改代码的情况下扩充词表。解析的五个业务维度：
执行主体(actor)、独立程度(independence)、条件(condition)、产出对象(skill)、
层次(level)，并区分“学生自己完成”与“课堂只观摩/协助”。
"""
from __future__ import annotations

import re

# ---- 技能标签：目标课程能力的最小不可分单元 ----
SKILLS = {
    "OBSERVE": "观察/临摹",
    "COMPOSE": "构图",
    "READ_DRAWING": "读图",
    "SCALE_DRAWING": "按比例独立制图",
    "EXPLAIN_LINE": "口头解释关键线段",
    "MEASURE": "独立复测多个位置",
    "ERROR_EXPLAIN": "解释误差原因",
    "CONDITION": "记录测量条件",
    "MAKE_MODEL": "独立试做模型/样件",
    "DELIVER": "实训室独立交付",
    "GROUP_BOOK": "小组图册/集体产出",
}

# 技能匹配规则，按优先级排列；同一小句可命中多个标签
# 每项为 (标签, 正则片段, 命中时默认的主体提示)
SKILL_PATTERNS: list[tuple[str, str]] = [
    ("READ_DRAWING", r"读图|读取"),
    ("SCALE_DRAWING", r"按比例绘图|出图|绘制|画了成图|据图临摹|绘图|成图|画好比例"),
    ("EXPLAIN_LINE", r"讲解|口头解释|解释关键线段|口头讨论.{0,4}比例|讨论过比例|解释.{0,4}比例"),
    ("MEASURE", r"复测|复量|量了三处|复测三个位置|测量|复测了"),
    ("ERROR_EXPLAIN", r"误差说明|解释.{0,8}误差|误差原因|写明.{0,8}误差|视差|解释了误差"),
    ("CONDITION", r"测量条件|复测条件|接触方向|接触条件|记录.{0,4}条件|写条件|写明.{0,6}条件|记录复测"),
    ("MAKE_MODEL", r"纸模型|试做|制样"),
    ("DELIVER", r"独立交付|交付"),
    ("OBSERVE", r"临摹|观察"),
    ("COMPOSE", r"构图"),
    ("GROUP_BOOK", r"图册|小组提交|小组.{0,4}整理|组员整理"),
]

# ---- 执行主体线索 ----
# 明确的他人/集体主语
OTHER_ACTOR_PATTERNS = [
    r"老师", r"教师", r"组员", r"同组成员", r"小组",
]
# 学生本人线索
SELF_CUES = ["独立", "自己", "本人", "独自"]
# 观摩/协助线索（只能算参与，不能算独立产出）
OBSERVE_CUES = ["观察同组", "观摩", "旁听"]
ASSIST_CUES = ["协助", "帮忙", "配合", "讨论过", "互查"]
# 教师介入线索（降低独立层次）
GUIDED_CUES = ["老师画好", "老师标注", "在老师", "教师标注", "据图临摹"]
# 否定/缺失线索
NEGATION_PATTERN = r"没留|没有留|未记录|没记录|未说明|没说明|不能|无法"
# 修正/补正线索：命中后该评语是对旧记录的更正，需沿链重算
AMEND_PATTERN = r"补正|更正|修正|改为|实际为|才是"
# 补交线索：另一份独立证据，不替代旧记录
SUPPLEMENT_PATTERN = r"补交|补一份|另一张|另一份|补充提交"

# ---- 层次判定阈值词 ----
LEVEL_SOLO = "solo"            # 学生独立完成
LEVEL_ASSISTED = "assisted"    # 在教师介入/互查下完成
LEVEL_PARTICIPATED = "participated"  # 仅观摩/协助/讨论
LEVEL_GROUP = "group"          # 小组集体产出，不归个人独立成果

# 小句切分：中文逗号、分句、句号
CLAUSE_SPLIT = re.compile(r"[，；。、,;]")
# 学生称谓：小X（如小钟）或二字中文名（配合下方语境筛选）
ALIAS_PATTERNS = [
    re.compile(r"小[一-鿿]"),
    re.compile(r"[一-鿿]{2}"),
]
# 常见非人名词，避免被误当学生称谓
ALIAS_STOPWORDS = {
    "老师", "教师", "组员", "同组", "小组", "学生", "本人",
    "误差", "比例", "构图", "条件", "视差", "游标", "练习页",
    "作品周", "图册", "长边", "成图", "实物", "实训",
    "三处", "临摹", "尚可", "接触", "方向", "说明", "口头",
    "作品", "校园", "材料", "入门", "纸模",
    "独立", "自己", "独自", "复量", "复测", "据图", "写明",
    "读图", "出图", "讲解", "试做", "记录", "解释", "观察",
    "协助", "讨论", "测量", "绘制", "临摹",
}
# 姓名后紧跟这些词时才把二字片段当姓名候选
NAME_FOLLOW = re.compile(
    r"^(?:"
    r"独立|自己|本人|独自|复量|复测|出图|读图|临摹|讲解|试做|"
    r"写明|画了|量了|据图|按比|独立读"
    r")")
# 句首姓名（片段后在 4 字内出现动作词）
NAME_HEAD_ACTION = re.compile(r"^[一-鿿]{0,4}(?:独立|复量|复测|读图|出图|量了)")
# “X 为/是 他人”句式：他人是动作的实际执行者
OTHER_PREDICATE = re.compile(r"(?:为|是)\s*(?:组员|同组成员|老师|教师|小组)")


def compile_skill_patterns() -> list[tuple[str, re.Pattern[str]]]:
    return [(tag, re.compile(pattern)) for tag, pattern in SKILL_PATTERNS]


def is_negated(clause: str) -> bool:
    return re.search(NEGATION_PATTERN, clause) is not None


def is_amendment(text: str) -> bool:
    return re.search(AMEND_PATTERN, text) is not None


def is_supplement(text: str) -> bool:
    return re.search(SUPPLEMENT_PATTERN, text) is not None
