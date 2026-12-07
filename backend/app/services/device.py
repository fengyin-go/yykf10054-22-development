"""设备台账领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DeviceService(BaseModuleService):
    MODULE = "device"
    ENTITY = "设备"
    OPERATION_TERM = "设备确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["设备编号", "设备名称", "设备类型", "安装日期", "负责人", "附注"]
    #: 按设备配置的润滑不良证据阈值（至少需要几份有效粘度下降样）。
    EXTRA_FIELDS = ["证据阈值"]
    REQUIRED_FIELDS = ["设备编号", "设备名称", "设备类型"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"设备确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
