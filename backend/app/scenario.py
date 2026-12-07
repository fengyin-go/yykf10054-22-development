"""S11 润滑时效证据场景的演示夹具与标准办理脚本。

日期全部相对运行当天计算，保证“6 天前有效 / 9 天前超期 / 更正为 8 天后超期 /
规则 7 天上限 / 当天故障”的边界在任何日期运行都可复算。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.services import SERVICES
from app.store import store

SCENARIO_DEVICE_CODE = "S11-PUMP-01"
SCENARIO_DEVICE_NAME = "S11 一号循环油泵"
SCENARIO_DEVICE_TYPE = "往复式柱塞泵"
SCENARIO_RULE_CODE = "RULE-LUB-S11"
SAMPLE_A_CODE = "LUB-S11-A"  # 初登 6 天前，试算依据；随后更正为 8 天前
SAMPLE_B_CODE = "LUB-S11-B"  # 9 天前，始终跨过 7 天门槛
ALARM_CODE = "ALM-S11-TODAY"


def date_map(today: date | None = None) -> dict[str, str]:
    today = today or date.today()
    return {
        "today": today.isoformat(),
        "minus_6": (today - timedelta(days=6)).isoformat(),
        "minus_8": (today - timedelta(days=8)).isoformat(),
        "minus_9": (today - timedelta(days=9)).isoformat(),
        "validity_days": 7,
    }


def _purge(module: str, predicate) -> None:
    with store.edit(module):
        rows = store.rows(module)
        rows[:] = [row for row in rows if not predicate(row)]


def reset_fixture(*, force: bool = True) -> dict[str, Any]:
    """重建 S11 场景夹具（稳定编号，可重复执行）。"""
    dm = date_map()
    if force:
        _purge("device", lambda r: r.get("设备编号") == SCENARIO_DEVICE_CODE)
        _purge("rule", lambda r: r.get("规则编号") == SCENARIO_RULE_CODE or "[S11]" in str(r.get("附注", "")))
        _purge(
            "lubrication",
            lambda r: r.get("油样编号") in (SAMPLE_A_CODE, SAMPLE_B_CODE) or "[S11]" in str(r.get("附注", "")),
        )
        _purge(
            "diagnosis",
            lambda r: r.get("设备编号") == SCENARIO_DEVICE_CODE
            or str(r.get("诊断编号", "")).startswith("DIAG-S11")
            or "[S11]" in str(r.get("附注", "")),
        )
        _purge("resample_request", lambda r: r.get("设备编号") == SCENARIO_DEVICE_CODE)
        _purge(
            "lubrication_conclusion",
            lambda r: r.get("device", {}).get("设备编号") == SCENARIO_DEVICE_CODE
            or r.get("device_ref") == SCENARIO_DEVICE_CODE,
        )

    device_svc = SERVICES["device"]
    lub = SERVICES["lubrication"]

    device, missing = device_svc.create_entry(
        {
            "设备编号": SCENARIO_DEVICE_CODE,
            "设备名称": SCENARIO_DEVICE_NAME,
            "设备类型": SCENARIO_DEVICE_TYPE,
            "安装日期": (date.today() - timedelta(days=180)).isoformat(),
            "负责人": "值班员甲",
            "证据阈值": "1",
            "附注": "[S11] 润滑时效证据阈值场景设备",
        }
    )
    if device is None:  # 理论上不会发生
        raise RuntimeError(f"S11 设备创建失败：{missing}")

    rule, rule_msg = lub.configure_rule(
        equipment_type=SCENARIO_DEVICE_TYPE,
        viscosity_min=40.0,
        viscosity_max=100.0,
        validity_days=7,
        evidence_threshold=1,
        rule_code=SCENARIO_RULE_CODE,
        operator="值班员甲",
        owner="值班员甲",
        remark="[S11] 同类设备值班员配置：粘度范围 40~100 cSt，采样有效期 7 天上限，证据阈值 1 份",
    )

    def make_sample(code: str, day_key: str, viscosity: str, note: str) -> dict[str, Any]:
        existing = next((r for r in store.rows("lubrication") if r.get("油样编号") == code), None)
        if existing is not None and not force:
            return existing
        sample, _ = lub.create_entry(
            {
                "油样编号": code,
                "设备编号": SCENARIO_DEVICE_CODE,
                "采样日期": dm[day_key],
                "粘度数值": viscosity,
                "粘度单位": "cSt",
                "铁谱等级": "正常",
                "负责人": "油样化验员",
                "附注": f"[S11] {note}",
            }
        )
        # 登记后执行油样确认，使其成为正式已确认检测记录（判定本身不依赖状态）。
        lub.run_action(sample["id"], "油样确认")
        return lub.get_entry(sample["id"])

    sample_a = make_sample(SAMPLE_A_CODE, "minus_6", "32.5", "6 天前粘度下降样，首笔试算依据")
    sample_b = make_sample(SAMPLE_B_CODE, "minus_9", "30.0", "9 天前粘度下降样，跨过 7 天时效门槛")

    return {
        "dates": dm,
        "device": {"id": device["id"], "设备编号": SCENARIO_DEVICE_CODE, "证据阈值": device.get("证据阈值")},
        "rule": {"id": rule["id"], "规则编号": rule["规则编号"], "message": rule_msg},
        "samples": {
            SAMPLE_A_CODE: {"id": sample_a["id"], "采样日期": sample_a["采样日期"], "粘度数值": sample_a["粘度数值"]},
            SAMPLE_B_CODE: {"id": sample_b["id"], "采样日期": sample_b["采样日期"], "粘度数值": sample_b["粘度数值"]},
        },
        "alarm_code": ALARM_CODE,
    }


def run_narrative() -> dict[str, Any]:
    """按题目顺序完整办理 S11 剧情，返回每一步的可核对结果。"""
    lub = SERVICES["lubrication"]
    diag = SERVICES["diagnosis"]
    trace: list[dict[str, Any]] = []

    fixture = reset_fixture(force=True)
    trace.append({"step": "0-载入夹具", "result": fixture})

    today = fixture["dates"]["today"]
    sample_a_id = fixture["samples"][SAMPLE_A_CODE]["id"]

    # 1) 试算前核对：6 天样有效、9 天样不合格。
    initial = lub.evaluate_for_device(SCENARIO_DEVICE_CODE, diagnosis_time=today)
    trace.append(
        {
            "step": "1-试算前证据核对",
            "accepted": initial["accepted"],
            "valid_count": initial["valid_decrease_count"],
            "valid_codes": [a["油样编号"] for a in initial["valid_samples"]],
            "excluded": [
                {"油样编号": a["油样编号"], "采样日": a["采样日"], "采样天数": a["采样天数"], "排除原因": a["排除原因"]}
                for a in initial["excluded_samples"]
            ],
            "summary": initial["summary"],
        }
    )

    # 2) 发起一笔当天故障（关联告警）的诊断试算。
    case, _ = diag.create_entry(
        {
            "诊断编号": "DIAG-S11-001",
            "设备编号": SCENARIO_DEVICE_CODE,
            "关联告警": ALARM_CODE,
            "alarm": {
                "告警编号": ALARM_CODE,
                "告警级别": "重要",
                "触发条件": f"{SCENARIO_DEVICE_NAME} 振动/温度异常并关联润滑不良线索",
                "告警时间": f"{today}T09:30:00",
            },
            "诊断时间": f"{today}T10:00:00",
            "operator": "值班员甲",
            "附注": "[S11] 当天故障诊断试算",
        }
    )
    trace.append(
        {
            "step": "2-发起试算",
            "diagnosis_id": case["id"],
            "诊断编号": case["诊断编号"],
            "status": case["status"],
            "accepted": case["conclusion"]["accepted"],
            "compliant_samples": [a["油样编号"] for a in case["conclusion"]["compliant_samples"]],
        }
    )

    # 3) 核对并受理；原试算交值班员待签。
    accepted_case, accept_msg = diag.accept(case["id"], actor="值班长")
    trace.append(
        {
            "step": "3-核对受理",
            "diagnosis_id": accepted_case["id"],
            "status": accepted_case["status"],
            "message": accept_msg,
            "accepted_basis_codes": [a["油样编号"] for a in (accepted_case.get("accepted_conclusion") or {}).get("valid_samples", [])],
        }
    )

    # 4) 将 6 天样品更正为 8 天。
    corrected, correct_msg = lub.correct_sample(
        sample_a_id,
        采样日期=fixture["dates"]["minus_8"],
        reason="[S11] 采样日期登记错误，由 6 天前更正为 8 天前",
        operator="油样化验员",
    )
    trace.append(
        {
            "step": "4-更正6天样品为8天",
            "sample_id": sample_a_id,
            "new_date": corrected["采样日期"],
            "corrections": corrected.get("corrections", [])[-1:],
            "message": correct_msg,
        }
    )

    # 5) 办理刚才那笔待签诊断：必须按更正后日期复算并给出签发资格结论。
    signed_case, sign_msg = diag.sign(case["id"], actor="值班员甲")
    trace.append(
        {
            "step": "5-办理待签诊断",
            "diagnosis_id": signed_case["id"],
            "status": signed_case["status"],
            "signable": signed_case.get("signable"),
            "signature_blocked": signed_case.get("signature_blocked"),
            "message": sign_msg,
            "latest_valid_count": signed_case["latest_conclusion"]["valid_decrease_count"],
            "latest_excluded": [
                {"油样编号": a["油样编号"], "采样日": a["采样日"], "采样天数": a["采样天数"], "排除原因": a["排除原因"]}
                for a in signed_case["latest_conclusion"]["excluded_samples"]
            ],
            "model_evidence_counted": signed_case["model_evidence"]["viscosity_decrease_counted"],
            "model_evidence_decision": signed_case["model_evidence"]["model_evidence_decision"],
            "resample_notice": signed_case.get("resample_notice"),
        }
    )

    # 6) 更正之后新发起的诊断：仍按更正后的 8 天日期办理。
    new_case, _ = diag.create_entry(
        {
            "诊断编号": "DIAG-S11-002",
            "设备编号": SCENARIO_DEVICE_CODE,
            "关联告警": ALARM_CODE,
            "诊断时间": f"{today}T11:00:00",
            "operator": "值班员乙",
            "附注": "[S11] 更正后新发起诊断",
        }
    )
    trace.append(
        {
            "step": "6-更正后新发起诊断",
            "diagnosis_id": new_case["id"],
            "诊断编号": new_case["诊断编号"],
            "status": new_case["status"],
            "accepted": new_case["conclusion"]["accepted"],
            "valid_count": new_case["conclusion"]["valid_decrease_count"],
            "sample_a_assessment": next(
                (a for a in new_case["conclusion"]["all_samples"] if a["油样编号"] == SAMPLE_A_CODE),
                None,
            ),
            "summary": new_case["conclusion"]["summary"],
        }
    )

    return {"dates": fixture["dates"], "trace": trace}
