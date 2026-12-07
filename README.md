# 故障诊断台

本地分类模型根据设备运行参数和历史检修记录判断故障类型，展示判断依据并将低置信度预测交给人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 设备台账 | `device` | 设备 | 设备编号、设备名称、设备类型 |
| 运行参数 | `parameter` | 参数 | 参数编号、参数名称、当前数值 |
| 诊断模型 | `model` | 模型 | 模型版本、训练日期、准确率值 |
| 诊断预测 | `prediction` | 预测 | 预测编号、设备编号、预测故障 |
| 人工研判 | `review` | 研判 | 研判编号、原预测项、研判意见 |
| 维修记录 | `repair_log` | 维修记录 | 记录编号、故障类型、报修时间 |
| 传感器校准 | `sensor` | 传感器 | 传感器编号、安装位置、校准日期 |
| 趋势分析 | `trend` | 趋势 | 趋势编号、参数编号、变化方向 |
| 振动监测 | `vibration` | 振动 | 监测编号、振动频率、振幅数值 |
| 温度热像 | `thermal` | 温度 | 热像编号、最高温度、异常区域 |
| 润滑油分析 | `lubrication` | 润滑油 | 油样编号、采样日期、粘度数值 |
| 部件关联 | `component` | 部件 | 部件编号、部件名称、适用设备 |
| 训练样本 | `training` | 样本 | 样本编号、故障现象、标注类型 |
| 纠错记录 | `feedback` | 纠错 | 纠错编号、错误预测、正确故障 |
| 停机记录 | `downtime` | 停机 | 停机编号、设备编号、停机时长 |
| 诊断规则 | `rule` | 规则 | 规则编号、规则条件、故障类型 |
| 告警策略 | `alarm` | 告警 | 策略编号、告警级别、通知方式 |
| 检修计划 | `plan` | 计划 | 计划编号、设备编号、计划日期 |
| 可靠性指标 | `mtbf` | 可靠性 | 指标编号、MTBF值、MTTR值 |
| 诊断审计 | `audit` | 审计 | 审计编号、诊断时间、模型版本 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 润滑时效证据与诊断签发（S11 场景）

润滑油分析在原有登记/确认能力之上，新增“跨采样日油样按时效供给模型”的闭环：

- **规则配置（同类设备值班员）**：诊断规则按`设备类型`配置粘度范围（`粘度下限/粘度上限`，cSt）、
  采样有效期天数（平台硬上限 **7 天**）与设备证据阈值（至少几份有效粘度下降样）。
  配置入口：`POST /api/lubrication/rule-config`（别名 `/api/lubrication/rules/config`），
  查询：`GET /api/lubrication/rules`。
- **可复算采信引擎**：`app/services/lubrication_evidence.py` 是不依赖存储的纯函数。
  每份油样逐项判定日期可解析、采样不晚于诊断发生时间、粘度值与单位有效
  （支持 `cSt/mm²/s/厘斯`，无效值或单位无法满足有效期条件）、
  `0 ≤ 诊断日−采样日 ≤ 有效期`、粘度低于下限；
  有效下降样份数 ≥ 设备`证据阈值`才出具`润滑不良采信结论`。
  结论含每份样品的检查项、排除原因、复算算式与公式，`GET/POST /api/lubrication/evidence` 可直接复算。
- **采样日期更正留痕**：`POST /api/lubrication/samples/{id}/correct`（别名
  `/api/lubrication/{id}/correct`）或通用 `PATCH /api/lubrication/{id}`；
  每次更正写入 `corrections` 历史，之后所有诊断按更正后的日期重算。
- **诊断办理状态机**（`app/services/diagnosis.py`，模块 key=`diagnosis`）：
  `试算 →（核对受理）→ 待签 →（值班员办理签发）→ 已签发`；
  受理时保存采信依据快照，**签发时按油样当前数据（含更正日期）重新复算**：
  依据仍满足阈值且正式规则把粘度下降计入模型证据才签发；
  否则转为`待重新取样`并归档`resample_request`通知。
  接口：`POST /api/diagnosis/trials`、`POST /api/diagnosis/{id}/accept|sign|resample`、
  `GET /api/diagnosis/{id}/conclusion`、`POST /api/diagnosis/{id}/rule-evaluation`；
  通用动作 `POST /api/diagnosis/{id}/actions` 同样接受中文动作名
  （`核对受理`、`值班员签发`、`通知重新取样`）。
- **告警关联诊断详情**：诊断单携带`关联告警`与告警快照，详情返回当班班次
  （白班/夜班）与`compliant_samples`（当班合规样例）及全部样品的复算明细；
  前端入口为左侧导航“润滑诊断中心”（`/lubrication-center`，
  `frontend/src/views/LubricationCenter.vue`）。
- **标准剧情与验收**：`POST /api/scenario/s11-reset` 按运行当天重建
  “6 天前有效样 + 9 天前超期样（规则 7 天）”夹具；
  `POST /api/scenario/s11-script` 一次性办理
  “受理 6 天样 → 更正为 8 天 → 待签核验失效并通知重取 → 更正后新诊断仍不采信”。
  完整场景断言见 `backend/tests/test_lubrication_timeliness.py`
  （`cd backend && .venv/bin/python -m pytest tests/ -v`）。

日期口径以服务器当天为准（容器内当前为 2026-12-07）：6 天前=`2026-12-01`、
9 天前=`2026-11-28`、更正后的 8 天前=`2026-11-29`；边界含第 7 天，第 8 天起超期。

