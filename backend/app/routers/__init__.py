"""业务路由汇总：专用时效/诊断路由先注册，通用资源路由兜底各模块 CRUD。"""
from app.routers import center, resource

ROUTERS = [center, resource]
