<div align="center">

<a id="top"></a>

# <picture><source media="(prefers-color-scheme: dark)" srcset="./brand/logo-dark-title.svg"><img src="./brand/logo-title.svg" width="32" alt=""></picture> Tick Stock Panel

**自托管 · 零运维 · 核心能力全部开放成接口的可扩展 A 股量化工作台**

[![官网](https://img.shields.io/badge/%E5%AE%98%E7%BD%91-tsp.shy313.com-8B5CF6?style=for-the-badge&labelColor=181717&logo=googlechrome&logoColor=white)](https://tsp.shy313.com/)

<a href="https://trendshift.io/repositories/64327?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-64327" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/64327" alt="shy3130%2Ftick-stock-panel | Trendshift" width="250" height="55"/></a>
<a href="https://trendshift.io/repositories/64327?utm_source=trendshift-badge&amp;utm_medium=badge&amp;utm_campaign=badge-trendshift-64327" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/64327/daily?language=TypeScript" alt="shy3130%2Ftick-stock-panel | Trendshift" width="250" height="55"/></a>

[![Build: Docker CI](https://github.com/shy3130/tick-stock-panel/actions/workflows/docker.yml/badge.svg)](https://github.com/shy3130/tick-stock-panel/actions/workflows/docker.yml) [![Test: Backend + Frontend](https://github.com/shy3130/tick-stock-panel/actions/workflows/ci.yml/badge.svg)](https://github.com/shy3130/tick-stock-panel/actions/workflows/ci.yml) [![GitHub stars](https://img.shields.io/github/stars/shy3130/tick-stock-panel?style=social)](https://github.com/shy3130/tick-stock-panel/stargazers)

[![TSP 工作台 MIT](https://img.shields.io/badge/TSP_Workbench-MIT-7C65A8?style=flat-square)](./LICENSE) [![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white "当前支持标准 CPython 3.11 至 3.14")](https://www.python.org/) [![Node 20+](https://img.shields.io/badge/Node.js-20+-339933?style=flat-square&logo=nodedotjs&logoColor=white)](https://nodejs.org/) [![React 18](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/) [![Polars 1.44](https://img.shields.io/badge/Polars-1.44-6f42c1?style=flat-square)](./backend/pyproject.toml)

[赞助商](#sponsors)　 [为什么做 TSP](#why-tsp)　 [核心功能](#features)　 **[快速开始](#quick-start)**　 [界面预览](#screenshots)　 [整体架构](#architecture)　 [扩展与导入](#extensions)　 [AI 接入](./docs/ai-integration.md)　 [交流群](#community-group)

</div>

---

<a id="sponsors"></a>

## 赞助支持

<p align="center">
  <a href="https://modelgo.ai/?utm_source=tick-stock-panel&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=tick-stock-panel&amp;ad_group_id=readme" target="_blank" rel="noopener noreferrer">
    <img src="docs/sponsors/modelgo-banner-zh.png" alt="ModelGo — 一个 API Key，畅用全球好模型。DeepSeek V4.1 Flash 1214 注册享 5 折，首充最高奖励 25 美元" width="100%">
  </a><br>
  <strong>感谢 <a href="https://modelgo.ai/?utm_source=tick-stock-panel&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=tick-stock-panel&amp;ad_group_id=readme">ModelGo</a> 赞助本项目！</strong> ModelGo 是一站式 AI 模型聚合平台，一个 API Key 即可调用 Claude、GPT、Gemini、DeepSeek 等热门模型和最新的图片、语音、视频多模态模型。兼容 OpenAI 和 Anthropic 协议，无缝接入 Claude Code、Codex、Cursor 等工具。服务可用性 99.99%，提供 7×24 小时技术支持。调用费用逐笔可查，提供可视化看板，支持预算与消费上限管理。🎁 <strong><a href="https://modelgo.ai/?utm_source=tick-stock-panel&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=tick-stock-panel&amp;ad_group_id=readme">注册即享 DeepSeek V4.1 Flash 1214 最新版 5 折，首次充值最高还可享 25 美元奖励&nbsp;→</a></strong>
</p>

<p align="center">
  <a href="https://modelflare.dev/sign-up?partner=CFYSN0AM2APC" target="_blank" rel="noopener noreferrer">
    <img src="docs/sponsors/modelflare_banner_zh.png?v=1" alt="Modelflare — 低成本接入 GPT、Claude、Gemini、Grok 及 40+ 图片/视频模型" width="100%">
  </a><br>
  <strong>感谢 <a href="https://modelflare.dev/sign-up?partner=CFYSN0AM2APC">Modelflare</a> 赞助本项目！</strong> 由美国 Havenbyte LLC 运营，满血稳定不掺水，低成本接入 GPT、Claude、Gemini、Grok 及 40+ 图片/视频模型。指定 OpenAI 分组提供 65% / 75% / 85% 每日缓存命中率保障。单笔充值 US$20 解锁 GPT 0.015x，US$50 解锁 Claude 0.1x。支持大陆正规商务合作。<strong><a href="https://modelflare.dev/sign-up?partner=CFYSN0AM2APC">专属链接注册&nbsp;→</a></strong>
</p>

<p align="center">
  <a href="https://www.runninghub.ai/zh-cn/call-api?source=github&inviteCode=edt5wh7c" target="_blank" rel="noopener noreferrer">
    <img src="docs/sponsors/runninghub-banner-v8.svg?v=2" alt="RunningHub API — 一个 API Key 直连 400+ 主流大模型" width="100%">
  </a><br>
  <strong>本项目由赞助商 <a href="https://www.runninghub.ai/zh-cn/call-api?source=github&amp;inviteCode=edt5wh7c">RunningHub</a> 提供支持</strong> · 一个 API Key 直连 400+ 主流大模型 · <strong><a href="https://www.runninghub.ai/zh-cn/call-api?source=github&amp;inviteCode=edt5wh7c">立即免费测试&nbsp;→</a></strong>
</p>

<p id="x6-ai" align="center">
  <a href="https://console.x6.ai/register?code=tuSkEebA" target="_blank" rel="noopener noreferrer">
    <img src="docs/sponsors/x6-ai-banner-zh.png" alt="x6.ai · 一个 Key 直连 100+ 模型 · ¥33 包月" width="100%">
  </a><br>
  <strong>合作伙伴 x6.ai</strong> · 一个 Key 直连 Claude、GPT、Gemini、Grok 及国产主流模型等 100+ 模型，缓存命中率保底 91%。<br>
  专用客户端一键下载登录，免配置。会员 US$5/月起，支持支付宝、Visa 和万事达卡。<br>
  <strong><a href="https://console.x6.ai/register?code=tuSkEebA">专属链接注册，领 8 折、9 折优惠券&nbsp;→</a></strong>
</p>

---

<a id="project-scope"></a>

> [!IMPORTANT]
> **TSP 面向本地量化学习与研究。** 项目走独立的研究工作台路线，不对标同花顺、通达信等投资及看盘软件。AI 助手用于取数、分析和策略研究，产品范围不含 AI 荐股与涨停预测。行情数据可通过插件接入第三方来源。

<a id="why-tsp"></a>
<a id="-为什么做-tsp"></a>

## 为什么做 TSP

| 做本地量化时常遇到的问题 | TSP 的做法 |
| --- | --- |
| 换行情源要重写取数脚本 | 日 K、分钟 K、实时行情和除权因子可分别切换数据源。 |
| 策略筛选、回测和监控分散在多个工具里 | 在同一个工作台定义策略、复核回测结果，并把策略用于监控。 |
| 盘中异动要靠人一直盯 | 集中查看竞价和盘中异动，规则命中时可通过弹窗、语音或飞书收到提醒。 |
| 查数据、写策略要在多个页面间来回切换 | 用 AI 助手查本地行情、起草策略和运行回测，工具调用记录可展开核对。 |
| 想把工作台接进自己的脚本或 AI 工具 | 通过 Open API 或 MCP，按权限访问行情、策略和回测。 |
| 想把研究数据和策略留在自己的机器上 | Docker 可部署整套工作台，行情、策略和配置存放在本地。 |

<a id="screenshots"></a>
<a id="-界面预览"></a>
<a id="工作台预览"></a>
<a id="工作台"></a>

## 界面预览

<!-- 宽度按各截图的宽高比换算，使预览等高。 -->
<table width="100%" aria-label="界面预览">
  <tr>
    <td width="50%" align="center" valign="top">
      <strong>首页</strong><br>
      <a href="./screenshots/看板.png"><img src="./screenshots/看板.png" width="94.7%" alt="首页看板，展示指数、板块热度和盘中监控"></a>
    </td>
    <td width="50%" align="center" valign="top">
      <strong>策略</strong><br>
      <a href="./screenshots/策略.png"><img src="./screenshots/策略.png" width="98.8%" alt="策略页截图"></a>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <strong>回测</strong><br>
      <a href="./screenshots/回测.png"><img src="./screenshots/回测.png" width="98.8%" alt="回测页，展示净值曲线、回撤和成交记录"></a>
    </td>
    <td width="50%" align="center" valign="top">
      <strong>概念分析</strong><br>
      <a href="./screenshots/概念分析.png"><img src="./screenshots/概念分析.png" width="100%" alt="概念板块页，展示盘中轮动曲线、切换强度和涨跌排行"></a>
    </td>
  </tr>
</table>

首页截图使用演示行情。 [浏览全部界面](./screenshots/README.md)

<a id="features"></a>
<a id="-核心功能"></a>
<a id="工作台能力"></a>
<a id="在工作台做什么"></a>

## 核心功能

### 自由扩展

日 K、分钟 K、实时行情和除权因子可分别选择数据源。扩展表支持定时拉取、历史回补和 API 写入，字段可供信号、因子及回测使用。在「设置 → 导入与备份」安装数据源和页面插件，导入策略、信号、因子与图表指标。扩展页面可以和内置页面一起分组、排序。[数据源配置](./docs/configuration.md) · [扩展与导入](#extensions)

### 二次开发

用 **Page Pack SDK** 开发自有页面，复用工作台的行情接口和公共个股详情，打包上传后刷新即可使用。源码扩展可注册路由和导航，在个股详情、自选页等已开放的插槽添加组件。后端支持注册独立接口、启动钩子和通知格式化器，也可以编写自定义仓位策略。[页面 SDK](./docs/page-sdk.md) · [二次开发指南](./docs/secondary-development.md)

脚本和外部 AI 可通过 **Open API 或 MCP** 按权限读取行情、查询策略和提交回测。[AI 接入指南](./docs/ai-integration.md)

### 自研 Tivelo 引擎

- **Tivelo Data** 负责采集、校验和发布数据版本，可把日 K 与复权因子固定为快照，供策略复跑和归档研究使用。[数据引擎](./packages/tivelo-data/README.md)
- **Tivelo Backtest** 为工作台的日线、分钟策略和组合回测提供撮合与记账，按 A 股 T+1、涨跌停和交易费用等约束模拟成交。[回测引擎](https://pypi.org/project/tivelo-backtest/0.1.0a8/)

两个引擎都提供 Python 库和命令行入口。工作台普通回测支持前复权和后复权，启用并授权 Tivelo Pro 后，A 股日线策略和支持历史回放的分钟策略还可直接选择动态复权。[快照回测](./docs/engine-platform/workbench-research-jobs.md#用本地日k生成快照并回测) · [动态复权](./docs/engine-platform/workbench-research-jobs.md#动态复权扩展)

### 策略研究与盘中使用

| 功能 | 支持的操作 |
| :--- | :--- |
| 🔀 **能力路由矩阵** | 6 类数据集按源声明能力独立路由——换源不换口径,指标与回测结果不变 |
| 🧬 **单一 enriched 口径** | 只存 15 列基础数据、现算 68 列指标信号;策略 → 回测 → 监控 → 复盘吃同一份数据 |
| 📁 **文件型零运维存储** | Parquet + DuckDB,单容器零外部数据库,数据 100% 落在本地 |
| 🔁 **回测 = 实盘同路径** | 策略执行只此一条 `StrategyEngine.run`;分钟策略逐日回放 +「当日已知」纪律,杜绝未来函数 |
| 🛡️ **稳健参数筛选** | 参数按 K 段折外稳健分(0.6×中位+0.4×最差)排名而非样本内得分:主目标白名单 + 最小交易数门槛 + Top-20 全窗退化率 + 冠军收敛/高原判据;滚动样本外检验每折重优化防过拟合,冠军/最新折参数一键应用到策略 |
| 🛡️ **策略守护** | 发布的策略自动落基线,每日用新数据 K 段真实回测复验:退化自动判定 健康/观察/退役(交易数枯竭即退役),连续观察告警;退役只标记不删档,支持任意策略手动入护(尾随参考基线)。冠军按稳健分(中位+最差折)选出并做权重精调;健康冠军间低相关(日收益 Pearson≤0.7)可一键生成组合策略并入护;实验室战报聚合守护/挖掘/名额,挖掘名额满时新候选等位 |
| 🏛️ **网关居中的开放单体** | 面板密码会话与 Token 网关双通道并行;65 端点契约快照 + CI 守护,SSE 事件流与 MCP 平等开放 |
| 🚀 **重活进程隔离** | 回测跑在 spawn worker 子进程,刷新/切页重连不丢任务,主服务永不被计算卡住 |

### 核心域 / 扩展域边界

按「**数据与语义的归属 + 依赖箭头方向**」划分,而非页面外观:

|                     | 内容                                                                                                                   | 划线依据                                  |
| :------------------ | :--------------------------------------------------------------------------------------------------------------------- | :---------------------------------------- |
| **核心域 · 8**      | 数据底座 / 能力路由 / 订阅锚点(自选) / 策略与回测 / 因子与挖掘 / 环境数据生产 / 监控推送管道 / 扩展数据存储 + 认证配置 | 被多个模块消费其数据与语义,自身不依赖外围 |
| **扩展域 · 5 通道** | 数据源插件 · 扩展数据表 · 自定义策略/信号 · 页面扩展(单文件源码 + 运行时页面插件) · 后端 custom 模块                       | 只消费核心契约,可整体替换/移除而不伤核心  |

设置 → 菜单设置里每个页面带 `核心 / 扩展` 架构徽标与 `内置 / 自定义 / 扩展` 类型徽标;11 个官方页面(概念/行业/个股/财务分析、监控中心、异动、持仓提醒、模拟盘、信号库、复盘、连板梯队)已全部落地为 `frontend/src/custom/<ns>/extension.tsx` **单文件扩展** —— 删除目录即卸载、复制目录即导入;例如监控中心页面可换,规则引擎与推送管道属核心照常运行。新装默认隐藏这些扩展页面(菜单设置一键开启),老用户升级自动保持原菜单位置与排序。免宿主重建的运行时分发走**页面插件**(设置 → 页面插件,契约见 [docs/page-sdk.md](./docs/page-sdk.md))。详见 [docs/open-platform-plan.md](./docs/open-platform-plan.md)。

### 关键机制

| 机制                 | 说明                                                                                                                                                                                                                     |
| :------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **能力路由矩阵**     | 各数据集按源声明能力独立路由,注册表集中定义、可扩展:TICKFLOW 档位探测(None/Free/Starter/Pro/Expert)+ 插件源能力声明,fail-closed(声明 `pct_unit` 未声明即拒)。同一数据集可随时换源,指标与回测口径不变                     |
| **财务多源合并**     | 按 `(symbol, period_end)` 报告期累积,多源取并集、逐列按公告日取最新(PIT);公告前一律空值,绝不填 0                                                                                                                         |
| **非路由数据集直连** | 龙虎榜/盘前风向标/交易日历等 fuyao 专有能力不进路由矩阵,由独立服务直连消费——按日 JSON 缓存(历史不可变)、交易日回退、四态降级                                                                                             |
| **回测执行隔离**     | 回测在 spawn worker 子进程运行,持久 run ID,刷新/切页重连不丢任务;子进程结果消息经锁保护回传                                                                                                                              |
| **开放网关**         | Token 通道与面板密码会话并行互不影响:网络门禁(默认仅本机/内网, `API_TOKEN_LOCAL_ONLY=0` 放开) → 认证 → 六档 scope 校验 → 每 Token 滑动窗口限流(默认 120 次/分,O(1) 内存)→ 放行;管理面(数据同步/表结构/设置)永不开放给 Token                                                         |
| **事件总线**         | 进程内发布/订阅(慢消费者丢旧保新,广播失败不反噬主流程),告警落盘唯一入口已挂接;SSE 流按票据 scope 过滤,票据一次性 60 秒过期                                                                                               |
| **交易日探针**       | fuyao 交易日历(确定性,含调休)→ tickflow 全市场行情时间戳探针(OR 语义)→ 工作日兜底;节假日自动停掉实时轮询与分钟增量,零无效请求                                                                                            |
| **扩展自动发现**     | 后端 `app/custom/<包>/` 启动时自动发现、注册独立路由(版本不符或 setup 失败即隔离跳过);前端 `src/custom/<ns>/extension.tsx` 单文件即完整扩展(组件+路由+导航),构建时自动挂载 —— 删除目录即整体卸载、复制目录即导入;运行时分发走**页面插件**(上传即挂载,免重建宿主) |

### 技术栈

| 层           | 选型                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| :----------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **后端**     | ![Python](https://img.shields.io/badge/Python_3.11+-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) ![Pydantic](https://img.shields.io/badge/Pydantic_v2-E92063?logo=pydantic&logoColor=white) APScheduler · sse-starlette                                                                                                                                                                                                                                                                       |
| **数据**     | ![Polars](https://img.shields.io/badge/Polars-CD882D?logo=polars&logoColor=white)（计算）· ![DuckDB](https://img.shields.io/badge/DuckDB-FFF100?logo=duckdb&logoColor=black)（查询）· Parquet（存储）                                                                                                                                                                                                                                                                                                                                                                     |
| **回测**     | 自研仓位模拟引擎(T+1/费用/滑点/分钟回放)· vectorbt(部分路径)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| **数据源**   | [TickFlow](https://tickflow.org/auth/register?ref=V3KDKGXPEA) 官方 SDK · fuyao(同花顺 REST) · [TdxQuant](https://help.tdx.com.cn/quant/)(通达信量化,实时/五档/日K/复权/分钟) · 插件化扩展(YAML 自定义源)                                                                                                                                                                                                                                                                                                                                                                              |
| **AI**(可选) | ![OpenAI兼容](https://img.shields.io/badge/OpenAI兼容-412991?logo=openai&logoColor=white) Chat Completions 与 Responses 双协议 · DeepSeek / 通义 / Ollama 等 · 策略生成 / 报告 / **对话助手**(助手依赖工具调用能力, 需 OpenAI 兼容接口)                                                                                                                                                                                                                                                                                                     |
| **MCP**      | [mcp-server](./mcp-server/README.md)(官方 SDK 2.x, stdio) — 12 工具按 scope 暴露,权限裁决复用开放网关                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **前端**     | ![React 18](https://img.shields.io/badge/React_18-61DAFB?logo=react&logoColor=black) ![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white) ![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white) ![Tailwind](https://img.shields.io/badge/Tailwind-06B6D4?logo=tailwindcss&logoColor=white) Tanstack Query · [Lightweight Charts](https://www.tradingview.com/lightweight-charts/)(TradingView 开源) · ![ECharts](https://img.shields.io/badge/ECharts-AA344D?logo=apacheecharts&logoColor=white) · dnd-kit |
| **部署**     | ![Docker](https://img.shields.io/badge/Docker_单容器-2496ED?logo=docker&logoColor=white) 两阶段构建,前端 dist 拷进后端镜像                                                                                                                                                                                                                                                                                                                                                                                                                                                |

---

<a id="performance"></a>
<a id="-性能"></a>

## ⚡ 性能

不是口号 —— 每一行都有机制支撑,数字全部来自本仓库的真实测试与实现。

### 核心引擎

| 场景           | 表现                                                              | 靠什么                                         |
| :------------- | :---------------------------------------------------------------- | :--------------------------------------------- |
| 全市场策略扫描 | **毫秒级**                                                        | Polars 列式引擎 + enriched 预计算,谓词下推过滤 |
| 指标与信号     | 只存 **15 列**基础数据,现算 **68 列**指标信号                     | 分层缓存:存储最小化、读取零冗余、写入即失效    |
| 盘后管道       | 增量分区,只算新交易日                                             | enriched 按日分区 + 指标流水线增量帧           |
| 实时行情       | 自选优先,全市场按档位分流                                         | 交易日探针,节假日自动停轮,零无效请求           |
| 回测           | 子进程隔离不卡主服务,刷新重连不丢任务                             | spawn worker + 持久 run ID + 重活并发闸        |
| 部署与兼容     | 单容器**零外部数据库**(Parquet + DuckDB 文件型) · 新老 CPU 双内核 | polars rtcompat 兼容内核,运行时自动探测        |

### Enriched 历史缓存优化

`get_enriched_history` 是声明 `filter_history` 的策略(如反包、均线回踩)在实时监控和
选股扫描里的热点路径。三级缓存命中时 ~0ms,miss 时走 `compute_indicators` 慢路径重算
65 万行(~1s CPU 满载),盘中每轮行情刷新触发一次 → 后端 CPU 长期 100%。

**根因与修复**(2026-10 验证,盘中 cache miss 8 条 → 0,单次 680ms → 4.5ms):

| 问题 | 根因 | 修复 |
| :--- | :--- | :--- |
| 大 lookback 策略永远 miss | 旧校验 `(lookback+60)*2` 要求 cache_min 早于磁盘最早数据 | 去掉多余 warmup 预留,仅按 lookback_days 裁剪 |
| 启动预读范围不足 | 300 日历天 ≈ 210 交易日,不够 lookback 260 + warmup 60 | 扩大到 700 日历天,读尽磁盘可见数据 |
| 盘中 target_date 超过 cache_max | 磁盘最新 enriched 是昨天,但 target_date 是今天 | `effective_target = min(target_date, cache_max)`,策略拿历史窗口 + 实时 df 拼接 |
| 启动 warmup 与 quote commit 撞车 | 世代漂移导致缓存丢弃后不重建(GH #480) | 后台 warmup 线程有界重试(上游 `95e1519`) |

**关键设计**:慢路径 `scan_parquet` 读的是**同一份磁盘数据**(到 cache_max),
走慢路径是纯浪费 —— 重算得到相同结果。只要缓存里有"磁盘上实际存在的全部交易日",
就应直接返回裁剪后的缓存,而非 miss 重算。

> 开放层的性能(网关裁决 O(1)、契约快照守护、亚秒级事件推送等)见下方[开放能力](#-开放能力open-api--mcp)章节。

| 能力         | 表现                               | 靠什么                                       |
| :----------- | :-------------------------------- | :------------------------------------------ |
| 开放 API     | **65 端点** · 每 Token 120 次/分    | 进程内滑动窗口限流,O(1) 内存,零外部依赖    |
| 网关裁决     | 认证→scope→限流,纯内存单函数完成    | 单一裁决点(`evaluate`),无数据库往返        |
| 契约稳定性   | 机器可读契约 + **快照测试**守护     | 开放面增删必须显式改快照,CI 拦截无意识变更 |
| 数据写闭环   | 外部写入复用管理端同一校验/落盘路径 | `write:ext` 只写行数据,表结构锁死管理面    |
| 事件推送     | 告警落盘即广播,**亚秒级**到 SSE 流  | 进程内事件总线(丢旧保新)+ 一次性票据订阅   |
| MCP 工具调用 | 12 工具按 scope 联动暴露            | 薄桥零业务逻辑,权限裁决复用网关            |
| 质量保障     | **3000+ 测试全绿,约 100 秒跑完**    | GitHub Actions CI(后端全量 + 前端构建)     |

---

<a id="open-api"></a>
<a id="-开放能力open-api--mcp"></a>

## 🌐 开放能力(Open API + MCP)

面板的核心能力不只长在页面上 —— **全部开放成受控接口**,外部程序与 AI 客户端平等消费:

> 🌐 **开放平台门户已上线 → [tsp.shy313.com](https://tsp.shy313.com/)**
> 浏览 TSP 全部功能 · 注册账户 · 邀请好友 · 创建 API Key · 在线调用开放接口,一个入口直达。

<table>
  <tr>
    <td width="50%" align="center"><b>设置 → 开放接口 · Token 管理</b><br/><sub>明文只显示一次,六档 scope 按需授予</sub></td>
    <td width="50%" align="center"><b>设置 → 菜单设置 · 架构标注</b><br/><sub>每页核心/扩展徽标,悬停看归属原因</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="./screenshots/开放接口.png" alt="开放接口 Token 管理"></td>
    <td width="50%"><img src="./screenshots/菜单架构标注.png" alt="菜单核心/扩展架构标注"></td>
  </tr>
</table>

| 能力            | 说明                                                                                                                                                                           |
| :-------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **API Token**   | `设置 → 开放接口` 创建,明文只显示一次,SHA-256 哈希存储,吊销立即生效                                                                                                            |
| **网络门禁**    | Token 通道默认仅本机/内网调用,公网一律 403(`API_TOKEN_LOCAL_ONLY=0` 显式放开,远程推荐 SSH 隧道);门禁先于验签,不泄露 Token 有效性也不消耗限流额度                              |
| **六档 scope**  | `read:market` / `read:ext` / `write:ext` / `read:analysis` / `run:backtest` / `paper:trade`,管理面永不开放给 Token                                                             |
| **65 端点契约** | `GET /api/openapi.json?tier=a` 机器可读,Postman/代码生成即用;**契约快照测试 + CI 守护**,开放面变更必须显式确认                                                                 |
| **数据写闭环**  | `write:ext` 程序化写入扩展表行数据(与内置数据同台分析),表结构锁死在管理面                                                                                                      |
| **SSE 事件流**  | 60 秒一次性票据订阅实时告警推送,票据只继承 scope 不放大权限                                                                                                                    |
| **MCP 服务器**  | 12 个精选工具,按 Token scope 暴露;模拟盘交易刻意不交给 AI                                                                                                                      |
| **示例与文档**  | [examples/open-api](./examples/open-api/README.md) 四个零依赖可运行示例 · [docs/features.md → 开放接口](./docs/features.md) · [开放平台设计方案](./docs/open-platform-plan.md) |

> 开放接口面向**本部署的二次开发与本地工具集成**(自有页面、脚本、机器人、MCP 客户端),不作为数据对外分发通道;公网部署默认仅接受内网 Token 调用,详见 [configuration.md → 开放接口网络门禁](./docs/configuration.md#开放接口网络门禁默认仅本机内网)。

```bash
# 十行内跑通第一个调用
curl -H "Authorization: Bearer tsp_xxxx" \
  "http://localhost:3018/api/kline/daily?symbol=600519.SH&limit=10"
```

---

<a id="assistant"></a>
<a id="-ai-对话助手"></a>

## 🤖 AI 对话助手

不想挨个页面点着找数据?**把问题直接问出来** —— 助手在本地真实数据上调用工具取数, 逐字流式作答, 每次取数都可展开核对。

![AI 对话助手 — 市场总览问答](./screenshots/AI对话助手.png)

| 打开方式          | 说明                                 |
| :---------------- | :----------------------------------- |
| **悬浮球**        | 可拖动, 位置记忆; 生成中带状态指示点 |
| **侧栏「AI 助手」行** | 左上角状态区 (AI 配置行下方), 一键展开 |
| **⌘K / Ctrl+K**   | 全局快捷键随时呼出, Esc 关闭         |

### 能问什么

21 个查询工具覆盖全站页面能力, 5 个动作工具经确认卡放行 (可开免确认):

| 类别             | 覆盖能力                                                                                                                    |
| :--------------- | :-------------------------------------------------------------------------------------------------------------------------- |
| **个股**         | 实时行情快照(支持批量) · 日线区间 · 关键价位分析 · 财务五表(指标/利润/资负/现金流/股本)                                     |
| **大盘**         | 看板总览(涨跌家数·成交额·涨停连板·情绪雷达) · 指数行情 · 市场环境(regime) · 异动监控                                        |
| **板块**         | 概念/行业板块盘中轮动、切换事件与资金排名                                                                                   |
| **我的数据**     | 自选列表(含备注与实时涨跌) · 持仓提醒 · 信号库                                                                              |
| **策略与因子**   | 策略目录 · 执行策略取标的 · 因子目录 · 因子全市场排名                                                                   |
| **扩展内容**     | 扩展数据表(列表·字段·数据日期, 读行支持过滤/排序/日期范围) · 自定义策略与信号                                               |
| **数据健康**     | 完整性检查(日线/enriched/分钟K 覆盖区间与停更、财务表缺口、单标的滞后) · 同步任务进度                                       |
| **动作(须确认)** | 生成信号策略(声明式白名单条件, 落库即用) · 创建 AI 策略草稿(草稿态, 发布后生效) · 运行策略回测 · 加入自选 · 数据补全(盘后管道/财务表/分钟K扩展, 后台执行·单飞去重) |

### 交互设计

- **工具足迹卡** — 每次调用的工具名、参数、耗时、结果摘要均可展开核对; 取数可核对是设计铁律
- **动作确认卡** — 生成信号/回测/加自选/数据补全等写操作先弹确认卡(完整待执行参数可见), 你点「确认执行」才真正运行; 拒绝或 120 秒超时自动取消; 可在助手界面开启免确认(默认关, 轮次检查点安全阀不受影响)
- **逐字流式 + 非模态面板** — 从页面右缘滑入可拖宽(宽度记忆), 边看行情边问; 新会话带分组快捷建议, 个股问答附走势双图(日K + 分时)
- **会话历史跨设备** — 服务端注册表同步(回测/挖掘/优化/滚动任务同步接回), 本地存储降级为缓存
- **固定合规提示** — 每条回答完成后附风险提示与数据口径提示; 轮次检查点与连续执行上限可在设置调整

### 扩展域的参考实现

后端 `app/custom/assistant/` + 前端 `src/custom/assistant/` 各自独立, 删除目录即整体卸载(见上方[架构](#-架构)); 数据补全工具与数据页共用同一条触发路径, 单飞去重天然一致。未配置 AI Key 或供应商不支持工具调用时 fail-closed, 直接提示前往设置页。

> ⚠️ 助手是数据分析工具, 不提供买卖指令; 涉及交易决策的问题会转换为客观的技术/财务状态、关键价位、风险因素与条件情景。

---
<a id="quick-start"></a>
<a id="-快速开始"></a>
<a id="install-image"></a>

## 快速开始

Docker 可直接运行工作台。首次启动前，在当前目录的 `.env` 中设置自己的 `AUTH_PASSWORD`（至少 6 位）。行情、策略和用户配置保存在 `data/`。

```bash
docker run -d --name tsp -p 127.0.0.1:3018:3018 --env-file .env \
  -e DATA_DIR=/app/data -v "${PWD}/data:/app/data" \
  ghcr.io/shy3130/tick-stock-panel:latest
```

打开 [localhost:3018](http://localhost:3018)。

<a id="install-desktop"></a>
<a id="install-compose"></a>
<a id="install-dev"></a>
<a id="configuration"></a>
<a id="️-配置"></a>
<a id="-配置"></a>

| 启动方式 | 操作 |
| :--- | :--- |
| 桌面版 | 从 [Releases](https://github.com/shy3130/tick-stock-panel/releases/latest) 下载对应平台的安装包 |
| Docker Compose | 在 `.env` 中预置 `AUTH_PASSWORD`，执行 `docker compose up --build`，按部署指南配置数据挂载 |
| 源码运行 | 安装 Node.js 20+、uv 和 pnpm，运行 `./dev.sh` 或 `.\dev.ps1`。启动器自动选用标准 CPython 3.11 至 3.14 |

[部署、升级与低配环境](./docs/deployment.md)　 [配置说明](./docs/configuration.md)　 [访问密码](./docs/deploy-password.md)

<a id="install-ai"></a>

<details>
<summary>交给本机 AI 助手部署</summary>

> 请克隆 https://github.com/shy3130/tick-stock-panel，优先通过 Docker 镜像部署。需要从源码运行时，按项目部署指南启动。为数据目录设置持久化，启动后告诉我访问地址及首次配置入口。

</details>

<details>
<summary>源码拉取更新冲突处理</summary>

源码部署执行 `git pull` 若提示分支分叉或合并冲突，可在项目目录运行以下命令同步最新主分支（`data/` 已在 `.gitignore` 中，不会影响本地行情、策略与配置；如有本地修改的源码请先备份）：

```bash
git fetch origin && git reset --hard origin/main
```

</details>

### 第一次使用

1. 在「设置 → 数据源」选来源并检测能力。
2. 在「数据」同步日 K 和指标。需要分钟策略时，同步对应的分钟历史。
3. 创建或导入策略，先筛选，再选区间回测并保存候选。
4. 把通过验证的规则用于监控或模拟盘。外部客户端通过「设置 → 开放接口」获取对应权限的 Token。

<a id="architecture"></a>
<a id="-架构"></a>
<a id="️-架构"></a>
<a id="架构与运行流程"></a>
<a id="组件架构"></a>

## 整体架构

[![TSP 架构图。浏览器和桌面端通过面板接口访问工作台，脚本和 MCP 通过 Token 网关调用开放接口。核心服务共用本地工作区，扩展按契约接入，工作台按任务调用 Tivelo Data 或 Tivelo Backtest。](./assets/readme/architecture-overview.svg)](./assets/readme/architecture-overview.svg)

<a id="workbench-engine"></a>

**TSP 工作台**通过登录会话管理数据源、策略和研究任务。脚本和 MCP 按 Token 权限访问开放接口。数据源、扩展表、策略与信号、页面和后端模块通过各自的契约接入工作台。[扩展与导入](#extensions) · [开放接口](#open-api)

<a id="data-engine"></a>
<a id="backtest-engine"></a>

**Tivelo Data** 负责数据校验、版本发布和快照，**Tivelo Backtest** 负责应用交易规则、模拟撮合与账户记账。两者也可通过 Python 库或命令行独立使用。[数据与市场契约](./docs/engine-platform/data-and-market-contracts.md)

<a id="architecture-flows"></a>

### 数据与执行流程

[![数据与执行流程图。历史行情同步到本地仓库，实时行情用于盘中监控。普通策略回测可以读取工作区行情或已发布的日 K 快照，归档研究需要匹配的快照和策略归档。两条回测路径均调用 Tivelo Backtest。](./assets/readme/architecture-flows.svg)](./assets/readme/architecture-flows.svg)

普通策略回测使用工作区里的策略。A 股前复权日线回测可选用已发布的日 K 快照，启用回测过滤时会记录所用扩展数据版本。归档研究会先检查匹配的数据快照和策略归档，再提交任务。[用快照跑回测](./docs/engine-platform/workbench-research-jobs.md#用本地日k生成快照并回测)

<a id="performance"></a>
<a id="-性能"></a>

### 计算内核与性能

行情整理、指标与因子计算、回测面板准备使用 **Polars 1.44 的 Rust 列式内核**。在支持 Numba 的环境中，部分回测矩阵的滚动和递推算子使用 JIT 加速。

同机、同策略的 **15 组参数网格 A/B 基准**中，逐组独立准备与共享行情面板、矩阵编码的总耗时分别为 **19.47 秒和 6.19 秒**。两组均计入数据准备，共享后的耗时减少约 **68%**，逐笔成交及统计结果一致。[基准记录](./docs/ext-architecture-plan.md#p2a-实测2026-10-26-本机-consolidation_limit_pullback-15-组参数网格)

[技术栈与模块边界](./CONTRIBUTING.md#2-项目架构)　[引擎扩展与授权](./docs/engine-platform/extensions-and-releases.md)

<a id="extensions"></a>
<a id="开发与导入扩展"></a>

## 扩展与导入

在「设置 → 导入与备份」预览、确认资源包。源码扩展可使用前端插槽和后端注册接口。

| 要扩展什么 | 支持的接入方式 |
| :--- | :--- |
| [行情来源](./docs/plugin-development.md) | 声明 HTTP YAML，或安装根目录含 `plugin.yaml` 的 Provider ZIP |
| [扩展数据](./docs/extension-packages.md#单个扩展数据配置分享) | 导入单表配置，接入自有字段、回补和更新规则 |
| [策略、信号和因子](./docs/strategy.md#资源导入与批量导出) | 导入策略源码、定义 JSON 或带依赖的资源 ZIP |
| [图表和信息条](./docs/custom-chart-indicators.md) | 导入 `tick-chart-indicators` JSON，用公式及扩展字段定义日 K、分时和信息条 |
| [页面与菜单](./docs/page-sdk.md) | 配置分析页面或导入 `.js`／`.mjs`／`.tsx` 页面，再调整菜单分组、显隐和顺序 |
| [后端插件和仓位规则](./docs/secondary-development.md#4-后端扩展规范) | 导入带 `extension.yaml` 的后端 ZIP 后重启，在「定义目录」管理仓位算法 |
| [引擎扩展](./docs/engine-platform/extensions-and-releases.md) | 导入签名引擎 ZIP，在「已安装扩展」检查兼容性并启用 |

配置备份可迁移策略、偏好和扩展表配置。外部插件和引擎扩展用 ZIP 管理。

[导入格式与兼容性](./docs/extension-packages.md)　 [二次开发指南](./docs/secondary-development.md)

<a id="open-api"></a>
<a id="-开放能力open-api--mcp"></a>
<a id="ai-与开放接口"></a>

## AI 助手与开放接口

<a id="assistant"></a>
<a id="-ai-对话助手"></a>

- **工作台助手。** 用 `⌘K`／`Ctrl+K` 打开，可取数、起草策略和运行回测。写入由确认设置控制。
- **Open API 与 MCP。** 外部脚本和 AI 客户端可按权限访问行情、策略、扩展表与回测。

[AI 接入指南](./docs/ai-integration.md)　 [Open API 示例](./examples/open-api/README.md)　 [MCP 配置](./mcp-server/README.md)　 [策略自动迭代](./docs/strategy-iteration.md)

<a id="documentation"></a>
<a id="-完整文档"></a>
<a id="roadmap"></a>
<a id="️-路线图"></a>

## 文档与社区

[操作说明书](./操作说明书.md)　 [功能手册](./docs/features.md)　 [完整文档索引](./docs/README.md)　 [0.5.2 版本说明](./docs/release-v0.5.2.md)　 [贡献指南](./CONTRIBUTING.md)　 [版本记录](https://github.com/shy3130/tick-stock-panel/releases)

<a id="community"></a>
<a id="️-支持与交流"></a>
<a id="-支持与交流"></a>
<a id="支持与交流"></a>
<a id="社区"></a>

<details>
<summary>交流群与微信赞赏</summary>

<a id="community-group"><img src="./community-qr-code.jpg" alt="TSP 交流群二维码" width="163" height="180"></a>
<img src="./assets/support/wechat-appreciation.jpg" alt="TSP 微信赞赏码" width="180" height="180">

赞助用于 TSP 的日常维护，包括修复问题、审查 PR、完善测试和文档，以及支付持续集成和网站托管等基础设施费用。感谢支持让开源可持续。

</details>

联系邮箱 shy3130@qq.com。[项目网站](https://tsp.shy313.com/)　 [LINUX DO 社区](https://linux.do)

<a id="license"></a>
<a id="-license"></a>
<a id="许可"></a>
<a id="disclaimer"></a>
<a id="️-免责声明"></a>

## 许可与数据

TSP 工作台采用 [MIT 许可](./LICENSE)。分发副本或实质部分须保留原版权声明和许可文本。贡献请遵循 [CONTRIBUTING.md](./CONTRIBUTING.md) 的 DCO 和贡献再许可条款。

**Tivelo 和 Tivelo Pro 均不提供商业授权。** 个人可免费自用，包括学习、研究、回测和使用本人资金在本人账户中辅助交易决策。个人投资获利不影响这项许可。个人自用许可不涵盖代客理财、企业经营或对外收费服务。

- **Tivelo** 自有实现采用 [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)。许可原文允许的其他用途和已授予的 MIT 权利继续有效。具体范围见各组件的 LICENSE、LICENSE-MIT 和 [NOTICE](./packages/tivelo-data/NOTICE)。
- **Tivelo Pro** 为闭源扩展，仅限个人自用。个人可免费申请[本机使用凭证](./docs/engine-platform/extensions-and-releases.md#安装和升级-tivelo-pro)。不得对外分发扩展或共享凭证。具体条款见签名包内的 `payload/license.json`。

TSP 的 MIT 许可不覆盖另行授权的组件。应用内可在「设置 → 关于 → 查看许可」核对说明。

本项目面向学习与量化研究，回测结果不代表未来收益，不构成投资建议。使用数据前请阅读供应商条款。[TickFlow](https://tickflow.org/auth/register?ref=V3KDKGXPEA) · [fuyao](https://fuyao.aicubes.cn/docs/api-reference/)
