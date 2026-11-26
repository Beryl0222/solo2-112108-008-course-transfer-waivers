# 融通课程转轨时的学习成果文义核定

转轨教务工作簿保存真实年度的课程要求、作品评语、抵扣约定和已入班回单。所有人名、编号和业务记录都是合成数据。

使用 Python 3.11 和标准库，资料文件采用 UTF-8。业务资料的格式记录在 [资料说明](资料说明.md)。

运行资料检查会读入记录、核对字段并显示各集合的条数。也可在后面指定单独的集合名。

```sh
python3 read_materials.py
python3 -m unittest discover -s tests -v
```

## 转轨文义核定工具（transfer 包）

`transfer/` 在不改动五套标准资料的前提下，提供转轨申请的完整处理链路：
评语五维文义解析（执行主体/独立程度/条件/产出对象/层次）、同项目重报与补正链、
按实际年度与方向的技能级等效判定、互斥抵扣与先修/同期冲突下的补修规划、
只追加不覆盖的回单写回与复评影响分析。设计说明见 [工具设计](doc/工具设计.md)。

标准库实现、Python 3.11；隔离模式运行测试：

```sh
python3 -I run_tests.py            # 全部单元与端到端测试
python3 -I run_tests.py -v
```

命令行（建议把工作数据复制到独立目录后用 `--data` 指向，原始 `data/` 保持只读）：

```sh
python3 -m transfer.cli --data <资料目录> equivalence <学号>
python3 -m transfer.cli --data <资料目录> plans <学号>
python3 -m transfer.cli --data <资料目录> accept <学号> --plan 0
python3 -m transfer.cli --data <资料目录> transcript <学号>
```

工具自管的教师确认与决定旁注写在 `<资料目录>/transfer_work/`，
exchange 回单与补交评语只向标准 JSONL 追加，历史决定永不覆盖。
