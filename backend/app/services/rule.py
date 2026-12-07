"""诊断规则领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

润滑不良专项规则在通用字段之外，携带值班员按“同类设备”配置的粘度范围、
采样有效期（平台 7 天上限）与证据阈值；结构化配置同时写入
``lubrication_config`` 供时效引擎复算。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RuleService(BaseModuleService):
    MODULE = "rule"
    ENTITY = "规则"
    OPERATION_TERM = "规则确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "规则编号",
        "规则条件",
        "故障类型",
        "设备类型",
        "粘度下限",
        "粘度上限",
        "采样有效期天数",
        "证据阈值",
        "规则权重",
        "负责人",
        "附注",
    ]
    EXTRA_FIELDS = ["lubrication_config", "配置来源"]
    REQUIRED_FIELDS = ["规则编号", "规则条件", "故障类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"规则确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
