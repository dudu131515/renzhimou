# 任志谋 课程提交仓库

学号 `1602240102`，信息管理与信息系统 2401 班。

本仓库提交《系统分析与设计》课程项目 **ADC 安德鲁牙科连锁管理系统** 的课程报告与项目源码。项目中的人员、预约、资金与经营数据均为合成数据或模拟结果，仅用于课程演示。

## 课程材料入口

| 材料 | 位置 |
| --- | --- |
| 课程报告（Word） | [`1602240102 任志谋.docx`](1602240102%20任志谋.docx) |
| 课程报告（PDF） | [`1602240102 任志谋.pdf`](1602240102%20任志谋.pdf) |
| 项目源码 | [`ADC/`](ADC) |
| 本轮提交说明与任务进度 | [`submission/README.md`](submission/README.md) |
| 上一轮提交原件 | [`archive/原提交文件/`](archive/原提交文件) |

课程报告正文为《安德鲁牙科连锁系统分析与设计（最终提交版 · 双端演示补充）》，共 69 页。PDF 由同一份 Word 导出，内容与 Word 一致。

## 源码结构 `ADC/`

| 目录 | 内容 |
| --- | --- |
| [`ADC/web`](ADC/web) | React 管理网站：工作台、排班与预约日历、患者档案、诊疗、收费与日结、经营管理与配置 |
| [`ADC/web/demo`](ADC/web/demo) | 同一套前端的 GitHub Pages 演示模式（模拟 API + 合成数据） |
| [`ADC/mini-program`](ADC/mini-program) | 患者端微信原生小程序：首页、预约、本人资料、预约金记录、诊疗费用单 |
| [`ADC/backend`](ADC/backend) | Django API：权限、业务事务、PostgreSQL 数据访问与自动化测试 |
| [`ADC/usecase`](ADC/usecase) | 课程报告各版本、业务母本、图源与同源 PostgreSQL 脚本 |
| [`ADC/specs`](ADC/specs) | 系统需求规约、技术方案、API 契约与任务追踪 |
| [`ADC/docs`](ADC/docs) | 提交对应关系、验证证据、评审记录与展示素材 |
| [`ADC/deploy`](ADC/deploy) | 体验环境配置与 Linux 部署说明 |
| [`ADC/小程序备案中（网站ICP备案未完成）`](<ADC/小程序备案中（网站ICP备案未完成）>) | 双端操作演示视频 |

运行方法、样例账号与验收路线见 [`ADC/使用说明.md`](ADC/使用说明.md) 与 [`ADC/specs/001-adc-system/quickstart.md`](ADC/specs/001-adc-system/quickstart.md)。

## 演示地址

无需登录的公开演示：**<https://dudu131515.github.io/adc-demo/>**

演示模式与正式管理端共用同一套 React 页面、组件、导航和业务操作流程，只是把 Django API 换成浏览器内的模拟 API 与合成数据。演示操作在当前页面会话内有效，刷新后恢复初始合成数据。

| 入口 | 说明 |
| --- | --- |
| 预约日历 / 患者档案 | 门诊运营 → 预约日历；患者与诊疗 → 患者档案，查看合成预约 `ADC-DEMO-011` |
| 接诊与过敏核对 | 切换为牙医身份 → 患者与诊疗 → 诊疗 |
| 收费与日结 | 前台身份 → 收费与日结 → 日结对账 |
| 排班与基础资料 | 总部管理人员身份 → 门诊运营 / 经营与配置 |
| 经营智能助手 | 总部身份 → 经营与配置 → 经营智能助手 |

用例与页面的逐条对应关系见 [`ADC/docs/verification/adc-submission-mapping.md`](ADC/docs/verification/adc-submission-mapping.md)。

## 说明

- 源码目录同步自开发仓库 `dudu131515/adc-dental-chain-test` 的提交 `92dfa75`（`Implement scheduling and master data management for tasks 03 and 04`）。
- 同步时排除了 `node_modules`、`dist`、`__pycache__`、虚拟环境、`.env` 与本地日志等构建产物和私有配置；`deploy/.env.example` 为不含真实密钥的配置模板。
- 本轮各任务的真实完成状态见 [`submission/README.md`](submission/README.md)（任务 01–04 待验收，任务 05–10 未开始）。
