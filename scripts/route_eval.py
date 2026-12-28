#!/usr/bin/env python3
"""跨境办公与开发节点延迟对比 & Mihomo 分流配置静态检查器。

纯 Python 3 标准库实现，支持离线运行：
1. 静态检查 configs/mihomo_mesl_groups.yaml 的核心分组、回退策略与关键分流规则。
2. 对内置或外部 CSV 延迟采样数据进行 P50/P95/抖动(Jitter)/丢包率评分，
   并输出面向不同办公负载的 MESL Cloud 档位匹配建议。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class RouteSample:
    region: str
    node_label: str
    rtts_ms: Tuple[float, ...]
    loss_pct: float


@dataclass(frozen=True)
class RouteScore:
    region: str
    node_label: str
    p50_ms: float
    p95_ms: float
    jitter_ms: float
    loss_pct: float
    score: float
    recommended_group: str


# 离线演示样本（仅用于脚本功能自检与评分算法演示，不代表实时测速结果）
DEMO_SAMPLES: Tuple[RouteSample, ...] = (
    RouteSample("HK", "HK-IPLC-Demo-A", (34.0, 36.5, 35.2, 38.0, 35.8, 36.1), 0.0),
    RouteSample("SG", "SG-IEPL-Demo-B", (58.0, 60.4, 59.1, 63.0, 61.2, 59.8), 0.0),
    RouteSample("JP", "JP-IPLC-Demo-C", (62.5, 65.0, 64.2, 68.8, 63.9, 64.7), 0.0),
    RouteSample("US", "US-Residential-Demo-D", (152.0, 158.4, 155.1, 166.0, 154.3, 159.2), 0.5),
    RouteSample("TW", "TW-BGP-Demo-E", (49.0, 54.0, 52.2, 61.5, 50.8, 53.1), 0.0),
)


WORKLOAD_PLANS: Dict[str, Dict[str, str]] = {
    "dev": {
        "title": "个人研发/文档检索（单人多端，≤5 台设备）",
        "primary": "Premium 100G（季付 ¥72 / 半年 ¥142 / 年付 ¥256）或 Premium 200G（月付 ¥50 / 年付 ¥499）",
        "light_backup": "Premium 50G（仅年付 ¥155，适合轻度备份或偶发查资料）",
        "heavy": "Premium 300G（月付 ¥70 / 年付 ¥760）或 Premium 500G（月付 ¥110 / 年付 ¥1200）",
    },
    "meeting": {
        "title": "高频跨国视频会议 + 协作办公（关注低抖动与连续稳定性）",
        "primary": "Premium 300G（月付 ¥70 / 年付 ¥760）或 Premium 500G（月付 ¥110 / 年付 ¥1200）",
        "light_backup": "Premium 200G（月付 ¥50 起，支持全周期灵活切换）",
        "heavy": "Premium 1024G（月付 ¥210 / 年付 ¥2299，单月 1TB 配额）",
    },
    "team": {
        "title": "小型跨境团队共享（最多 20 台在线设备）",
        "primary": "Premium Team（3072G/月，月付 ¥599 / 年付 ¥6300，20 台设备）",
        "light_backup": "若需独享入口/出口与 99.9% SLA，可评估 Premium Enterprise Service（标价 ¥1000/月，定制 ¥500/月起需工单确认）",
        "heavy": "Premium Team 配合本地分流规则，将国内会议与内网直连以控制配额消耗",
    },
    "regional": {
        "title": "新疆及部分高阻断地区专用 IEPL 接入",
        "primary": "新疆优化 100G（月付 ¥35 / 年付 ¥365）或 新疆优化 200G（月付 ¥60 / 年付 ¥600）",
        "light_backup": "注意：区域优化档仅限对应地区使用，非该区域用户请选通用 Premium 系列",
        "heavy": "支持 5 台设备在线，账单日重置流量",
    },
}


def percentile(values: List[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    idx = (len(ordered) - 1) * pct
    low = math.floor(idx)
    high = math.ceil(idx)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (idx - low)


def compute_jitter(values: List[float]) -> float:
    if len(values) < 2:
        return 0.0
    diffs = [abs(values[i] - values[i - 1]) for i in range(1, len(values))]
    return sum(diffs) / len(diffs)


def score_sample(sample: RouteSample) -> RouteScore:
    vals = list(sample.rtts_ms)
    p50 = round(percentile(vals, 0.50), 2)
    p95 = round(percentile(vals, 0.95), 2)
    jitter = round(compute_jitter(vals), 2)

    # 综合评分（满分 100）：延迟、抖动与丢包按办公体感加权扣分
    penalty = (p50 * 0.25) + (jitter * 2.2) + (sample.loss_pct * 18.0)
    score = round(max(0.0, min(100.0, 100.0 - penalty)), 1)

    if "residential" in sample.node_label.lower():
        group = "RESIDENTIAL-EXIT"
    elif p50 <= 65 and jitter <= 3.5 and sample.loss_pct == 0.0:
        group = "MEETING-LOW-JITTER / DEV-CODE"
    elif p50 <= 90:
        group = "AI-API / DEV-CODE"
    else:
        group = "AI-API (备选)"

    return RouteScore(
        region=sample.region,
        node_label=sample.node_label,
        p50_ms=p50,
        p95_ms=p95,
        jitter_ms=jitter,
        loss_pct=sample.loss_pct,
        score=score,
        recommended_group=group,
    )


def load_samples_from_csv(csv_path: Path) -> List[RouteSample]:
    samples: List[RouteSample] = []
    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_rtts = [float(x.strip()) for x in row["rtts_ms"].split("|") if x.strip()]
            if not raw_rtts:
                continue
            samples.append(
                RouteSample(
                    region=row["region"].strip(),
                    node_label=row["node_label"].strip(),
                    rtts_ms=tuple(raw_rtts),
                    loss_pct=float(row.get("loss_pct", 0.0) or 0.0),
                )
            )
    return samples


def audit_mihomo_config(config_path: Path) -> Dict[str, object]:
    """静态检查 Mihomo 分流配置的关键结构项（不依赖第三方 YAML 库）。"""
    if not config_path.exists():
        return {"exists": False, "passed": False, "issues": [f"未找到配置文件：{config_path}"]}

    content = config_path.read_text(encoding="utf-8")
    required_groups = [
        "DEV-CODE",
        "AI-API",
        "MEETING-LOW-JITTER",
        "RESIDENTIAL-EXIT",
        "DEFAULT-OUT",
    ]
    required_rules = [
        "github.com",
        "openai.com",
        "zoom.us",
        "GEOIP,CN,DIRECT",
        "MATCH,DEFAULT-OUT",
    ]

    missing_groups = [
        g for g in required_groups if not re.search(rf'name:\s*"{re.escape(g)}"', content)
    ]
    missing_rules = [r for r in required_rules if r not in content]
    has_fake_ip = "enhanced-mode: fake-ip" in content
    has_placeholder_sub = "example.invalid/replace-with-your-subscription" in content

    issues: List[str] = []
    if missing_groups:
        issues.append("缺少策略组：" + ", ".join(missing_groups))
    if missing_rules:
        issues.append("缺少关键分流规则：" + ", ".join(missing_rules))
    if not has_fake_ip:
        issues.append("DNS 未启用 fake-ip 模式，可能增加国内/海外解析耗时")

    warnings: List[str] = []
    if has_placeholder_sub:
        warnings.append("订阅地址仍为占位 URL，导入客户端前需替换为个人订阅链接")

    return {
        "exists": True,
        "path": str(config_path),
        "groups_checked": len(required_groups),
        "rules_checked": len(required_rules),
        "passed": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
    }


def render_text_report(
    audit: Dict[str, object],
    scores: List[RouteScore],
    workload: str,
    is_demo: bool,
) -> str:
    lines: List[str] = []
    lines.append("=== 1. Mihomo 分流配置静态审计 ===")
    status = "PASS" if audit.get("passed") else "FAIL"
    lines.append(f"配置路径：{audit.get('path', 'N/A')} | 结果：{status}")
    if audit.get("issues"):
        for item in audit["issues"]:  # type: ignore[index]
            lines.append(f"  [ERROR] {item}")
    if audit.get("warnings"):
        for item in audit["warnings"]:  # type: ignore[index]
            lines.append(f"  [WARN]  {item}")

    lines.append("")
    sample_tag = "离线演示样本" if is_demo else "用户导入采样"
    lines.append(f"=== 2. 节点延迟与抖动评分（{sample_tag}） ===")
    lines.append(
        f"{'地区':<6} {'节点标识':<24} {'P50(ms)':>8} {'P95(ms)':>8} {'抖动':>7} {'丢包%':>6} {'评分':>6}  {'建议分组'}"
    )
    lines.append("-" * 92)
    for s in sorted(scores, key=lambda x: x.score, reverse=True):
        lines.append(
            f"{s.region:<6} {s.node_label:<24} {s.p50_ms:>8.2f} {s.p95_ms:>8.2f} {s.jitter_ms:>7.2f} {s.loss_pct:>6.1f} {s.score:>6.1f}  {s.recommended_group}"
        )

    lines.append("")
    plan_info = WORKLOAD_PLANS[workload]
    lines.append(f"=== 3. MESL Cloud 档位参考（场景：{plan_info['title']}） ===")
    lines.append(f"- 主力匹配：{plan_info['primary']}")
    lines.append(f"- 轻量/备选：{plan_info['light_backup']}")
    lines.append(f"- 高负载升级：{plan_info['heavy']}")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    default_cfg = Path(__file__).resolve().parent.parent / "configs" / "mihomo_mesl_groups.yaml"
    parser = argparse.ArgumentParser(
        description="检查 Mihomo 分流配置并评估跨境办公节点延迟与抖动。"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_cfg,
        help="Mihomo 配置文件路径（默认指向仓库内 configs/mihomo_mesl_groups.yaml）",
    )
    parser.add_argument(
        "--probe-csv",
        type=Path,
        default=None,
        help="可选自定义延迟 CSV（列：region,node_label,rtts_ms,loss_pct；rtts_ms 用 | 分隔）",
    )
    parser.add_argument(
        "--workload",
        choices=tuple(WORKLOAD_PLANS.keys()),
        default="dev",
        help="目标办公负载类型：dev / meeting / team / regional（默认 dev）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果，便于集成到 CI 或本地脚本",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    audit = audit_mihomo_config(args.config)
    if args.probe_csv is not None:
        samples = load_samples_from_csv(args.probe_csv)
        is_demo = False
    else:
        samples = list(DEMO_SAMPLES)
        is_demo = True

    scores = [score_sample(s) for s in samples]

    if args.json:
        payload = {
            "config_audit": audit,
            "sample_source": "demo" if is_demo else str(args.probe_csv),
            "route_scores": [asdict(s) for s in scores],
            "workload_recommendation": WORKLOAD_PLANS[args.workload],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(audit, scores, args.workload, is_demo))

    return 0 if audit.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
