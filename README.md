# MESL 机场（MESL Cloud）高速线路延迟评分与 Mihomo 分流审计

面向跨境远程办公与研发环境的 **MESL 机场节点延迟评分器 + Mihomo (Clash Meta) 分流配置检查工具**，结合 **MESL Cloud** 的 BGP + IPLC + IEPL 专线与 170+ 全球/家宽节点架构，把日常代码拉取、AI 接口调用与跨国视频会议拆进独立策略组，并在上线前完成配置静态校验与路由质量打分。

- 开通与套餐入口：[前往 MESL Cloud 官网查看线路与档位](https://getmesl.com/#/register?code=4ZF65dwC)
- 工具边界：纯 Python 3 标准库实现，不依赖第三方包，可完全离线运行配置审计与延迟抖动计算

---

## 适用痛点与分流设计思路

跨境办公最常见的三类卡顿，往往不是总带宽不够，而是**所有流量混在同一个节点组里互相抢占或频繁跳区**：

1. **代码仓库与包管理（GitHub / npm / PyPI / Docker）**：更在意低 RTT 与稳定握手，适合放入自动择优的 `DEV-CODE`（港/日/新低延迟测速组）。
2. **AI 工具与外部 API（OpenAI / Claude / Google API）**：最怕出口 IP 频繁飘移导致风控，适合使用 `fallback` 顺序回退组 `AI-API`，必要时切到家宽/原生节点组 `RESIDENTIAL-EXIT`。
3. **实时音视频会议与协作（Zoom / Slack / Figma / Notion）**：对延迟抖动（Jitter）和丢包极敏感，单独划分更短检测间隔的 `MEETING-LOW-JITTER` 组，避免与大文件下载争抢链路。

仓库自带的 `configs/mihomo_mesl_groups.yaml` 已经按上述四组拆好路由，并默认把局域网网段与 `GEOIP,CN` 流量直接放行。

---

## 快速运行检查脚本

```bash
# 默认运行：审计 configs/mihomo_mesl_groups.yaml 并对离线演示样本计算 P50/P95/Jitter 评分
python3 scripts/route_eval.py

# 切换目标办公场景（支持 dev / meeting / team / regional）
python3 scripts/route_eval.py --workload meeting
python3 scripts/route_eval.py --workload team

# 导入你本地测得的节点延迟 CSV（列：region,node_label,rtts_ms,loss_pct；多次 RTT 用 | 分隔）
python3 scripts/route_eval.py --probe-csv ./my_probes.csv --workload dev

# 输出结构化 JSON 供脚本或自动化流水线读取
python3 scripts/route_eval.py --json
```

说明：脚本内置的演示样本仅用于验证评分公式（P50、P95、抖动与丢包加权）和分组归类逻辑，不代表实时测速结果；接入订阅后建议用自己的本地探针数据导入复测。

---

## 分流模板导入步骤（Mihomo / Clash Verge Rev）

1. 打开 `configs/mihomo_mesl_groups.yaml`，找到 `proxy-providers.mesl-sub.url`，将占位地址替换为你的个人有效订阅链接。
2. 先在本地执行 `python3 scripts/route_eval.py`，确认配置静态审计输出为 `PASS` 且无缺失策略组或关键规则。
3. 将修改后的 YAML 导入 Mihomo 内核或 Clash Verge Rev / Mihomo Party 等桌面客户端。
4. 启用 `rule` 模式后，分别验证：
   - 国内站点与公司内网走 `DIRECT`；
   - `github.com` 命中 `DEV-CODE`；
   - `openai.com` / `claude.ai` 命中 `AI-API`；
   - `zoom.us` / `slack.com` 命中 `MEETING-LOW-JITTER`。

---

## MESL Cloud 档位按办公场景速配

以下为 MESL Cloud 公开档位的核心参数整理（全系按账单日重置流量，普通个人档支持 5 台设备同时在线，具体以结算页最新说明为准）：

### A. 个人通用专线（BGP + IPLC + IEPL，170+ 全球与家宽节点，5 台设备）

- **Premium 50G**：仅支持年付 **¥155/年**（重置 ¥15），适合已有主力线路、只需要低频备份或偶尔查资料的轻量用户。
- **Premium 100G**：季付起步 **¥72/季**、半年 **¥142**、年付 **¥256**（无月付，重置 ¥26），适合日常代码检索与文本协作。
- **Premium 200G**：月付起步 **¥50/月**、季付 **¥140**、半年 **¥256**、年付 **¥499**（重置 ¥50），兼顾先月付验证与长期续费。
- **Premium 300G**：**¥70/月**、季付 **¥205**、半年 **¥380**、年付 **¥760**（重置 ¥70），高频研发与日常流媒体主力档。
- **Premium 500G**：**¥110/月**、季付 **¥320**、半年 **¥630**、年付 **¥1200**（重置 ¥110），适合经常拉取容器镜像与多端同步的开发者。
- **Premium 1024G**：**¥210/月**、季付 **¥610**、半年 **¥1200**、年付 **¥2299**（重置 ¥210），单月 1TB 重度个人顶配。

### B. 团队、企业定制与区域专用

- **Premium Team（团队共享）**：每月 **3072G**，支持 **20 台设备**同时在线，**¥599/月**、季付 **¥1699**、半年 **¥3299**、年付 **¥6300**（重置 ¥599）。
- **Premium Enterprise Service（企业定制）**：独享入口/出口、家宽与 5G 线路，提供 99.9% SLA；页面标价 **¥1000/月**（1000G 起，定制说明写 ¥500/月起，具体配额与设备数需工单确认）。
- **新疆优化 100G / 200G（IEPL 专线，5 台设备）**：100G 档 **¥35/月**（年付 ¥365），200G 档 **¥60/月**（年付 ¥600）；**仅限新疆及部分阻断地区使用**，其他地区请直接选择通用 Premium 档。

---

## 目录清单

- `configs/mihomo_mesl_groups.yaml`：面向开发、AI 与会议场景的四组 Mihomo 分流模板
- `scripts/route_eval.py`：配置静态审计 + P50/P95/抖动评分 + 办公负载档位匹配脚本
- `README.md`：分流思路、脚本用法与 MESL Cloud 档位速配指南
- `LICENSE`：MIT 许可协议

---

## 获取订阅并开始配置

准备就绪后，可前往 MESL Cloud 选择对应周期与流量档位，拿到订阅链接填入模板后即可启用分流：

- 立即访问：[打开 MESL Cloud 官网注册与选购](https://getmesl.com/#/register?code=4ZF65dwC)

首次使用建议先通过支持月付的 **Premium 200G（¥50/月）** 或 **Premium 300G（¥70/月）** 在常用办公网络环境下实测一周，再结合 `route_eval.py` 的本地采样结果决定是否切入季付或年付。