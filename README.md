# ADC 安德鲁牙科连锁管理系统

《系统分析与设计》课程项目 · 任志谋 · 学号 1602240102 · 信息管理与信息系统 2401 班

本项目包括员工管理网站和患者微信原生小程序。两端正式模式共用 Django API 和 PostgreSQL 业务数据。课程演示使用合成资料和模拟资金。

| 材料 | 入口 |
| --- | --- |
| 网站公开演示 | [ADC 管理端](https://dudu131515.github.io/adc-demo/) |
| 课程报告 | [PDF 阅读版](1602240102%20任志谋.pdf) · [Word 可编辑版](1602240102%20任志谋.docx)，同版各 73 页 |
| 全部源码 | [ADC 项目目录](ADC/) · [最终开发版本](https://github.com/dudu131515/adc-dental-chain-test/commit/ccdbec2be2e1977b0d9b27d387f21714af7c1dc5) |
| 小程序演示 | [双端操作录像](<ADC/小程序备案中（网站ICP备案未完成）/ADC 双端操作演示.mp4>) · [最终界面补充短片](<ADC/小程序备案中（网站ICP备案未完成）/ADC 最终版本功能补充演示.mp4>) |
| 使用与运行 | [双端使用说明](ADC/使用说明.md) · [本地启动与数据库](ADC/specs/001-adc-system/quickstart.md) · [微信开发者工具](ADC/mini-program/README.md) |
| 验收材料 | [本轮提交说明](submission/README.md) · [需求、界面与证据对应](ADC/docs/verification/adc-submission-mapping.md) |

## 教师演示路线

1. 打开公开演示。顶部可切换总部管理人员、诊所主管、前台和牙医。系统管理员在「更多身份」，为附加管理权限。
2. 总部由「门诊运营」查看跨店排班，前台在「预约日历」选择候选空档，再到「患者与诊疗」核对预约和本店就诊摘要。
3. 前台签到并分配牙椅，牙医在接诊队列核对过敏并记录诊疗。结束后，前台在「收费与日结」开单、模拟收款和对账。
4. 总部在「经营与配置」查看经营总览、门店对比及绩效。经营智能助手可输入问题并打开同次查询的原报表。
5. 患者端请用微信开发者工具导入 `ADC/mini-program`，连接本地合成库。也可先观看录像，核对两端同一预约号与小程序本人费用单。

公开演示复用正式 React 页面和导航，操作留在当前浏览器演示会话。实际模型调用的验证记录见[专用合成库 DeepSeek 联调](ADC/docs/verification/task09-ai-live.md)。网站 ICP 备案、微信体验版合法 HTTPS 域名及真机联验尚待完成。

## 仓库结构

- [ADC/](ADC/) 包含 React、微信原生小程序、Django API、PostgreSQL SQL、设计图源和 Spec Kit 规约。
- [submission/](submission/) 包含最终同步、复核和运行边界。
- [archive/](archive/) 保留已有历史提交资料。
