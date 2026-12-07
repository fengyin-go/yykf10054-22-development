"""润滑油分析领域服务：油样登记、采样日期/粘度更正留痕、时效证据采信。

业务约定（对应润滑不良时效证据需求）：

* 油样按设备编号归属，规则按设备类型由同类设备值班员配置粘度范围与
  采样有效期（7 天上限），设备上另有“证据阈值”（至少几份有效下降样）。
* 采信判定全部落在 ``lubrication_evidence`` 纯引擎中，输入是登记的样品、
  规则快照与实际诊断发生日期，结论中的复算块可逐样重算。
* 采样日期更正会保留完整更正历史；已受理/待签诊断在办理签发时按更正后的
  最新数据重新判定，不沿用受理时的旧结论。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.lubrication_evidence import (
    DEFAULT_VALIDITY_DAYS,
    FAULT_LUBRICATION,
    MAX_VALIDITY_DAYS,
    RuleConfigError,
    evaluate_lubrication,
    normalize_rule_config,
    normalize_threshold,
    normalize_validity_days,
)
from app.store import store


class LubricationService(BaseModuleService):
    MODULE = "lubrication"
    ENTITY = "润滑油样"
    OPERATION_TERM = "油样确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "油样编号",
        "设备编号",
        "采样日期",
        "粘度数值",
        "粘度单位",
        "铁谱等级",
        "负责人",
        "附注",
    ]
    REQUIRED_FIELDS = ["油样编号", "采样日期", "粘度数值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"油样确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 设备与规则解析
    # ------------------------------------------------------------------

    def find_device(self, device_ref: Any) -> dict[str, Any] | None:
        """按设备台账 id 或设备编号定位设备。"""
        if device_ref in (None, ""):
            return None
        text = str(device_ref).strip()
        if text.isdigit():
            row = store.find("device", int(text))
            if row is not None:
                return row
        return next(
            (
                row
                for row in store.rows("device")
                if str(row.get("设备编号", "")) == text or str(row.get("id")) == text
            ),
            None,
        )

    def resolve_rule(
        self,
        *,
        rule_id: Any = None,
        equipment_type: str | None = None,
    ) -> dict[str, Any] | None:
        """定位润滑不良诊断规则：显式 rule_id 优先，否则按设备类型匹配。"""
        rules = store.rows("rule")
        if rule_id not in (None, ""):
            text = str(rule_id).strip()
            if text.isdigit():
                row = store.find("rule", int(text))
                if row is not None:
                    return row
            row = next((r for r in rules if str(r.get("规则编号")) == text), None)
            if row is not None:
                return row

        lubrication_rules = [
            r
            for r in rules
            if str(r.get("故障类型", "")) == FAULT_LUBRICATION
            or "润滑" in str(r.get("故障类型", ""))
            or isinstance(r.get("lubrication_config"), dict)
        ]
        if equipment_type:
            wanted = str(equipment_type).strip()
            matched = [
                r
                for r in lubrication_rules
                if str(r.get("设备类型", "") or (r.get("lubrication_config") or {}).get("equipment_type") or "").strip()
                == wanted
            ]
            if matched:
                return sorted(matched, key=lambda r: r.get("status") != "已确认")[0]
        return sorted(lubrication_rules, key=lambda r: r.get("status") != "已确认")[0] if lubrication_rules else None

    def list_rule_configs(self, *, equipment_type: str | None = None) -> list[dict[str, Any]]:
        result = []
        for row in store.rows("rule"):
            is_lub = (
                str(row.get("故障类型", "")) == FAULT_LUBRICATION
                or "润滑" in str(row.get("故障类型", ""))
                or isinstance(row.get("lubrication_config"), dict)
            )
            if not is_lub:
                continue
            try:
                config = normalize_rule_config(row)
            except RuleConfigError:
                config = {"raw": row}
            if equipment_type and str(config.get("设备类型") or "") != str(equipment_type):
                continue
            result.append({"rule": row, "config": config})
        return result

    # ------------------------------------------------------------------
    # 值班员配置规则：粘度范围 + 采样有效期（7 天上限）+ 证据阈值
    # ------------------------------------------------------------------

    def configure_rule(
        self,
        *,
        equipment_type: str,
        viscosity_min: Any,
        viscosity_max: Any = None,
        validity_days: Any = DEFAULT_VALIDITY_DAYS,
        evidence_threshold: Any = 1,
        rule_id: Any = None,
        rule_code: str | None = None,
        operator: str | None = None,
        owner: str | None = None,
        remark: str | None = None,
        confirm: bool = True,
    ) -> tuple[dict[str, Any] | None, str]:
        if not str(equipment_type or "").strip():
            return None, "缺少设备类型：同类设备的值班员按设备类型配置润滑诊断规则"
        try:
            days = normalize_validity_days(validity_days)
            threshold = normalize_threshold(evidence_threshold)
            v_min = float(viscosity_min) if viscosity_min not in (None, "") else None
            v_max = float(viscosity_max) if viscosity_max not in (None, "") else None
            if v_min is not None and v_min <= 0:
                raise RuleConfigError("粘度下限必须为正数")
            if v_min is not None and v_max is not None and v_min >= v_max:
                raise RuleConfigError("粘度范围无效：下限必须小于上限")
        except (RuleConfigError, TypeError, ValueError) as exc:
            return None, f"规则配置校验失败：{exc}"

        now = datetime.now().isoformat(timespec="seconds")
        with store.edit("rule"):
            rows = store.rows("rule")
            rule = None
            if rule_id not in (None, ""):
                rule = store.find("rule", int(rule_id)) if str(rule_id).isdigit() else next(
                    (r for r in rows if str(r.get("规则编号")) == str(rule_id)), None
                )
                if rule is None:
                    return None, f"规则 {rule_id} 不存在"
            if rule is None:
                rule = next(
                    (
                        r
                        for r in rows
                        if (
                            str(r.get("设备类型", "") or (r.get("lubrication_config") or {}).get("equipment_type") or "")
                            == str(equipment_type).strip()
                            and (
                                str(r.get("故障类型", "")) == FAULT_LUBRICATION
                                or isinstance(r.get("lubrication_config"), dict)
                            )
                        )
                    ),
                    None,
                )
            created = rule is None
            if created:
                new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
                rule = {"id": new_id}
                rows.append(rule)
                rule["规则编号"] = rule_code or f"RULE-LUB-{new_id:04d}"

            range_text = f"[{v_min:g}, {v_max:g}] cSt" if v_max is not None else f"≥ {v_min:g} cSt"
            rule.update(
                {
                    "规则编号": rule.get("规则编号") or rule_code or f"RULE-LUB-{rule['id']:04d}",
                    "规则条件": (
                        f"粘度低于下限 {v_min:g} cSt（粘度范围 {range_text}）"
                        f"且采样日期在诊断日前 {days} 天有效期内（平台上限 {MAX_VALIDITY_DAYS} 天）"
                    ),
                    "故障类型": FAULT_LUBRICATION,
                    "设备类型": str(equipment_type).strip(),
                    "粘度下限": f"{v_min:g}" if v_min is not None else "",
                    "粘度上限": f"{v_max:g}" if v_max is not None else "",
                    "采样有效期天数": str(days),
                    "证据阈值": str(threshold),
                    "负责人": operator or owner or rule.get("负责人") or "值班员",
                    "附注": remark if remark is not None else rule.get("附注", ""),
                    "配置来源": "同类设备值班员配置",
                    "lubrication_config": {
                        "equipment_type": str(equipment_type).strip(),
                        "fault_type": FAULT_LUBRICATION,
                        "viscosity_min": v_min,
                        "viscosity_max": v_max,
                        "validity_days": days,
                        "max_validity_days": MAX_VALIDITY_DAYS,
                        "evidence_threshold": threshold,
                        "configured_by": operator or owner or "值班员",
                        "configured_at": now,
                    },
                    "last_configured_at": now,
                }
            )
            history = rule.setdefault("config_history", [])
            history.append(
                {
                    "配置时间": now,
                    "配置人": operator or owner or "值班员",
                    "设备类型": str(equipment_type).strip(),
                    "粘度下限": v_min,
                    "粘度上限": v_max,
                    "采样有效期天数": days,
                    "证据阈值": threshold,
                }
            )
            if confirm:
                rule["status"] = "已确认"
                rule["pending"] = False
                rule["abnormal"] = False
            elif created:
                rule.setdefault("status", "草稿")
                rule["pending"] = True
                rule["abnormal"] = False
            return rule, (
                f"诊断规则 {rule['规则编号']} 已{'创建并生效' if created else '更新'}："
                f"设备类型「{equipment_type}」粘度范围 {range_text}、采样有效期 {days} 天、"
                f"证据阈值 {threshold} 份"
            )

    # ------------------------------------------------------------------
    # 采样日期 / 粘度更正（留痕，供待签诊断重新核验）
    # ------------------------------------------------------------------

    def correct_sample(
        self,
        sample_id: int,
        *,
        采样日期: Any = None,
        粘度数值: Any = None,
        粘度单位: Any = None,
        reason: str | None = None,
        operator: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._correct_locked(
                sample_id,
                采样日期=采样日期,
                粘度数值=粘度数值,
                粘度单位=粘度单位,
                reason=reason,
                operator=operator,
            )

    def _correct_locked(
        self,
        sample_id: int,
        *,
        采样日期: Any = None,
        粘度数值: Any = None,
        粘度单位: Any = None,
        reason: str | None = None,
        operator: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, sample_id)
        if entry is None:
            return None, f"油样 {sample_id} 不存在或已归档"
        candidates = (
            ("采样日期", 采样日期),
            ("粘度数值", 粘度数值),
            ("粘度单位", 粘度单位),
        )
        changes: list[tuple[str, str, str]] = []
        for field, new_value in candidates:
            if new_value is None or str(new_value) == "":
                continue
            new_text = str(new_value).strip()
            old_text = "" if entry.get(field) is None else str(entry.get(field))
            if new_text != old_text:
                changes.append((field, old_text, new_text))
        if not changes:
            return entry, f"油样 {entry.get('油样编号')} 的更正值与当前登记一致，未产生变更"

        now = datetime.now().isoformat(timespec="seconds")
        history = entry.setdefault("corrections", [])
        for index, (field, old_text, new_text) in enumerate(changes, start=len(history) + 1):
            entry[field] = new_text
            history.append(
                {
                    "更正序号": index,
                    "字段": field,
                    "原值": old_text,
                    "新值": new_text,
                    "更正原因": reason or "采样信息更正",
                    "更正人": operator or entry.get("负责人") or "值班员",
                    "更正时间": now,
                }
            )
        entry["corrected"] = True
        entry["last_corrected_at"] = now
        return entry, (
            f"油样 {entry.get('油样编号')} 已更正 {('、'.join(field for field, _, _ in changes))}，"
            f"变更已写入更正历史，后续诊断一律按更正后的采样日期复算"
        )

    def update_entry(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """通用 PATCH 入口：证据关键字段修改同样走更正留痕。"""
        with store.edit(self.MODULE):
            evidence_values = {
                key: values.get(key)
                for key in ("采样日期", "粘度数值", "粘度单位")
                if values.get(key) not in (None, "")
            }
            if evidence_values:
                return self._correct_locked(
                    entry_id,
                    采样日期=evidence_values.get("采样日期"),
                    粘度数值=evidence_values.get("粘度数值"),
                    粘度单位=evidence_values.get("粘度单位"),
                    reason=values.get("更正原因") or values.get("reason"),
                    operator=values.get("更正人") or values.get("operator"),
                )
            return super()._update_entry(entry_id, values)

    # ------------------------------------------------------------------
    # 证据采信
    # ------------------------------------------------------------------

    def evaluate_for_device(
        self,
        device_ref: Any = None,
        *,
        diagnosis_time: Any = None,
        rule_id: Any = None,
        equipment_type: str | None = None,
        evidence_threshold: int | None = None,
        device: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """按设备证据阈值复算润滑不良采信结论（只读，不写库）。"""
        if device is None:
            device = self.find_device(device_ref)
        rule = self.resolve_rule(
            rule_id=rule_id,
            equipment_type=equipment_type or (device or {}).get("设备类型"),
        )
        return evaluate_lubrication(
            store.rows(self.MODULE),
            rule,
            device=device,
            device_ref=device_ref if device is None else device.get("设备编号", device_ref),
            diagnosis_time=diagnosis_time,
            evidence_threshold=evidence_threshold,
        )

    #: 语义别名：外部验收脚本/其他服务可直接调用 ``evaluate``。
    evaluate = evaluate_for_device

    def save_conclusion(self, conclusion: dict[str, Any]) -> dict[str, Any]:
        """把一份采信结论存档为“润滑采信结论”记录，供维修人员调阅。"""
        with store.edit("lubrication_conclusion"):
            rows = store.rows("lubrication_conclusion")
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            record = {
                "id": new_id,
                "结论编号": f"CONC-LUB-{new_id:04d}",
                "status": "已出具",
                "pending": False,
                "abnormal": not bool(conclusion.get("accepted")),
                "created_at": datetime.now().isoformat(timespec="seconds"),
                **conclusion,
            }
            rows.append(record)
            return record
