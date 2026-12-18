# ADC 安德鲁牙科连锁管理系统

安德鲁牙科连锁管理系统由员工管理网站和患者微信原生小程序组成。正式运行时，两端通过同一套 Django API 访问 PostgreSQL 数据。公开网站使用与正式模式相同的 React 页面、组件和交互流程，支持四类岗位快速切换。

| 材料 | 课程入口 |
| --- | --- |
| 公开管理网站 | [进入 ADC](https://dudu131515.github.io/adc-demo/) |
| 课程报告 | [Word](1602240102%20任志谋.docx) · [PDF](1602240102%20任志谋.pdf)，同版共 71 页 |
| 系统源码 | [ADC 项目目录](ADC/) · [对应开发提交](https://github.com/dudu131515/adc-dental-chain-test/commit/237a2c1db10098ac9d694035b41de713378ef808) |
| 双端操作演示 | [ADC 完整系统实操演示 MP4](<ADC 完整系统实操演示.mp4>) |
| 快速体验 | [地址、岗位账号和操作步骤](体验与使用说明.md) · [本地部署与数据库](ADC/specs/001-adc-system/quickstart.md) |
| 需求与验收 | [版本及验收记录](submission/README.md) · [系统需求和用例](ADC/specs/001-adc-system/spec.md) |

## 项目概况（2026-12-19）

- **微信小程序：已打通并可访问。** 患者端首页、预约、我的和费用单可在微信端打开，当前使用合成数据演示；正式提审前仍需完成生产数据库和真实微信登录配置。
- **微信小程序备案：已完成**（以微信公众平台记录为准）。
- **网站 ICP 备案：已通过。** 备案号 `豫ICP备2026065678号`，审核通过日期 2026-12-16。
- **阿里云轻量应用服务器：已购买并运行。** 杭州地域，2 核 2 GiB，40 GiB 云盘。
- **域名：已购买。** `renzhimou.cn` 状态正常。
- **部署截图与验证记录：** 下方直接附截图。

当时网站和小程序是一起去备案的，结果小程序先挤进去了，网站被挤到后面，硬生生拖了快一个月。最后小程序备案先成功，网站也在 2026-12-16 通过审核，拿到 `豫ICP备2026065678号`。

| 工信部备案提交短信 | 管局审核阶段（历史截图） | 审核通过短信 |
| --- | --- | --- |
| ![工信部备案提交短信](submission/deployment-2026-12-18/website-icp-submitted.jpg) | ![管局审核阶段](submission/deployment-2026-12-18/aliyun-icp-review.png) | ![ICP 备案通过短信](submission/deployment-2026-12-18/website-icp-approved.jpg) |

| 阿里云轻量应用服务器 | 域名 |
| --- | --- |
| ![阿里云轻量服务器运行中](submission/deployment-2026-12-18/aliyun-light-server.png) | ![域名状态正常](submission/deployment-2026-12-18/renzhimou-domain.png) |

| 小程序首页 | 小程序预约 | 小程序我的 |
| --- | --- | --- |
| ![小程序首页](submission/deployment-2026-12-18/miniprogram-home.png) | ![小程序预约](submission/deployment-2026-12-18/miniprogram-booking.png) | ![小程序我的](submission/deployment-2026-12-18/miniprogram-account.png) |

完整项目概况与截图说明：[项目概况](submission/deployment-2026-12-18/项目概况.md)。

公开演示暂由 GitHub Pages 提供，复用正式端的 React 页面、组件和业务流程；Django 与 PostgreSQL 的正式部署配置保留在 [ADC/deploy](ADC/deploy/README.md)。网站 ICP 备案已通过，正式 HTTPS 部署仍在收尾。

下一步：部署管理端与 HTTPS；小程序正式提审前切换生产数据库和真实微信登录。仓库内既有演示视频目录名保留了早期阶段名称，当前状态以本节为准。

## 演示路线

1. 打开管理网站，从顶部「切换岗位」体验总部管理人员、诊所主管、前台和牙医。
2. 先体验总部跨店排班，再以预约号串联患者预约、前台签到分椅、牙医接诊及收费。
3. 在经营总览核对营业收入、费用、成本和净利润。使用门店对比或智能经营顾问打开原报表及制度来源。
4. 在微信开发者工具导入原生项目，可完成患者预约、改期、取消、退金及诊疗费用单查询。

公开展示使用虚构业务数据。正式网站可在本地启动。微信小程序已打通并可访问（当前为合成数据的演示环境，正式提审前的生产数据库和真实微信登录仍在收尾）；网站 ICP 备案已通过。[使用说明](体验与使用说明.md)

## 仓库内容

- [ADC](ADC/) 包含 Django、PostgreSQL 初始化脚本、React 管理端、微信原生小程序、设计文档及规约。
- [submission](submission/) 提供版本与核查证据。
- [archive](archive/) 保留历次课程材料。
