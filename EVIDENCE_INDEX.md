# 工作台运行与复现

本仓库为 QuantSkills 社区项目，任务 TS202612070DFBE2。以下是本地 QuantStudio v0.1.36 和国内 PandaData 1.0.7 的历史验证记录。证据由本机保存和复核，未获平台验收或远程签章。

| 观察日期 | 工作台结果 | 绑定与脱敏回执 | 回读文件 |
|---|---|---|---:|
| 2026-10-24 | [10 个候选和 11 只观察](examples/buy/report.md) | [会话](platform_evidence/quantstudio/buy/session-excerpt.jsonl) · [回执](platform_evidence/quantstudio/buy/receipt.json) | 18 |
| 2026-10-26 | [新增 3 个减仓预警](examples/risk/report.md) | [会话](platform_evidence/quantstudio/risk/session-excerpt.jsonl) · [回执](platform_evidence/quantstudio/risk/receipt.json) | 18 |
| 2026-12-29 | [原任务与扩展研究](examples/sample_out/report.md) | [会话](platform_evidence/quantstudio/verify/session-excerpt.jsonl) · [回执](platform_evidence/quantstudio/verify/receipt.json) | 42 |

三个独立会话均绑定本地 Skill 版本 `5514fe164c8ade73ae249bd93d47c7e6362a2769`。该编号由本地创作服务生成。[v1.1.0](https://github.com/quantskills/skill-fund-quarterly-tracker/tree/v1.1.0) 对应 Git 提交 `27e19405c054eaba0e33988a36d290cf81c4c580`，共 27 个文件。主分支另附示例、复核脚本与脱敏证据，并在两份 README 中添加入口。实际运行使用原生会话绑定、表单渲染、bash 工具及工作台读取，没有调用对话模型或交易接口。三个会话共 78 份输出，其中 72 份确定性产物从本地授权缓存离线重算一致，另 6 份是运行记录。

[已加载技能](examples/screens/bound.png) · [参数面板](examples/screens/form-verify.png) · [完整页面示例](examples/sample_out/report.html) · [研究截图](examples/screens/study.png) · [账户对照](examples/screens/account.png)。可下载后直接打开示例 HTML。报告内股票和日期均为历史回放。

## 从结论回查数字

- [冻结判据](references/freeze.md)与[资金账户](examples/sample_out/windows.csv)检验最早十名。对照[全池事件](examples/sample_out/event_check.csv)时，请将累计复投收益与按季等权的事件均值分开。
- [研究顺序](references/extension.md)、[分组](examples/sample_out/research_groups.csv)、[同季差](examples/sample_out/research_spreads.csv)、[延迟比较](examples/sample_out/delay_compare.csv)。没有一项扩展改写冻结结论。
- [追加账户假设](references/decision.md)、[账户结果](examples/sample_out/decisions.csv)、[改变的名额与等比例少投入对照](examples/sample_out/decision_quarters.csv)、[提前退出](examples/sample_out/exit_summary.csv)。
- [49 项测试](platform_evidence/validation/tests.txt)、[表单](platform_evidence/validation/form.txt)、[注册](platform_evidence/validation/registry.json)及[交付包全表核对结果](platform_evidence/validation/compare.json)。完整验证用 117 批查询，其中 9 批在线、108 批复用本任务缓存。时间戳是研究获取时间，无法保证供应商在历史披露日已经入库。

## 在本地检查

完整克隆含标签的仓库后，在仓库根目录执行下列命令。第一条只依赖 Git 和 Python 标准库，核对源文件、会话、17 个公开结果文件与主表数字。第二条需要安装 [依赖](requirements.txt)。重取行情需要自行配置国内 PandaData 账号，见 [README](README.md)。

```bash
python3 -B platform_evidence/check_public.py
python3 -B -m unittest discover -s tests
```

任务附件单独交付。单包文件为 `TS202612070DFBE2_公募基金季报交易跟踪助手_v1.1.0.zip`，SHA-256 为 `4ad048a988eecd90835cc09a5941cfed615461bd2d1c8d38618d88ba42e8615c`。单包含完整源码、工作台结果、逐笔明细、复核程序和说明。公开仓库只选取报告及汇总表。两者均不包含登录信息、原始行情缓存、基金源数据集或私有运行目录。
