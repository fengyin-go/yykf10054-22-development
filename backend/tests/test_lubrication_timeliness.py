"""S11 验收场景：跨采样日油样按时效供给润滑不良模型证据。

覆盖题目要求的完整链路：

* 同类设备值班员为诊断规则设置粘度范围与采样有效期（7 天上限）；
* 按设备证据阈值判定油样，出具可复算的润滑不良采信结论；
* 采样晚于诊断发生时间、粘度值/单位无效的样品被排除；
* 6 天样品受理（9 天样品不合格）→ 待签 → 6 天样品更正为 8 天 →
  办理待签诊断时依据失效、只能通知重新取样；
* 更正后新发起的诊断按更正日期办理；正式规则消费采信结论判定是否计入证据；
* 通用资源动作（中文动作名）与专用 HTTP 接口两条入口行为一致。
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.services import SERVICES
from app.services.lubrication_evidence import (
    MAX_VALIDITY_DAYS,
    evaluate_lubrication,
    evaluate_model_evidence,
    parse_viscosity,
)
from app.store import store

TODAY = date.today()


def _has_httpx() -> bool:
    import importlib.util

    return importlib.util.find_spec("httpx") is not None


def days_ago(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


@pytest.fixture
def tag() -> str:
    return uuid.uuid4().hex[:8]


@pytest.fixture
def lub():
    return SERVICES["lubrication"]


@pytest.fixture
def diag():
    return SERVICES["diagnosis"]


@pytest.fixture
def device_svc():
    return SERVICES["device"]


def make_device(device_svc, tag: str, threshold: str = "1") -> dict:
    device, missing = device_svc.create_entry(
        {
            "设备编号": f"T-{tag}-DEV",
            "设备名称": f"测试泵机-{tag}",
            "设备类型": f"测试机型-{tag}",
            "安装日期": days_ago(365),
            "负责人": "值班员",
            "证据阈值": threshold,
        }
    )
    assert device is not None, missing
    return device


def make_rule(lub, tag: str, *, validity: int = 7, threshold: int = 1,
              vmin: float = 40.0, vmax: float = 100.0) -> dict:
    rule, message = lub.configure_rule(
        equipment_type=f"测试机型-{tag}",
        viscosity_min=vmin,
        viscosity_max=vmax,
        validity_days=validity,
        evidence_threshold=threshold,
        operator="值班员甲",
    )
    assert rule is not None, message
    return rule


def make_sample(lub, tag: str, code: str, day: int | str, viscosity: str = "32.5",
                unit: str = "cSt", device_code: str | None = None) -> dict:
    sample, missing = lub.create_entry(
        {
            "油样编号": f"{code}-{tag}",
            "设备编号": device_code or f"T-{tag}-DEV",
            "采样日期": days_ago(day) if isinstance(day, int) else day,
            "粘度数值": viscosity,
            "粘度单位": unit,
            "负责人": "化验员",
        }
    )
    assert sample is not None, missing
    return sample


# ---------------------------------------------------------------------------
# 规则配置与输入合法性
# ---------------------------------------------------------------------------

def test_rule_validity_has_seven_day_cap(lub, tag):
    rule, msg = lub.configure_rule(
        equipment_type=f"上限机型-{tag}", viscosity_min=40, validity_days=8
    )
    assert rule is None
    assert "7" in msg and "上限" in msg

    rule, msg = lub.configure_rule(
        equipment_type=f"上限机型-{tag}", viscosity_min=40, validity_days=0
    )
    assert rule is None and "1~7" in msg

    rule, msg = lub.configure_rule(
        equipment_type=f"上限机型-{tag}", viscosity_min=40, viscosity_max=30, validity_days=7
    )
    assert rule is None and "粘度范围" in msg

    rule, msg = lub.configure_rule(
        equipment_type=f"上限机型-{tag}", viscosity_min=40, viscosity_max=100,
        validity_days="7", evidence_threshold="1", operator="值班员",
    )
    assert rule is not None, msg
    assert rule["采样有效期天数"] == "7"
    assert rule["lubrication_config"]["validity_days"] == MAX_VALIDITY_DAYS == 7
    assert rule["status"] == "已确认"


def test_invalid_viscosity_value_and_unit():
    value, unit, value_ok, unit_ok = parse_viscosity("待定", "cSt")
    assert value is None and value_ok is False and unit_ok is True

    value, unit, value_ok, unit_ok = parse_viscosity("32.5", "非标单位")
    assert value == pytest.approx(32.5) and value_ok is True and unit_ok is False

    value, unit, value_ok, unit_ok = parse_viscosity("32.5", "mm²/s")
    assert unit == "cSt" and unit_ok is True and value_ok is True

    value, unit, value_ok, unit_ok = parse_viscosity("", "")
    assert value_ok is False and unit_ok is False


# ---------------------------------------------------------------------------
# 时效边界、未来样品、无效样品
# ---------------------------------------------------------------------------

def test_window_boundary_is_inclusive():
    rule = {"故障类型": "润滑不良", "粘度下限": 40, "粘度上限": 100,
            "采样有效期天数": 7, "证据阈值": 1}
    on_day_7 = [{"id": 1, "油样编号": "B7", "设备编号": "D1",
                 "采样日期": days_ago(7), "粘度数值": "30", "粘度单位": "cSt"}]
    c7 = evaluate_lubrication(on_day_7, rule, device_ref="D1", diagnosis_time=TODAY.isoformat(),
                              generated_at=datetime(2026, 12, 7, 10, 0))
    assert c7["accepted"] is True
    assert c7["valid_samples"][0]["采样天数"] == 7

    on_day_8 = [{"id": 2, "油样编号": "B8", "设备编号": "D1",
                 "采样日期": days_ago(8), "粘度数值": "30", "粘度单位": "cSt"}]
    c8 = evaluate_lubrication(on_day_8, rule, device_ref="D1", diagnosis_time=TODAY.isoformat())
    assert c8["accepted"] is False
    assert c8["excluded_samples"][0]["采样天数"] == 8
    assert any("时效门槛" in r for r in c8["excluded_samples"][0]["排除原因"])


def test_future_sample_cannot_join_inference():
    rule = {"粘度下限": 40, "采样有效期天数": 7, "证据阈值": 1}
    future = [{"id": 1, "油样编号": "FUT", "设备编号": "D1",
               "采样日期": (TODAY + timedelta(days=1)).isoformat(),
               "粘度数值": "30", "粘度单位": "cSt"}]
    conclusion = evaluate_lubrication(future, rule, device_ref="D1",
                                       diagnosis_time=TODAY.isoformat())
    assert conclusion["accepted"] is False
    assessment = conclusion["excluded_samples"][0]
    assert assessment["未来样品"] is True
    assert any("晚于实际诊断发生时间" in r for r in assessment["排除原因"])


def test_invalid_viscosity_or_unit_fails_validity_condition():
    rule = {"粘度下限": 40, "采样有效期天数": 7, "证据阈值": 1}
    samples = [
        {"id": 1, "油样编号": "BAD-V", "设备编号": "D1", "采样日期": days_ago(2),
         "粘度数值": "无法检测", "粘度单位": "cSt"},
        {"id": 2, "油样编号": "BAD-U", "设备编号": "D1", "采样日期": days_ago(2),
         "粘度数值": "30", "粘度单位": "水银柱"},
    ]
    conclusion = evaluate_lubrication(samples, rule, device_ref="D1",
                                       diagnosis_time=TODAY.isoformat())
    assert conclusion["accepted"] is False
    codes = {a["油样编号"]: a for a in conclusion["all_samples"]}
    assert codes["BAD-V"]["合规"] is False
    assert any("粘度值" in r and "有效期" in r for r in codes["BAD-V"]["排除原因"])
    assert codes["BAD-U"]["合规"] is False
    assert any("粘度单位" in r and "有效期" in r for r in codes["BAD-U"]["排除原因"])


def test_threshold_needs_configured_number_of_valid_samples(lub, device_svc, tag):
    device = make_device(device_svc, tag, threshold="2")
    make_rule(lub, tag, threshold=2)
    code = f"T-{tag}-DEV"
    make_sample(lub, tag, "S1", 6, device_code=code)
    make_sample(lub, tag, "S2", 5, viscosity="28.0", device_code=code)
    make_sample(lub, tag, "OLD", 9, device_code=code)

    conclusion = lub.evaluate_for_device(code, diagnosis_time=f"{TODAY}T10:00:00")
    assert conclusion["required_valid_count"] == 2
    assert conclusion["valid_decrease_count"] == 2
    assert conclusion["accepted"] is True
    assert {a["油样编号"].split("-")[0] for a in conclusion["valid_samples"]} == {"S1", "S2"}
    assert conclusion["excluded_samples"][0]["油样编号"].startswith("OLD")

    # 阈值为 2 但只有 1 份有效时不予采信。
    device_svc.update_entry(device["id"], {"证据阈值": "3"})
    conclusion2 = lub.evaluate_for_device(code, diagnosis_time=TODAY.isoformat())
    assert conclusion2["accepted"] is False
    assert conclusion2["valid_decrease_count"] == 2 and conclusion2["required_valid_count"] == 3


def test_conclusion_is_recomputable_and_serializable():
    rule = {"规则编号": "R-X", "设备类型": "T", "故障类型": "润滑不良",
            "粘度下限": 40, "粘度上限": 100, "采样有效期天数": 7, "证据阈值": 1}
    samples = [{"id": 1, "油样编号": "A", "设备编号": "D", "采样日期": days_ago(6),
                "粘度数值": "32.5", "粘度单位": "cSt"}]
    fixed = datetime(2026, 12, 7, 10, 0)
    c1 = evaluate_lubrication(samples, rule, device_ref="D",
                               diagnosis_time=f"{TODAY}T10:00:00", generated_at=fixed)
    c2 = evaluate_lubrication(samples, rule, device_ref="D",
                               diagnosis_time=f"{TODAY}T10:00:00", generated_at=fixed)
    assert c1 == c2
    json.dumps(c1, ensure_ascii=False)  # 可序列化给前端/维修人员
    row = c1["recompute"]["per_sample"][0]
    assert row["采样天数"] == 6 and row["有效期天数"] == 7
    assert "6" in row["复算算式"] and "< 下限 40" in row["复算算式"]
    evidence = evaluate_model_evidence(c1, rule)
    assert evidence["viscosity_decrease_counted"] is True
    assert "计入本次模型证据" in evidence["model_evidence_decision"]


# ---------------------------------------------------------------------------
# 题目主剧情：受理 6 天样 → 更正为 8 天 → 待签核验失效 → 新诊断按更正日期办理
# ---------------------------------------------------------------------------

def test_s11_narrative_accept_then_correction_blocks_signature(lub, diag, device_svc, tag):
    code = f"T-{tag}-DEV"
    make_device(device_svc, tag, threshold="1")
    rule = make_rule(lub, tag)
    sample_6 = make_sample(lub, tag, "SIX", 6, viscosity="32.5", device_code=code)
    sample_9 = make_sample(lub, tag, "NINE", 9, viscosity="30.0", device_code=code)

    # 1) 试算前核对：6 天样合格，9 天样不合格。
    initial = lub.evaluate_for_device(code, diagnosis_time=f"{TODAY}T10:00:00")
    assert initial["accepted"] is True
    assert [a["油样编号"] for a in initial["valid_samples"]] == [f"SIX-{tag}"]
    nine = next(a for a in initial["all_samples"] if a["油样编号"] == f"NINE-{tag}")
    assert nine["采样天数"] == 9 and not nine["合规"]
    assert any("7 天时效门槛" in r for r in nine["排除原因"])

    # 2) 发起关联当天告警的诊断试算。
    case, missing = diag.create_entry({
        "诊断编号": f"DIAG-{tag}-1",
        "设备编号": code,
        "关联告警": f"ALM-{tag}",
        "alarm": {"告警编号": f"ALM-{tag}", "告警级别": "重要",
                  "触发条件": "当天故障告警关联润滑不良"},
        "诊断时间": f"{TODAY}T10:00:00",
        "operator": "值班员甲",
    })
    assert case is not None and missing == []
    assert case["status"] == "试算"
    assert case["conclusion"]["compliant_samples"][0]["油样编号"] == f"SIX-{tag}"
    assert case["班次"] == "白班"

    # 3) 核对并受理 → 待签，受理依据快照保留 6 天样品。
    accepted, accept_msg = diag.accept(case["id"], actor="值班长")
    assert accepted["status"] == "待签"
    assert "已核对受理" in accept_msg
    assert [a["油样编号"] for a in accepted["accepted_conclusion"]["valid_samples"]] == [f"SIX-{tag}"]
    assert accepted["accepted_conclusion"]["诊断日期"] == TODAY.isoformat()

    # 4) 将 6 天样品的采样日期更正为 8 天前。
    corrected, correct_msg = lub.correct_sample(
        sample_6["id"],
        采样日期=days_ago(8),
        reason="采样日期登记错误更正",
        operator="化验员",
    )
    assert corrected["采样日期"] == days_ago(8)
    last_history = corrected["corrections"][-1]
    assert last_history["字段"] == "采样日期"
    assert last_history["原值"] == days_ago(6)
    assert last_history["新值"] == days_ago(8)
    assert "更正" in correct_msg

    # 通用 PATCH 更正同样留痕（另一份样品走 PATCH 路径）。
    patched, patch_msg = lub.update_entry(sample_9["id"], {"采样日期": days_ago(10), "更正原因": "复核更正"})
    assert patched["采样日期"] == days_ago(10)
    assert patched["corrections"][-1]["新值"] == days_ago(10)

    # 5) 办理刚才那笔待签诊断：必须按更正后的日期复算，结论是不能签发 + 通知重取。
    signed, sign_msg = diag.sign(case["id"], actor="值班员甲")
    assert signed["status"] == "待重新取样"
    assert signed["signable"] is False
    assert signed["signature_blocked"] is True
    assert "不具备签发资格" in sign_msg
    assert f"SIX-{tag}" in sign_msg
    assert "重新取样" in sign_msg
    assert signed["latest_conclusion"]["valid_decrease_count"] == 0
    assessed = {a["油样编号"]: a for a in signed["latest_conclusion"]["all_samples"]}
    assert assessed[f"SIX-{tag}"]["采样天数"] == 8
    assert assessed[f"SIX-{tag}"]["合规"] is False
    assert assessed[f"NINE-{tag}"]["采样天数"] == 10  # 9 天样也被 PATCH 更正为 10 天
    assert signed["model_evidence"]["viscosity_decrease_counted"] is False
    assert "不计入本次模型证据" in signed["model_evidence"]["model_evidence_decision"]
    notice = signed["resample_notice"]
    assert notice["状态"] == "已通知" and notice["通知编号"]
    # 通知已归档到重新取样通知模块，可供维修人员列表调阅。
    archived = store.find("resample_request", next(
        r["id"] for r in store.rows("resample_request") if r["通知编号"] == notice["通知编号"]
    ))
    assert archived is not None and archived["设备编号"] == code

    # 已处于待重新取样的单子不能再走签发。
    again, err = diag.sign(case["id"])
    assert again is None and "待签" in err

    # 6) 更正之后新发起的诊断仍按更正后的采样日期办理。
    new_case, _ = diag.create_entry({
        "诊断编号": f"DIAG-{tag}-2",
        "设备编号": code,
        "关联告警": f"ALM-{tag}",
        "诊断时间": f"{TODAY}T11:00:00",
        "operator": "值班员乙",
    })
    assert new_case["conclusion"]["accepted"] is False
    assert new_case["conclusion"]["valid_decrease_count"] == 0
    new_a = next(a for a in new_case["conclusion"]["all_samples"] if a["油样编号"] == f"SIX-{tag}")
    assert new_a["采样日"] == days_ago(8) and new_a["合规"] is False
    # 新诊断核对受理也会被拦下并生成重取通知。
    new_accepted, new_msg = diag.accept(new_case["id"])
    assert new_accepted["status"] == "待重新取样"
    assert "重新取样" in new_msg


def test_generic_action_names_happy_path(lub, diag, device_svc, tag):
    """通过统一动作接口（中文动作名）完成 试算→核对受理→值班员签发。"""
    code = f"T-{tag}-DEV"
    make_device(device_svc, tag)
    make_rule(lub, tag)
    make_sample(lub, tag, "OK", 3, viscosity="38.0", device_code=code)

    case, _ = diag.create_entry({"设备编号": code, "诊断时间": f"{TODAY}T09:00:00"})
    case_id = case["id"]

    accepted, msg = diag.run_action(case_id, "核对受理")
    assert accepted["status"] == "待签" and "受理" in msg

    signed, msg2 = diag.run_action(case_id, "值班员签发")
    assert signed["status"] == "已签发" and signed["pending"] is False
    assert signed["model_evidence"]["viscosity_decrease_counted"] is True
    assert "签发通过" in msg2 and "计入本次模型证据" in msg2
    assert signed["signed_by"] == "值班员"  # 动作未显式带 actor 时回退到值班员

    # 不存在的诊断单返回 None（与基类契约一致）。
    result, _ = diag.run_action(999999, "核对受理")
    assert result is None


def test_app_routes_registered():
    """导入 FastAPI 应用即可发现新端点，防止路由注册/导入错误。"""
    from app.main import app

    # 新版 Starlette 把 include_router 包成 _IncludedRouter，OpenAPI 路径表
    # 会完整展开所有已注册路由，用它做契约检查最稳。
    paths = set(app.openapi()["paths"].keys())
    for expected in (
        "/api/lubrication/evidence",
        "/api/lubrication/rule-config",
        "/api/lubrication/rules/config",
        "/api/lubrication/samples/{sample_id}/correct",
        "/api/diagnosis/trials",
        "/api/diagnosis/{case_id}/accept",
        "/api/diagnosis/{case_id}/sign",
        "/api/diagnosis/{case_id}/conclusion",
        "/api/scenario/s11-script",
        "/api/{module}/{entry_id}",
    ):
        assert expected in paths, expected


@pytest.mark.skipif(not _has_httpx(), reason="环境未安装 httpx，跳过 TestClient 接口测试")
def test_http_endpoints_scenario():
    from fastapi.testclient import TestClient
    from app.main import app

    tag = uuid.uuid4().hex[:8]
    client = TestClient(app)
    # 健康检查
    assert client.get("/api/health").json()["ok"] is True

    # 配置规则
    resp = client.post("/api/lubrication/rule-config", json={
        "equipment_type": f"HTTP机型-{tag}", "viscosity_min": 40, "viscosity_max": 100,
        "validity_days": 7, "evidence_threshold": 1, "operator": "值班员",
    })
    body = resp.json()
    assert resp.status_code == 200 and body["ok"] and body["rule"]["id"]

    # 登记设备（通用接口，含扩展字段证据阈值）
    resp = client.post("/api/device", json={"values": {
        "设备编号": f"H-{tag}-D", "设备名称": "HTTP泵", "设备类型": f"HTTP机型-{tag}",
        "证据阈值": "1",
    }})
    assert resp.json()["ok"]

    # 登记两份油样
    def add_sample(code, day, vis):
        r = client.post("/api/lubrication", json={"values": {
            "油样编号": f"{code}-{tag}", "设备编号": f"H-{tag}-D",
            "采样日期": days_ago(day), "粘度数值": vis, "粘度单位": "cSt",
        }})
        assert r.json()["ok"], r.text
        return r.json()["entry"]["id"]

    id6 = add_sample("H6", 6, "32.5")
    add_sample("H9", 9, "30.0")

    # GET 证据复算
    r = client.get(f"/api/lubrication/evidence?device=H-{tag}-D&diagnosis_time={TODAY}T10:00:00")
    conc = r.json()
    assert conc["accepted"] is True and conc["valid_decrease_count"] == 1

    # 发起试算 + 受理
    r = client.post("/api/diagnosis/trials", json={
        "设备编号": f"H-{tag}-D", "诊断时间": f"{TODAY}T10:00:00", "关联告警": f"HA-{tag}",
    })
    case = r.json()["diagnosis"]
    assert r.json()["ok"] and case["status"] == "试算"
    cid = case["id"]

    r = client.post(f"/api/diagnosis/{cid}/accept", json={"actor": "值班长"})
    assert r.json()["diagnosis"]["status"] == "待签"

    # 更正 6 天样为 8 天（专用更正端点，两种路径之一）
    r = client.post(f"/api/lubrication/samples/{id6}/correct", json={
        "采样日期": days_ago(8), "reason": "HTTP 场景更正"})
    assert r.json()["ok"] and r.json()["entry"]["采样日期"] == days_ago(8)

    # 办理待签 → 阻断 + 重取通知
    r = client.post(f"/api/diagnosis/{cid}/sign", json={"actor": "值班员"})
    body = r.json()
    assert body["ok"] is True
    assert body["signed"] is False and body["signable"] is False
    assert "重新取样" in body["message"]
    assert body["model_evidence"]["viscosity_decrease_counted"] is False

    # 诊断详情接口可查当班合规样例（此刻为空）与完整复算依据
    r = client.get(f"/api/diagnosis/{cid}/conclusion")
    detail = r.json()
    assert detail["conclusion"]["accepted"] is False
    assert isinstance(detail["compliant_samples"], list)
    assert detail["model_evidence"]["consumed_conclusion"] == "lubrication-acceptance/v1"

    # 通用动作入口同样能办理（对另一笔新诊断）
    r = client.post("/api/diagnosis/trials", json={
        "设备编号": f"H-{tag}-D", "诊断时间": f"{TODAY}T12:00:00"})
    cid2 = r.json()["diagnosis"]["id"]
    r = client.post(f"/api/diagnosis/{cid2}/actions", json={"action": "核对受理"})
    # 更正后证据不足，受理流转到待重新取样（接口仍返回完整 entry）
    assert r.json()["entry"]["status"] == "待重新取样"
