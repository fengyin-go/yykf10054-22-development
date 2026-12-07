"""润滑油样时效与润滑不良证据采信的纯领域引擎。

本模块不依赖存储层与 Web 框架，所有判定都可以用“显示的样品 + 规则参数 +
实际诊断发生日期”原样复算：

    有效下降样 = 粘度值可解析 且 粘度单位有效
                 且 粘度低于规则下限（粘度下降）
                 且 采样日期不晚于诊断发生日期
                 且 0 <= 诊断日 - 采样日 <= 采样有效期天数
    润滑不良采信 = 同一设备的有效下降样份数 >= 该设备的证据阈值

规则的采样有效期设有 7 天上限（“用规则的 7 天上限办理当天故障”）。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable

FAULT_LUBRICATION = "润滑不良"

#: 采样有效期允许配置的上限（天）。
MAX_VALIDITY_DAYS = 7
#: 未显式配置时使用的有效期（天）。
DEFAULT_VALIDITY_DAYS = 7
#: 未在设备/规则上配置证据阈值时的默认阈值：至少 1 份有效下降样。
DEFAULT_EVIDENCE_THRESHOLD = 1

#: 受支持的运动粘度单位，统一归一到 cSt（与 mm²/s 等价）。
UNIT_ALIASES: dict[str, str] = {
    "cst": "cSt",
    "cst(40℃)": "cSt",
    "cst(40°c)": "cSt",
    "cSt": "cSt",
    "mm2/s": "cSt",
    "mm²/s": "cSt",
    "mm^2/s": "cSt",
    "mm2/s (40℃)": "cSt",
    "厘斯": "cSt",
    "厘": "cSt",
}

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_DATE_PATTERNS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日")


class RuleConfigError(ValueError):
    """诊断规则中的粘度范围或有效期配置不合法。"""


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------

def parse_day(value: Any) -> date | None:
    """把登记的采样日期/诊断时间解析成日历日；无法解析返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    # ISO 日期时间（2026-12-07T10:00:00 / 带空格）先取日期部分。
    head = text.replace("T", " ").split(" ")[0]
    for pattern in _DATE_PATTERNS:
        try:
            return datetime.strptime(head, pattern).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def resolve_diagnosis_day(diagnosis_time: Any = None, *, now: date | None = None) -> date:
    """诊断发生日期：显式传入优先，否则取当天（办理当天故障）。"""
    day = parse_day(diagnosis_time) if diagnosis_time not in (None, "") else None
    return day or (now or date.today())


def normalize_unit(unit_raw: Any, viscosity_raw: Any = None) -> tuple[str | None, bool]:
    """返回 (归一化单位, 单位是否有效)。

    登记时单位可能为空，此时尝试从粘度数值字符串里识别单位后缀；
    仍然无法识别则单位无效——无效单位的样品不能满足有效期证据条件。
    """
    candidates: list[str] = []
    if unit_raw not in (None, ""):
        candidates.append(str(unit_raw).strip())
    if viscosity_raw is not None:
        candidates.append(str(viscosity_raw).strip())
    for candidate in candidates:
        key = candidate.replace(" ", "").lower()
        if key in UNIT_ALIASES:
            return UNIT_ALIASES[key], True
        # 形如 "32.5cSt" / "42 mm2/s"：抽取其中的单位片段再匹配。
        for alias_key, canonical in UNIT_ALIASES.items():
            if alias_key in key:
                return canonical, True
    return None, False


def parse_viscosity(value_raw: Any, unit_raw: Any = None) -> tuple[float | None, str | None, bool, bool]:
    """解析粘度值与单位。

    返回 (粘度 cSt 数值或 None, 归一单位或 None, 粘度值是否有效, 单位是否有效)。
    """
    unit_canonical, unit_valid = normalize_unit(unit_raw, value_raw)
    if isinstance(value_raw, bool):  # bool 是 int 子类，显式排除
        return None, unit_canonical, False, unit_valid
    if isinstance(value_raw, (int, float)):
        number = float(value_raw)
        value_valid = number > 0
        return (number if value_valid else None), unit_canonical, value_valid, unit_valid
    if value_raw is None or str(value_raw).strip() == "":
        return None, unit_canonical, False, unit_valid
    text = str(value_raw).strip()
    try:
        number = float(text)
    except ValueError:
        match = _NUMBER_RE.search(text.replace(",", ""))
        number = float(match.group(0)) if match else None
    if number is None or number <= 0:
        return None, unit_canonical, False, unit_valid
    return number, unit_canonical, True, unit_valid


def normalize_validity_days(value: Any) -> int:
    """校验并归一采样有效期天数，平台硬上限为 7 天。"""
    try:
        days = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise RuleConfigError("采样有效期天数必须是整数") from exc
    if not 1 <= days <= MAX_VALIDITY_DAYS:
        raise RuleConfigError(
            f"采样有效期天数须在 1~{MAX_VALIDITY_DAYS} 天之间（规则的 7 天上限）"
        )
    return days


def normalize_threshold(value: Any, default: int = DEFAULT_EVIDENCE_THRESHOLD) -> int:
    """校验设备证据阈值（至少需要几份有效下降样）。"""
    if value in (None, ""):
        return default
    try:
        threshold = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise RuleConfigError("设备证据阈值必须是正整数") from exc
    if threshold < 1:
        raise RuleConfigError("设备证据阈值至少为 1 份有效样品")
    return threshold


def normalize_rule_config(rule: dict[str, Any] | None) -> dict[str, Any]:
    """从规则记录中抽取润滑不良判定配置，缺省值与旧数据兼容。"""
    rule = rule or {}
    config = rule.get("lubrication_config") if isinstance(rule.get("lubrication_config"), dict) else {}

    def pick(*keys: str, default: Any = None) -> Any:
        for key in keys:
            if key in config and config[key] not in (None, ""):
                return config[key]
            if key in rule and rule[key] not in (None, ""):
                return rule[key]
        return default

    v_min = pick("viscosity_min", "粘度下限", "粘度下限值")
    v_max = pick("viscosity_max", "粘度上限", "粘度上限值")
    if v_min not in (None, ""):
        v_min = float(v_min)
    if v_max not in (None, ""):
        v_max = float(v_max)
    if v_min is not None and v_min <= 0:
        raise RuleConfigError("粘度下限必须为正数")
    if v_min is not None and v_max is not None and v_min >= v_max:
        raise RuleConfigError("粘度范围配置无效：下限必须小于上限")

    validity = normalize_validity_days(
        pick("validity_days", "采样有效期天数", "有效期天数", default=DEFAULT_VALIDITY_DAYS)
    )
    threshold = normalize_threshold(
        pick("evidence_threshold", "证据阈值", "有效样阈值", default=DEFAULT_EVIDENCE_THRESHOLD)
    )
    return {
        "rule_id": rule.get("id"),
        "规则编号": rule.get("规则编号"),
        "设备类型": pick("equipment_type", "设备类型", "适用设备类型"),
        "故障类型": rule.get("故障类型") or FAULT_LUBRICATION,
        "粘度下限": v_min,
        "粘度上限": v_max,
        "采样有效期天数": validity,
        "证据阈值": threshold,
    }


# ---------------------------------------------------------------------------
# 单样判定
# ---------------------------------------------------------------------------

def _sample_field(sample: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in sample and sample[key] not in (None, ""):
            return sample[key]
    return None


def assess_sample(
    sample: dict[str, Any],
    config: dict[str, Any],
    diagnosis_day: date,
) -> dict[str, Any]:
    """对一份油样做逐项合规判定，输出可复算的检查明细与排除原因。"""
    sample_id = sample.get("id")
    code = _sample_field(sample, "油样编号", "样品编号", "样本编号") or f"#{sample_id}"
    sample_day_raw = _sample_field(sample, "采样日期", "采样时间", "采样日")
    sample_day = parse_day(sample_day_raw)

    viscosity_raw = _sample_field(sample, "粘度数值", "粘度值", "粘度")
    unit_raw = _sample_field(sample, "粘度单位", "单位", "粘度单位值")
    viscosity, unit_canonical, value_valid, unit_valid = parse_viscosity(viscosity_raw, unit_raw)

    validity_days = int(config["采样有效期天数"])
    lower = config.get("粘度下限")
    upper = config.get("粘度上限")

    reasons: list[str] = []
    checks: dict[str, Any] = {}

    # 1) 采样日期可解析。
    checks["采样日期有效"] = sample_day is not None
    if sample_day is None:
        reasons.append(f"采样日期「{sample_day_raw!r}」无法解析，不能参加本笔推断")

    # 2) 采样时间不得晚于实际诊断发生时间。
    future = bool(sample_day and sample_day > diagnosis_day)
    checks["采样不晚于诊断日"] = not future
    if future:
        reasons.append(
            f"采样时间 {sample_day.isoformat()} 晚于实际诊断发生时间 {diagnosis_day.isoformat()}，不能参加这笔推断"
        )

    # 3) 粘度值与单位有效；无效则无法满足有效期证据条件。
    checks["粘度值有效"] = value_valid
    checks["粘度单位有效"] = unit_valid
    if not value_valid:
        reasons.append(f"粘度值「{viscosity_raw!r}」不是有效正数，无法满足有效期条件")
    if not unit_valid:
        reasons.append(f"粘度单位「{unit_raw!r}」无效（支持 cSt/mm²/s/厘斯），无法满足有效期条件")

    # 4) 时效门槛（按日历日差，边界包含当天与第 N 天）。
    age_days = (diagnosis_day - sample_day).days if sample_day else None
    within_window = bool(
        sample_day and not future and age_days is not None and 0 <= age_days <= validity_days
    )
    checks["在采样有效期内"] = within_window
    if sample_day and not future and age_days is not None and age_days > validity_days:
        reasons.append(
            f"采样于 {sample_day.isoformat()}，距诊断日 {diagnosis_day.isoformat()} 已 {age_days} 天，"
            f"跨过规则 {validity_days} 天时效门槛"
        )
    if sample_day and not future and age_days is not None and age_days < 0:
        reasons.append("采样日期晚于诊断日期")

    # 5) 粘度方向：低于下限记为粘度下降；同时给出是否落在完整范围内。
    is_decrease: bool | None = None
    in_range: bool | None = None
    if viscosity is not None and lower is not None:
        is_decrease = viscosity < float(lower)
        in_range = (viscosity >= float(lower)) and (upper is None or viscosity <= float(upper))
        checks["粘度低于下限(下降)"] = is_decrease
        if not is_decrease:
            if in_range:
                reasons.append(
                    f"粘度 {viscosity:g} {unit_canonical or ''} 处于规则范围 "
                    f"[{lower:g}, {upper if upper is not None else '∞'}] 内，不构成粘度下降"
                )
            else:
                reasons.append(
                    f"粘度 {viscosity:g} {unit_canonical or ''} 高于上限 {upper:g}，不属于粘度下降"
                )
    else:
        checks["粘度低于下限(下降)"] = None
        if lower is None:
            reasons.append("规则未配置粘度下限，无法判定粘度下降方向")

    compliant = (
        sample_day is not None
        and not future
        and value_valid
        and unit_valid
        and within_window
        and is_decrease is True
    )

    if compliant:
        calc = (
            f"{diagnosis_day.isoformat()} − {sample_day.isoformat()} = {age_days} 天；"
            f"0 ≤ {age_days} ≤ {validity_days} → 时效合规；"
            f"粘度 {viscosity:g} {unit_canonical} < 下限 {float(lower):g} → 粘度下降"
        )
    else:
        calc = (
            f"诊断日 {diagnosis_day.isoformat()}，采样日 {sample_day.isoformat() if sample_day else '无效'}；"
            f"年龄 {age_days if age_days is not None else '—'} 天，有效期 {validity_days} 天；"
            f"粘度 {viscosity if viscosity is not None else viscosity_raw!r}"
            f"{(' ' + unit_canonical) if unit_canonical else ''}，下限 {lower}"
        )

    return {
        "id": sample_id,
        "油样编号": code,
        "设备编号": _sample_field(sample, "设备编号", "设备ID", "device_code"),
        "采样日期": sample_day_raw,
        "采样日": sample_day.isoformat() if sample_day else None,
        "粘度数值": viscosity_raw,
        "粘度单位": unit_raw,
        "粘度cSt": viscosity,
        "归一单位": unit_canonical,
        "诊断日期": diagnosis_day.isoformat(),
        "采样天数": age_days,
        "有效期天数": validity_days,
        "检查项": checks,
        "未来样品": future,
        "粘度下降": is_decrease,
        "在粘度范围内": in_range,
        "合规": compliant,
        "采信角色": "有效粘度下降样" if compliant else "不予采信",
        "排除原因": reasons,
        "复算算式": calc,
        "原始记录": {
            key: sample.get(key)
            for key in ("status", "状态", "负责人", "附注", "铁谱等级")
            if key in sample
        },
    }


def shift_of(diagnosis_time: Any) -> str:
    """按诊断发生时间给出当班班次（白班 08:00-20:00，夜班 20:00-次日 08:00）。

    只登记到日期（当天故障）时，按当天白班办理口径展示“当班合规样例”。
    """
    if isinstance(diagnosis_time, datetime):
        hour = diagnosis_time.hour
        return "白班" if 8 <= hour < 20 else "夜班"
    if isinstance(diagnosis_time, date):
        return "白班"
    if diagnosis_time not in (None, ""):
        text = str(diagnosis_time).strip()
        if re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", text):
            return "白班"
        normalized = text.replace("T", " ")
        try:
            dt = datetime.strptime(normalized[:16], "%Y-%m-%d %H:%M")
            return "白班" if 8 <= dt.hour < 20 else "夜班"
        except ValueError:
            try:
                dt = datetime.fromisoformat(text)
                return "白班" if 8 <= dt.hour < 20 else "夜班"
            except ValueError:
                return "白班"
    return "白班"


# ---------------------------------------------------------------------------
# 设备级采信结论
# ---------------------------------------------------------------------------

def _device_matches(sample: dict[str, Any], device: dict[str, Any] | None, device_ref: Any) -> bool:
    if device is not None:
        code = device.get("设备编号")
        if code is not None and _sample_field(sample, "设备编号", "设备ID", "device_code") == code:
            return True
        if device.get("id") is not None and str(_sample_field(sample, "设备编号", "设备ID", "device_code")) == str(device["id"]):
            return True
    if device_ref not in (None, ""):
        ref = str(device_ref)
        if str(_sample_field(sample, "设备编号", "设备ID", "device_code")) == ref:
            return True
        if str(sample.get("id")) == ref:
            return True
    return False


def evaluate_lubrication(
    samples: Iterable[dict[str, Any]],
    rule: dict[str, Any] | None,
    *,
    device: dict[str, Any] | None = None,
    device_ref: Any = None,
    diagnosis_time: Any = None,
    evidence_threshold: int | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """对一台设备的全部油样执行证据阈值判定，返回完整采信结论（纯函数）。"""
    config = normalize_rule_config(rule)
    if evidence_threshold is not None:
        config["证据阈值"] = normalize_threshold(evidence_threshold)
    elif device is not None and device.get("证据阈值") not in (None, ""):
        config["证据阈值"] = normalize_threshold(device.get("证据阈值"))

    diagnosis_day = resolve_diagnosis_day(diagnosis_time)
    shift = shift_of(diagnosis_time or diagnosis_day.isoformat())

    matched = [s for s in samples if _device_matches(s, device, device_ref)]
    assessments = [assess_sample(s, config, diagnosis_day) for s in matched]
    valid = [a for a in assessments if a["合规"]]
    excluded = [a for a in assessments if not a["合规"]]
    required = int(config["证据阈值"])
    valid_count = len(valid)
    accepted = valid_count >= required

    device_view = None
    if device is not None:
        device_view = {
            "id": device.get("id"),
            "设备编号": device.get("设备编号"),
            "设备名称": device.get("设备名称"),
            "设备类型": device.get("设备类型"),
            "证据阈值": required,
        }
    else:
        device_view = {"设备编号": device_ref, "证据阈值": required}

    if accepted:
        sample_desc = "、".join(
            f"{a['油样编号']}（采样 {a['采样日']}，{a['采样天数']} 天前，"
            f"粘度 {a['粘度cSt']:g} {a['归一单位']}，低于下限 {float(config['粘度下限']):g}）"
            for a in valid
        )
        summary = (
            f"设备 {device_view.get('设备编号') or device_ref} 本次诊断（{diagnosis_day.isoformat()} {shift}）"
            f"共有 {len(assessments)} 份登记油样，其中 {valid_count} 份为满足 {config['采样有效期天数']} 天时效与"
            f"粘度范围要求的有效粘度下降样：{sample_desc}。达到按设备配置的证据阈值 {required} 份，"
            f"润滑不良采信成立，粘度下降可计入本次模型证据。"
        )
        decision = "采信"
        title = "润滑不良采信结论（有效样品达到设备证据阈值）"
    else:
        reasons = []
        if valid_count == 0:
            reasons.append("没有同时满足粘度下降与采样有效期的油样")
        else:
            reasons.append(f"有效下降样 {valid_count} 份少于设备证据阈值 {required} 份")
        expired = [a for a in excluded if any("时效门槛" in r or "晚于实际诊断" in r for r in a["排除原因"])]
        if expired:
            reasons.append(
                "时效不合格样品：" + "、".join(
                    f"{a['油样编号']}（{a['采样日']}，{a['采样天数']} 天）" for a in expired
                )
            )
        invalid_visc = [a for a in excluded if any("粘度值" in r or "粘度单位" in r for r in a["排除原因"])]
        if invalid_visc:
            reasons.append(
                "粘度值或单位无效样品：" + "、".join(a["油样编号"] for a in invalid_visc)
            )
        summary = (
            f"设备 {device_view.get('设备编号') or device_ref} 本次诊断（{diagnosis_day.isoformat()} {shift}）"
            f"仅有 {valid_count} 份有效粘度下降样，未达到设备证据阈值 {required} 份；"
            + "；".join(reasons)
            + "。润滑不良不予采信，粘度下降不能计入本次模型证据，应通知重新取样。"
        )
        decision = "不予采信"
        title = "润滑不良采信结论（有效样品未达设备证据阈值）"

    recompute_rows = [
        {
            "油样编号": a["油样编号"],
            "采样日": a["采样日"],
            "诊断日": a["诊断日期"],
            "采样天数": a["采样天数"],
            "有效期天数": config["采样有效期天数"],
            "粘度": a["粘度cSt"],
            "单位": a["归一单位"],
            "复算算式": a["复算算式"],
            "判定": "有效" if a["合规"] else "无效：" + "；".join(a["排除原因"]),
        }
        for a in assessments
    ]

    conclusion = {
        "结论类型": FAULT_LUBRICATION + "采信结论",
        "schema": "lubrication-acceptance/v1",
        "accepted": accepted,
        "decision": decision,
        "title": title,
        "fault_type": FAULT_LUBRICATION,
        "device": device_view,
        "device_ref": device_ref,
        "shift": shift,
        "diagnosis_time": str(diagnosis_time) if diagnosis_time not in (None, "") else diagnosis_day.isoformat(),
        "诊断日期": diagnosis_day.isoformat(),
        "rule": {
            "rule_id": config["rule_id"],
            "规则编号": config["规则编号"],
            "设备类型": config["设备类型"],
            "故障类型": config["故障类型"],
            "粘度下限": config["粘度下限"],
            "粘度上限": config["粘度上限"],
            "采样有效期天数": config["采样有效期天数"],
            "有效期上限": MAX_VALIDITY_DAYS,
            "证据阈值": required,
        },
        "evidence_threshold": required,
        "required_valid_count": required,
        "valid_decrease_count": valid_count,
        "total_samples": len(assessments),
        "valid_samples": valid,
        # 前端“告警关联诊断详情-当班合规样例”直接读取该列表。
        "compliant_samples": valid,
        "excluded_samples": excluded,
        "all_samples": assessments,
        "summary": summary,
        "basis": [
            f"规则 {config['规则编号'] or config['rule_id'] or '未编号'}："
            f"适用设备类型「{config['设备类型'] or '未限定'}」，"
            f"粘度范围 [{config['粘度下限'] if config['粘度下限'] is not None else '—'}, "
            f"{config['粘度上限'] if config['粘度上限'] is not None else '∞'}] cSt，"
            f"采样有效期 {config['采样有效期天数']} 天（平台上限 {MAX_VALIDITY_DAYS} 天）",
            f"设备证据阈值：{required} 份有效粘度下降样；本次复算有效 {valid_count} 份",
            *[f"采信样例 {a['油样编号']}：{a['复算算式']}" for a in valid],
            *[f"排除样例 {a['油样编号']}：{'；'.join(a['排除原因']) or '不符合下降条件'}" for a in excluded],
        ],
        "recompute": {
            "formula": (
                "有效下降样 = 粘度值/单位有效 ∧ 粘度 < 粘度下限 ∧ 采样日 ≤ 诊断日 "
                "∧ 0 ≤ (诊断日 − 采样日) ≤ 采样有效期天数；"
                "采信 ⇔ 有效下降样份数 ≥ 设备证据阈值"
            ),
            "inputs": {
                "诊断日期": diagnosis_day.isoformat(),
                "粘度下限": config["粘度下限"],
                "粘度上限": config["粘度上限"],
                "采样有效期天数": config["采样有效期天数"],
                "证据阈值": required,
            },
            "per_sample": recompute_rows,
            "result": f"有效 {valid_count} 份 / 阈值 {required} 份 → {'采信' if accepted else '不予采信'}",
        },
        "generated_at": (generated_at or datetime.now()).isoformat(timespec="seconds"),
    }
    return conclusion


# ---------------------------------------------------------------------------
# 正式诊断规则消费采信结论
# ---------------------------------------------------------------------------

def evaluate_model_evidence(
    conclusion: dict[str, Any],
    rule: dict[str, Any] | None = None,
    *,
    rule_weight: float | None = None,
) -> dict[str, Any]:
    """正式诊断规则消费润滑不良采信结论，判定粘度下降能否计入本次模型证据。

    规则不重新猜样品，只消费采信结论；结论里的样品、日期与复算块保证可复算。
    """
    accepted = bool(conclusion.get("accepted"))
    counted = accepted and int(conclusion.get("valid_decrease_count", 0)) >= int(
        conclusion.get("required_valid_count", 1)
    )
    config = normalize_rule_config(rule) if rule is not None else conclusion.get("rule") or {}
    weight = rule_weight
    if weight is None and rule is not None:
        raw_weight = rule.get("规则权重") if isinstance(rule, dict) else None
        try:
            weight = float(raw_weight) if raw_weight not in (None, "") else None
        except (TypeError, ValueError):
            weight = None

    evidence_items = [
        {
            "油样编号": a.get("油样编号"),
            "采样日": a.get("采样日"),
            "采样天数": a.get("采样天数"),
            "粘度cSt": a.get("粘度cSt"),
            "归一单位": a.get("归一单位"),
            "复算算式": a.get("复算算式"),
        }
        for a in conclusion.get("valid_samples", [])
    ]
    if counted:
        decision = "粘度下降计入本次模型证据"
        reason = (
            f"润滑不良采信结论为「{conclusion.get('decision')}」："
            f"{conclusion.get('valid_decrease_count')} 份有效下降样达到阈值 "
            f"{conclusion.get('required_valid_count')} 份，正式规则据此把粘度下降计入模型证据。"
        )
    else:
        decision = "粘度下降不计入本次模型证据"
        reason = (
            f"润滑不良采信结论为「{conclusion.get('decision')}」："
            f"有效下降样 {conclusion.get('valid_decrease_count')} 份、"
            f"阈值 {conclusion.get('required_valid_count')} 份，"
            "正式规则不能把粘度下降计入本次模型证据，需先重新取样。"
        )

    return {
        "consumer": "正式诊断规则",
        "consumed_conclusion": "lubrication-acceptance/v1",
        "rule_id": config.get("rule_id") or (rule or {}).get("id") if isinstance(rule, dict) else config.get("rule_id"),
        "规则编号": config.get("规则编号") if isinstance(config, dict) else None,
        "fault_type": FAULT_LUBRICATION,
        "conclusion_decision": conclusion.get("decision"),
        "conclusion_accepted": accepted,
        "viscosity_decrease_counted": counted,
        "model_evidence_decision": decision,
        "evidence_weight": weight if weight is not None else 1.0,
        "evidence_items": evidence_items,
        "reason": reason,
        "recompute": conclusion.get("recompute"),
        "basis_summary": conclusion.get("summary"),
    }
