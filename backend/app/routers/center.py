"""润滑时效证据与诊断办理的专用接口。

通用资源路由（/api/{module}）仍负责 18 个模块的查询/登记/动作；本路由在其
之前注册，提供题目要求的跨模块时效判定、规则配置、采样更正与诊断签发核验。
所有业务判断都在 app.services 中完成，路由层只做参数分派与回执组装。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.scenario import reset_fixture, run_narrative
from app.services import SERVICES
from app.store import store

router = APIRouter(tags=["润滑时效证据与诊断办理"])


def lubrication():
    return SERVICES["lubrication"]


def diagnosis():
    return SERVICES["diagnosis"]


def _conclusion_of(case: dict[str, Any] | None) -> dict[str, Any] | None:
    if not case:
        return None
    return case.get("conclusion") or case.get("latest_conclusion")


# ---------------------------------------------------------------------------
# 证据采信：可复算的润滑不良结论
# ---------------------------------------------------------------------------

@router.get("/api/lubrication/evidence")
def get_evidence(
    device: str | None = Query(default=None),
    device_id: int | None = Query(default=None),
    diagnosis_time: str | None = Query(default=None),
    rule_id: str | None = Query(default=None),
    equipment_type: str | None = Query(default=None),
) -> dict[str, Any]:
    """按设备 + 诊断发生时间复算润滑不良采信结论（GET 便于脚本/浏览器核对）。"""
    device_ref = device if device is not None else device_id
    return lubrication().evaluate_for_device(
        device_ref,
        diagnosis_time=diagnosis_time,
        rule_id=rule_id,
        equipment_type=equipment_type,
    )


@router.post("/api/lubrication/evidence")
def post_evidence(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """提交设备/诊断时间/规则参数，返回逐样可复算的采信结论。"""
    device_ref = (
        body.get("device_ref")
        or body.get("device")
        or body.get("device_id")
        or body.get("设备编号")
        or body.get("设备ID")
    )
    conclusion = lubrication().evaluate_for_device(
        device_ref,
        diagnosis_time=body.get("diagnosis_time") or body.get("诊断时间"),
        rule_id=body.get("rule_id") or body.get("规则编号"),
        equipment_type=body.get("equipment_type") or body.get("设备类型"),
        evidence_threshold=body.get("evidence_threshold") or body.get("证据阈值"),
    )
    record = lubrication().save_conclusion(conclusion) if body.get("persist") else None
    return {"ok": True, "message": conclusion["summary"], "conclusion": conclusion, "record": record}


# ---------------------------------------------------------------------------
# 同类设备值班员配置诊断规则：粘度范围 + 采样有效期（7 天上限）
# ---------------------------------------------------------------------------

@router.post("/api/lubrication/rule-config")
@router.post("/api/lubrication/rules/config")
def configure_lubrication_rule(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    rule, message = lubrication().configure_rule(
        equipment_type=body.get("equipment_type") or body.get("设备类型") or "",
        viscosity_min=body.get("viscosity_min") if body.get("viscosity_min") is not None else body.get("粘度下限"),
        viscosity_max=body.get("viscosity_max") if body.get("viscosity_max") is not None else body.get("粘度上限"),
        validity_days=body.get("validity_days", body.get("采样有效期天数", 7)),
        evidence_threshold=body.get("evidence_threshold", body.get("证据阈值", 1)),
        rule_id=body.get("rule_id"),
        rule_code=body.get("rule_code") or body.get("规则编号"),
        operator=body.get("operator") or body.get("值班员"),
        owner=body.get("owner") or body.get("负责人"),
        remark=body.get("remark") or body.get("附注"),
    )
    return {"ok": rule is not None, "message": message, "rule": rule}


@router.get("/api/lubrication/rules")
def list_lubrication_rules(equipment_type: str | None = Query(default=None)) -> dict[str, Any]:
    items = lubrication().list_rule_configs(equipment_type=equipment_type)
    return {"items": items, "total": len(items)}


@router.get("/api/lubrication/conclusions")
def list_acceptance_conclusions() -> dict[str, Any]:
    """维修人员调阅已出具的润滑不良采信结论存档。"""
    rows = store.rows("lubrication_conclusion")
    items = [
        {
            "id": row.get("id"),
            "结论编号": row.get("结论编号"),
            "accepted": row.get("accepted"),
            "decision": row.get("decision"),
            "title": row.get("title"),
            "summary": row.get("summary"),
            "设备编号": (row.get("device") or {}).get("设备编号") or row.get("device_ref"),
            "诊断日期": row.get("诊断日期"),
            "valid_decrease_count": row.get("valid_decrease_count"),
            "required_valid_count": row.get("required_valid_count"),
            "created_at": row.get("created_at"),
        }
        for row in rows
    ]
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------------------
# 油样更正（采样日期 / 粘度 / 单位），保留更正历史
# ---------------------------------------------------------------------------

@router.post("/api/lubrication/samples/{sample_id}/correct")
@router.post("/api/lubrication/{sample_id}/correct")
def correct_sample(sample_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    entry, message = lubrication().correct_sample(
        sample_id,
        采样日期=body.get("采样日期") or body.get("sample_date"),
        粘度数值=body.get("粘度数值") if body.get("粘度数值") is not None else body.get("viscosity_value"),
        粘度单位=body.get("粘度单位") or body.get("viscosity_unit"),
        reason=body.get("reason") or body.get("更正原因"),
        operator=body.get("operator") or body.get("更正人"),
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


# ---------------------------------------------------------------------------
# 诊断办理：试算 → 受理（待签）→ 值班员签发核验
# ---------------------------------------------------------------------------

@router.post("/api/diagnosis/trials")
@router.post("/api/diagnosis/trial")
def create_diagnosis_trial(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    case, missing = diagnosis().create_entry(body)
    if case is None:
        return {"ok": False, "message": f"诊断试算创建失败：{'、'.join(missing)}", "diagnosis": None}
    return {
        "ok": True,
        "message": f"诊断 {case['诊断编号']} 试算完成：{case['conclusion']['decision']}",
        "diagnosis": case,
        "entry": case,
        "conclusion": case["conclusion"],
    }


@router.post("/api/diagnosis/{case_id}/accept")
def accept_diagnosis(case_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    case, message = diagnosis().accept(case_id, actor=body.get("actor") or body.get("operator"))
    return {
        "ok": case is not None,
        "message": message,
        "diagnosis": case,
        "entry": case,
        "conclusion": _conclusion_of(case),
        "notice": (case or {}).get("resample_notice"),
    }


@router.post("/api/diagnosis/{case_id}/sign")
def sign_diagnosis(case_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    case, message = diagnosis().sign(case_id, actor=body.get("actor") or body.get("operator"))
    return {
        "ok": case is not None,
        "signed": bool(case and case.get("status") == "已签发"),
        "signable": bool(case and case.get("signable")),
        "message": message,
        "diagnosis": case,
        "entry": case,
        "conclusion": _conclusion_of(case),
        "model_evidence": (case or {}).get("model_evidence"),
        "notice": (case or {}).get("resample_notice"),
    }


@router.post("/api/diagnosis/{case_id}/resample")
def request_resample(case_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    case, message = diagnosis().request_resample(
        case_id, reason=body.get("reason") or body.get("原因"), actor=body.get("actor") or body.get("operator")
    )
    return {
        "ok": case is not None,
        "message": message,
        "diagnosis": case,
        "entry": case,
        "notice": (case or {}).get("resample_notice"),
    }


@router.get("/api/diagnosis/{case_id}/conclusion")
def get_diagnosis_conclusion(case_id: int) -> dict[str, Any]:
    case = diagnosis().get_entry(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"诊断单 {case_id} 不存在或已归档")
    return {
        "diagnosis": case,
        "conclusion": _conclusion_of(case),
        "model_evidence": case.get("model_evidence"),
        "compliant_samples": (case.get("conclusion") or {}).get("compliant_samples", []),
    }


@router.post("/api/diagnosis/{case_id}/rule-evaluation")
def evaluate_diagnosis_rule(case_id: int) -> dict[str, Any]:
    case, evidence, message = diagnosis().rule_evaluation(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "diagnosis": case, "model_evidence": evidence}


@router.get("/api/resample-requests")
def list_resample_requests() -> dict[str, Any]:
    rows = store.rows("resample_request")
    return {"items": rows, "total": len(rows)}


# ---------------------------------------------------------------------------
# S11 标准场景：重建夹具 / 一键办理完整剧情（验收与演示用）
# ---------------------------------------------------------------------------

@router.post("/api/scenario/s11-reset")
def scenario_s11_reset() -> dict[str, Any]:
    fixture = reset_fixture(force=True)
    return {"ok": True, "message": "S11 润滑时效场景夹具已按当天日期重建", "fixture": fixture}


@router.post("/api/scenario/s11-script")
def scenario_s11_script() -> dict[str, Any]:
    result = run_narrative()
    return {"ok": True, "message": "S11 剧情已按 受理 6 天样 → 更正为 8 天 → 待签核验 顺序办理", "result": result}
