"""诊断办理领域服务：把润滑不良采信结论接入正式诊断流程。

状态流转（只在本服务内做业务判断）：

    试算 --核对受理(证据阈值通过)--> 待签 --值班员办理签发(按最新数据复算)--> 已签发
      │                               │
      └─ 核对未通过                   └─ 签发资格核验未通过（如采样日期被更正后超期）
                                      --> 待重新取样 + 重新取样通知

关键规则：待签诊断在“办理签发”时必须按油样当前登记数据与更正后的采样日期
重新复算；受理时的旧采信结论只作为依据快照保留，不能替代签发时的核验。
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.lubrication_evidence import (
    FAULT_LUBRICATION,
    evaluate_model_evidence,
)
from app.store import store


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class DiagnosisService(BaseModuleService):
    MODULE = "diagnosis"
    ENTITY = "诊断单"
    OPERATION_TERM = "诊断办理"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "诊断编号",
        "设备编号",
        "关联告警",
        "故障类型",
        "诊断时间",
        "诊断阶段",
        "值班员",
        "负责人",
        "附注",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["试算", "待签", "已签发", "待重新取样", "已撤回"]
    ACTION_RULES = {
        "核对受理": "待签",
        "值班员签发": "已签发",
        "通知重新取样": "待重新取样",
        "撤回诊断": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回诊断"]

    #: 通用动作入口接受的中文动作别名，全部走证据感知的状态机。
    WORKFLOW_ACTIONS = {
        "核对受理": "accept",
        "受理": "accept",
        "核对受理诊断": "accept",
        "值班员签发": "sign",
        "签发": "sign",
        "签发诊断": "sign",
        "办理待签": "sign",
        "待签办理": "sign",
        "办理签发": "sign",
        "通知重新取样": "resample",
        "重新取样": "resample",
    }

    # ------------------------------------------------------------------
    # 试算：登记一笔关联告警/当天故障的诊断，并立即产出采信结论
    # ------------------------------------------------------------------

    def _lubrication(self):
        # 延迟导入注册表，避免 services 包初始化阶段的循环导入。
        from app.services import SERVICES

        return SERVICES["lubrication"]

    def _build_trial(self, values: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        lub = self._lubrication()
        device_ref = (
            values.get("device_ref")
            or values.get("device_id")
            or values.get("设备编号")
            or values.get("设备ID")
            or values.get("设备")
        )
        diagnosis_time = values.get("diagnosis_time") or values.get("诊断时间")
        rule_id = values.get("rule_id") or values.get("ruleId") or values.get("规则编号")
        device = lub.find_device(device_ref) if device_ref not in (None, "") else None

        conclusion = lub.evaluate_for_device(
            device_ref=device_ref,
            diagnosis_time=diagnosis_time,
            rule_id=rule_id,
            device=device,
        )
        rule_row = lub.resolve_rule(
            rule_id=rule_id,
            equipment_type=(device or {}).get("设备类型") or conclusion["rule"].get("设备类型"),
        )
        model_evidence = evaluate_model_evidence(conclusion, rule_row)

        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        alarm = values.get("alarm") if isinstance(values.get("alarm"), dict) else None
        alarm_ref = (
            values.get("alarm_ref")
            or values.get("关联告警")
            or values.get("告警编号")
            or (alarm or {}).get("告警编号")
            or ""
        )
        actor = values.get("operator") or values.get("值班员") or values.get("负责人") or ""
        now = _now()
        code = values.get("诊断编号") or f"DIAG-{new_id:04d}"
        case = {
            "id": new_id,
            "诊断编号": str(code),
            "设备编号": (device or {}).get("设备编号", str(device_ref or "")),
            "设备名称": (device or {}).get("设备名称") or values.get("设备名称") or "",
            "设备类型": (device or {}).get("设备类型")
            or values.get("设备类型")
            or conclusion["rule"].get("设备类型")
            or "",
            "关联告警": str(alarm_ref or ""),
            "告警快照": alarm or ({"告警编号": str(alarm_ref)} if alarm_ref else None),
            "故障类型": FAULT_LUBRICATION,
            "诊断时间": conclusion["diagnosis_time"],
            "诊断日期": conclusion["诊断日期"],
            "班次": conclusion["shift"],
            "诊断阶段": "试算",
            "值班员": str(actor or ""),
            "负责人": str(values.get("负责人") or actor or ""),
            "附注": str(values.get("remark") or values.get("附注") or ""),
            "status": "试算",
            "pending": True,
            "abnormal": not bool(conclusion["accepted"]),
            "rule_id": conclusion["rule"].get("rule_id"),
            "rule_snapshot": conclusion["rule"],
            "trial_conclusion": conclusion,
            "conclusion": conclusion,
            "latest_conclusion": conclusion,
            "accepted_conclusion": None,
            "signed_conclusion": None,
            "model_evidence": model_evidence,
            "signable": bool(conclusion["accepted"]),
            "signature_blocked": False,
            "resample_notice": None,
            "notices": [],
            "events": [
                {
                    "at": now,
                    "event": "发起试算",
                    "actor": actor,
                    "detail": conclusion["summary"],
                }
            ],
        }
        rows.append(case)
        return case

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 基类 create_entry 已持有 diagnosis 模块事务，这里只构造试算单。
        return self._build_trial(values or {}, store.rows(self.MODULE)), []

    # ------------------------------------------------------------------
    # 复算与通知
    # ------------------------------------------------------------------

    def _reevaluate(self, case: dict[str, Any]) -> dict[str, Any]:
        return self._lubrication().evaluate_for_device(
            device_ref=case.get("设备编号"),
            diagnosis_time=case.get("诊断时间"),
            rule_id=case.get("rule_id"),
            equipment_type=case.get("设备类型"),
        )

    def _build_notice(self, case: dict[str, Any], conclusion: dict[str, Any], stage: str) -> dict[str, Any]:
        required = int(conclusion.get("required_valid_count", 1))
        valid = int(conclusion.get("valid_decrease_count", 0))
        now = _now()
        notice_no = f"RS-{case.get('诊断编号')}-{now.replace('-', '').replace(':', '').replace('T', '')[:14]}"
        previous = case.get("accepted_conclusion") or {}
        previous_codes = [a.get("油样编号") for a in previous.get("valid_samples", [])]
        return {
            "通知编号": notice_no,
            "诊断编号": case.get("诊断编号"),
            "诊断单id": case.get("id"),
            "设备编号": case.get("设备编号"),
            "设备名称": case.get("设备名称"),
            "关联告警": case.get("关联告警"),
            "办理环节": stage,
            "通知对象": "维修人员",
            "通知方式": "工作台待办 + 现场通知",
            "通知时间": now,
            "状态": "已通知",
            "当前有效份数": valid,
            "证据阈值": required,
            "原受理采信样例": previous_codes,
            "原因": conclusion.get("summary", ""),
            "缺失证据": f"还需 {max(0, required - valid)} 份同时满足粘度下降与 {conclusion.get('rule', {}).get('采样有效期天数', 7)} 天有效期的油样",
            "处置要求": "请重新取样，登记真实采样日期、粘度数值与有效单位；新样品经时效与阈值复算通过后再发起/恢复诊断签发",
        }

    def _archive_notice(self, notice: dict[str, Any]) -> dict[str, Any]:
        with store.edit("resample_request"):
            rows = store.rows("resample_request")
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            record = {"id": new_id, "status": "已通知", "pending": True, "abnormal": True, **notice}
            rows.append(record)
            return record

    def _append_event(self, case: dict[str, Any], event: str, detail: str, actor: str = "") -> None:
        case.setdefault("events", []).append({"at": _now(), "event": event, "actor": actor, "detail": detail})

    # ------------------------------------------------------------------
    # 核对受理
    # ------------------------------------------------------------------

    def accept(self, case_id: int, *, actor: str | None = None) -> tuple[dict[str, Any] | None, str]:
        notice: dict[str, Any] | None = None
        with store.edit(self.MODULE):
            case = store.find(self.MODULE, case_id)
            if case is None:
                return None, f"诊断单 {case_id} 不存在或已归档"
            if case.get("status") != "试算":
                return case, f"诊断 {case.get('诊断编号')} 当前状态为「{case.get('status')}」，仅试算单需要核对受理"

            conclusion = self._reevaluate(case)
            case["latest_conclusion"] = conclusion
            case["conclusion"] = conclusion
            actor = actor or case.get("值班员") or "值班员"

            if conclusion["accepted"]:
                case["accepted_conclusion"] = deepcopy(conclusion)
                case["status"] = "待签"
                case["诊断阶段"] = "待签"
                case["pending"] = True
                case["abnormal"] = False
                case["signable"] = True
                self._append_event(
                    case,
                    "核对受理",
                    f"核对通过并受理：{conclusion['summary']} 试算已交值班员待签。",
                    actor,
                )
                message = (
                    f"诊断 {case['诊断编号']} 已核对受理，状态转为「待签」。"
                    f"采信结论：{conclusion['decision']}（有效下降样 {conclusion['valid_decrease_count']}/"
                    f"阈值 {conclusion['required_valid_count']}）。{conclusion['summary']}"
                )
                return case, message

            notice = self._build_notice(case, conclusion, "核对受理")
            case["status"] = "待重新取样"
            case["诊断阶段"] = "待重新取样"
            case["pending"] = True
            case["abnormal"] = True
            case["signable"] = False
            case["resample_notice"] = notice
            case.setdefault("notices", []).append(notice)
            self._append_event(
                case,
                "核对受理未通过",
                f"证据阈值不满足，已通知重新取样：{conclusion['summary']}",
                actor,
            )
            message = (
                f"诊断 {case['诊断编号']} 核对受理未通过：{conclusion['summary']} "
                f"已生成重新取样通知 {notice['通知编号']}。"
            )

        self._archive_notice(notice)
        return case, message

    # ------------------------------------------------------------------
    # 值班员办理待签（签发资格按最新数据复算）
    # ------------------------------------------------------------------

    def sign(self, case_id: int, *, actor: str | None = None) -> tuple[dict[str, Any] | None, str]:
        notice: dict[str, Any] | None = None
        with store.edit(self.MODULE):
            case = store.find(self.MODULE, case_id)
            if case is None:
                return None, f"诊断单 {case_id} 不存在或已归档"
            if case.get("status") == "已签发":
                return case, f"诊断 {case.get('诊断编号')} 已签发，依据仍然有效，无需重复办理"
            if case.get("status") != "待签":
                return None, (
                    f"诊断 {case.get('诊断编号')} 当前状态为「{case.get('status')}」，"
                    "只有已受理的「待签」诊断可由值班员办理签发"
                )

            # 关键：按油样当前数据（含更正后的采样日期）重新复算，不沿用受理快照。
            conclusion = self._reevaluate(case)
            rule_row = self._lubrication().resolve_rule(
                rule_id=case.get("rule_id"), equipment_type=case.get("设备类型")
            )
            evidence = evaluate_model_evidence(conclusion, rule_row)
            case["latest_conclusion"] = conclusion
            case["conclusion"] = conclusion
            case["model_evidence"] = evidence
            actor = actor or case.get("值班员") or "值班员"

            if conclusion["accepted"] and evidence["viscosity_decrease_counted"]:
                case["status"] = "已签发"
                case["诊断阶段"] = "已签发"
                case["pending"] = False
                case["abnormal"] = False
                case["signable"] = True
                case["signature_blocked"] = False
                case["signed_at"] = _now()
                case["signed_by"] = actor
                case["signed_conclusion"] = deepcopy(conclusion)
                self._append_event(
                    case,
                    "值班员签发",
                    f"签发通过：{evidence['model_evidence_decision']}。{conclusion['summary']}",
                    actor,
                )
                message = (
                    f"诊断 {case['诊断编号']} 签发通过：{evidence['model_evidence_decision']}。"
                    f"签发时复算 {conclusion['valid_decrease_count']} 份有效下降样达到阈值 "
                    f"{conclusion['required_valid_count']}；显示的样品、采样日期与复算算式可在诊断详情中逐项核对。"
                )
                return case, message

            previous = case.get("accepted_conclusion") or {}
            previous_codes = "、".join(a.get("油样编号", "") for a in previous.get("valid_samples", [])) or "无"
            window_days = conclusion.get("rule", {}).get("采样有效期天数", 7)
            notice = self._build_notice(case, conclusion, "待签诊断签发核验")
            case["status"] = "待重新取样"
            case["诊断阶段"] = "待重新取样"
            case["pending"] = True
            case["abnormal"] = True
            case["signable"] = False
            case["signature_blocked"] = True
            case["blocked_reason"] = evidence["reason"]
            case["resample_notice"] = notice
            case.setdefault("notices", []).append(notice)
            self._append_event(
                case,
                "签发资格核验未通过",
                (
                    f"受理时采信样例 {previous_codes} 按更正后数据复算不再满足 {window_days} 天有效期/阈值；"
                    f"正式规则判定：{evidence['model_evidence_decision']}。已通知重新取样 {notice['通知编号']}。"
                ),
                actor,
            )
            message = (
                f"办理待签诊断 {case['诊断编号']}：已受理的诊断依据已不具备签发资格。"
                f"受理时采信的样品 {previous_codes}，按更正后的采样日期与规则 {window_days} 天有效期重新复算，"
                f"当前有效粘度下降样仅 {conclusion['valid_decrease_count']} 份（阈值 "
                f"{conclusion['required_valid_count']} 份）；正式诊断规则判定「{evidence['model_evidence_decision']}」。"
                f"因此本笔诊断不能签发，已向维修人员发出重新取样通知 {notice['通知编号']}，"
                "需取得时效与粘度均合规的新油样后重新办理。"
            )

        self._archive_notice(notice)
        return case, message

    # ------------------------------------------------------------------
    # 显式通知重新取样
    # ------------------------------------------------------------------

    def request_resample(
        self, case_id: int, *, reason: str | None = None, actor: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        notice: dict[str, Any] | None = None
        with store.edit(self.MODULE):
            case = store.find(self.MODULE, case_id)
            if case is None:
                return None, f"诊断单 {case_id} 不存在或已归档"
            conclusion = case.get("latest_conclusion") or case.get("conclusion") or self._reevaluate(case)
            notice = self._build_notice(case, conclusion, "人工发起重新取样")
            if reason:
                notice["人工说明"] = reason
            case["status"] = "待重新取样"
            case["诊断阶段"] = "待重新取样"
            case["pending"] = True
            case["abnormal"] = True
            case["signable"] = False
            case["resample_notice"] = notice
            case.setdefault("notices", []).append(notice)
            self._append_event(case, "通知重新取样", reason or notice["原因"], actor or "值班员")
            message = f"诊断 {case['诊断编号']} 已通知维修人员重新取样（通知编号 {notice['通知编号']}）。"

        self._archive_notice(notice)
        return case, message

    # ------------------------------------------------------------------
    # 正式规则证据判定（供诊断详情/独立接口调用）
    # ------------------------------------------------------------------

    def rule_evaluation(self, case_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
        case = self.get_entry(case_id)
        if case is None:
            return None, None, f"诊断单 {case_id} 不存在或已归档"
        conclusion = case.get("conclusion") or self._reevaluate(case)
        rule_row = self._lubrication().resolve_rule(
            rule_id=case.get("rule_id"), equipment_type=case.get("设备类型")
        )
        evidence = evaluate_model_evidence(conclusion, rule_row)
        return case, evidence, "正式诊断规则已消费润滑不良采信结论并完成证据计入判定"

    # ------------------------------------------------------------------
    # 通用动作入口分派
    # ------------------------------------------------------------------

    #: 语义别名，便于外部按业务动词调用。
    accept_diagnosis = accept
    sign_diagnosis = sign
    request_resample_notice = request_resample

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        handler = self.WORKFLOW_ACTIONS.get(action)
        if handler == "accept":
            return self.accept(entry_id)
        if handler == "sign":
            return self.sign(entry_id)
        if handler == "resample":
            return self.request_resample(entry_id)
        return super().run_action(entry_id, action)
