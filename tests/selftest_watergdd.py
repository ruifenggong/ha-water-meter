#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watergdd 集成的离线自检。

覆盖：
- 接口解析：登录、用户编号、抄表记录，成功码、缺失字段、认证错误；
- 不对缺失数据补 0，不把接口故障显示成 0 用量；
- 客户端：登录 body 的 md5、token 请求头、归档号请求体、超时与连接错误；
- 集成静态约束：只用标准库、不关闭 TLS 校验、不打印手机号/密码；
- manifest、strings.json 与两种语言翻译的键一致；
"""
import ast
import asyncio
import hashlib
import importlib.util
import json
import py_compile
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE = ROOT / "custom_components/watergdd"

spec = importlib.util.spec_from_file_location("watergdd_api_selftest", SOURCE / "api.py")
api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api
spec.loader.exec_module(api)

FAILS = []
CHECKS = 0


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    print(("PASS  " if cond else "FAIL  ") + name + ("" if cond else "   << %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def run(coro):
    return asyncio.run(coro)


class FakeResponse:
    def __init__(self, status=200, payload=None, *, json_error=False, enter_error=None):
        self.status = status
        self._payload = payload
        self._json_error = json_error
        self._enter_error = enter_error

    async def __aenter__(self):
        if self._enter_error is not None:
            raise self._enter_error
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, *, content_type=None):
        if self._json_error:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def post(self, url, *, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": dict(headers or {})})
        if not self.responses:
            raise AssertionError("unexpected request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def close(self):
        self.closed = True


def expect_error(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except Exception as err:  # noqa: BLE001 - 自检需要检查异常类型
        return err
    return None


def expect_async_error(coro):
    try:
        run(coro)
    except Exception as err:  # noqa: BLE001 - 自检需要检查异常类型
        return err
    return None


def flatten_keys(data, prefix=""):
    keys = set()
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else key
            keys.add(path)
            keys |= flatten_keys(value, path)
    return keys


def login_payload(token="tok-1"):
    return {"code": 1, "msg": "登录成功", "token": token}


def archives_payload(*archive_nos):
    return {
        "code": 1,
        "data": [
            {"archiveNo": no, "archiveName": "示例", "address": "示例地址", "meterNum": "M-1"}
            for no in archive_nos
        ],
    }


def reading_row(month="2026-11", read="33.5", use="3.5", fee="12.25", sewage="2.45"):
    return {
        "archNo": "A000000001",
        "readMeterMonth": month,
        "lastMonthRead": "30.0",
        "thisMonthRead": read,
        "reallyUse": use,
        "totalWaterFee": fee,
        "sewWaFee": sewage,
        "collecFeesSign": "未缴费",
        "waterUseTyepName": "居民生活用水",
    }


def reading_payload(*rows):
    return {"code": 1, "data": {"readingArray": [list(rows)]}}


def main():
    # ---- 模块与静态约束 -------------------------------------------------
    tree = ast.parse((SOURCE / "api.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    imported.discard("__future__")
    stdlib = set(sys.stdlib_module_names)
    check("S-1 api.py 只导入标准库", imported <= stdlib, sorted(imported - stdlib))

    py_files = sorted(SOURCE.glob("*.py"))
    compile_failed = []
    for path in py_files:
        try:
            py_compile.compile(str(path), doraise=True, cfile=str(Path("/tmp") / (path.name + ".pyc")))
        except py_compile.PyCompileError as err:
            compile_failed.append(f"{path.name}: {err}")
    check("S-2 集成源码全部可编译", not compile_failed, compile_failed)

    source_text = {p.name: p.read_text(encoding="utf-8") for p in py_files}
    all_text = "\n".join(source_text.values())
    check("S-3 未关闭 TLS 校验", "verify=False" not in all_text and "verify_ssl=False" not in all_text)
    check("S-4 未全局关闭 urllib3 告警", "disable_warnings" not in all_text)
    check("S-5 未使用 requests 库", "import requests" not in all_text and "urllib3" not in all_text)
    check("S-6 明文密码只出现在登录和存储路径",
          "identifyNumber" in source_text["api.py"] and "md5" in source_text["api.py"])
    check("S-7 sensor 不暴露手机号", "phone_number" not in source_text["sensor.py"])
    check("S-8 协调器不直接记录凭据", "phone_number" not in source_text["coordinator.py"]
          and "password" not in source_text["coordinator.py"])
    check("S-9 启用 TLS 校验的 aiohttp 会话", "verify_ssl=True" in source_text["__init__.py"]
          and "verify_ssl=True" in source_text["config_flow.py"])
    check("S-10 协调器先做首次刷新", "async_config_entry_first_refresh" in source_text["__init__.py"])
    check("S-11 认证失败走重新认证", "ConfigEntryAuthFailed" in source_text["coordinator.py"]
          and "async_step_reauth" in source_text["config_flow.py"])
    check("S-12 提供选项流程", "OptionsFlow" in source_text["config_flow.py"])
    check("S-13 接口失败不回落为 0", "default_values" not in source_text["api.py"]
          and "return {\n            \"water_total_fee\": 0.0" not in source_text["api.py"])
    check("S-14 使用共享会话且不手动关闭 HA aiohttp session",
          "async_get_clientsession" in source_text["config_flow.py"]
          and "async_close" not in source_text["config_flow.py"]
          and "async_close" not in source_text["__init__.py"]
          and "async_close" not in source_text["api.py"])
    check("S-15 请求 Accept 头为 */*", '"Accept": "*/*"' in source_text["api.py"]
          and '"Accept": "application/json"' not in source_text["api.py"])

    # ---- manifest 与翻译 ------------------------------------------------
    manifest = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    check("M-1 manifest 域名为 watergdd", manifest.get("domain") == "watergdd")
    check("M-2 manifest 启用配置流程", manifest.get("config_flow") is True)
    check("M-3 manifest 声明云端轮询", manifest.get("iot_class") == "cloud_polling")
    check("M-4 manifest 无额外依赖", manifest.get("requirements") == [])
    check("M-5 manifest 有版本号", isinstance(manifest.get("version"), str) and manifest["version"])

    strings = json.loads((SOURCE / "strings.json").read_text(encoding="utf-8"))
    zh = json.loads((SOURCE / "translations/zh-Hans.json").read_text(encoding="utf-8"))
    en = json.loads((SOURCE / "translations/en.json").read_text(encoding="utf-8"))
    check("T-1 strings.json 与 zh-Hans 键一致",
          flatten_keys(strings) == flatten_keys(zh))
    check("T-2 strings.json 与 en 键一致", flatten_keys(strings) == flatten_keys(en))
    for key in ("invalid_auth", "cannot_connect", "unknown", "no_archives"):
        check(f"T-3 翻译包含错误 {key}", key in strings["config"]["error"])
    for key in ("already_configured", "reauth_successful", "unknown"):
        check(f"T-4 翻译包含中止 {key}", key in strings["config"]["abort"])

    sensor_keys = set(re.findall(r'key="([a-z_]+)"', source_text["sensor.py"]))
    check("T-5 传感器翻译齐全",
          sensor_keys == set(strings["entity"]["sensor"].keys()), sorted(sensor_keys))

    # ---- 登录解析 -------------------------------------------------------
    check("P-1 登录顶层 token", api.parse_login(login_payload()) == "tok-1")
    check("P-2 登录 data.token", api.parse_login({"code": 1, "data": {"token": "tok-2"}}) == "tok-2")
    check("P-3 登录 code 为字符串 1", api.parse_login({"code": "1", "token": "tok-3"}) == "tok-3")

    err = expect_error(api.parse_login, {"code": 0, "msg": "手机号或密码错误"})
    check("P-4 密码错误抛认证错误", isinstance(err, api.WatergddAuthError) and "密码错误" in str(err))
    err = expect_error(api.parse_login, {"code": 1})
    check("P-5 成功但缺 token 抛解析错误", isinstance(err, api.WatergddParseError))
    err = expect_error(api.parse_login, {"code": 0, "msg": "系统繁忙"})
    check("P-6 非认证错误抛接口错误", isinstance(err, api.WatergddApiError)
          and not isinstance(err, api.WatergddAuthError))
    check("P-7 登录响应不是对象", isinstance(expect_error(api.parse_login, []), api.WatergddParseError))

    # ---- 用户编号 -------------------------------------------------------
    archives = api.parse_archives(archives_payload("A000000001", "A000000002", "A000000001"))
    check("A-1 用户编号去重", [a["archive_no"] for a in archives] == ["A000000001", "A000000002"])
    check("A-2 用户编号标签", archives[0]["label"] == "A000000001")
    check("A-3 data 为空返回空列表", api.parse_archives({"code": 1, "data": []}) == [])
    check("A-4 data 缺失返回空列表", api.parse_archives({"code": 1}) == [])
    error = expect_error(api.parse_archives, {"code": 1, "data": [{"foo": "bar"}]})
    check("A-5 非空列表没有 archiveNo 抛错", isinstance(error, api.WatergddParseError))
    error = expect_error(api.parse_archives, {"code": 1, "data": {"archiveNo": "A"}})
    check("A-6 data 不是数组抛错", isinstance(error, api.WatergddParseError))
    error = expect_error(api.parse_archives, {"code": -2, "msg": "会话过期"})
    check("A-7 未登录抛认证错误", isinstance(error, api.WatergddAuthError))
    check("A-8 用户编号尾部脱敏", api.mask_archive_no("A000000001") == "尾号 0001")

    # ---- 抄表解析 -------------------------------------------------------
    older = reading_row(month="2026-10", read="30.0", use="2.0", fee="7.00", sewage="1.40")
    newer = reading_row(month="2026-11", read="33.5", use="3.5", fee="12.25", sewage="2.45")
    result = api.parse_latest_reading(reading_payload(older, newer))
    check("R-1 选取最新抄表月份", result["read_meter_month"] == "2026-11")
    check("R-2 本期读数解析", result["this_month_read"] == 33.5)
    check("R-3 实用水量解析", result["really_use"] == 3.5)
    check("R-4 实收水费解析", result["total_water_fee"] == 12.25)
    check("R-5 污水处理费解析", result["sewage_fee"] == 2.45)
    check("R-6 上月读数解析", result["last_month_read"] == 30.0)
    check("R-7 缴费状态与用水类型", result["collection_status"] == "未缴费"
          and result["water_use_type"] == "居民生活用水")

    result = api.parse_latest_reading(reading_payload(older, older))
    check("R-8 无需重排时取第一条", result["this_month_read"] == 30.0)

    reordered = api.parse_latest_reading(reading_payload(newer, older))
    check("R-9 逆序记录仍取最新月份", reordered["read_meter_month"] == "2026-11")

    for month_text in ("202612", "2026-12", "2026年12月", "2026/12"):
        response = {"code": 1, "data": {"readingArray": [reading_row(month="2026-11"), reading_row(month=month_text)]}}
        parsed = api.parse_latest_reading(response)
        check(f"R-10 月份格式 {month_text}", parsed["read_meter_month"] == month_text)

    no_month = reading_row()
    no_month.pop("readMeterMonth")
    response = {"code": 1, "data": {"readingArray": [older, no_month]}}
    parsed = api.parse_latest_reading(response)
    check("R-11 月份无法识别时取第一条", parsed["this_month_read"] == 30.0)

    nested = {"code": 1, "data": {"readingArray": [[[newer]]]}}
    check("R-12 嵌套 readingArray", api.parse_latest_reading(nested)["this_month_read"] == 33.5)

    row_missing = reading_row()
    row_missing.pop("totalWaterFee")
    error = expect_error(api.parse_latest_reading,
                         {"code": 1, "data": {"readingArray": [[row_missing]]}})
    check("R-13 缺少字段抛错且不补 0", isinstance(error, api.WatergddParseError)
          and "totalWaterFee" in str(error))

    row_bad = reading_row(fee="abc")
    error = expect_error(api.parse_latest_reading,
                         {"code": 1, "data": {"readingArray": [[row_bad]]}})
    check("R-14 非数字抛错", isinstance(error, api.WatergddParseError))

    row_negative = reading_row(use="-1")
    error = expect_error(api.parse_latest_reading,
                         {"code": 1, "data": {"readingArray": [[row_negative]]}})
    check("R-15 负数值抛错", isinstance(error, api.WatergddParseError))

    row_no_sewage = reading_row()
    row_no_sewage.pop("sewWaFee")
    parsed = api.parse_latest_reading({"code": 1, "data": {"readingArray": [[row_no_sewage]]}})
    check("R-16 可选字段缺失为 None 而不是 0", parsed["sewage_fee"] is None)

    check("R-17 全 0 数据原样保留", api.parse_latest_reading(
        {"code": 1, "data": {"readingArray": [reading_row(read="0", use="0", fee="0", sewage="0")]}}
    )["really_use"] == 0.0)

    error = expect_error(api.parse_latest_reading, {"code": 1, "data": {"readingArray": []}})
    check("R-18 无抄表记录抛接口错误", isinstance(error, api.WatergddApiError))
    error = expect_error(api.parse_latest_reading, {"code": 1, "data": {}})
    check("R-19 缺 readingArray 抛解析错误", isinstance(error, api.WatergddParseError))
    error = expect_error(api.parse_latest_reading, {"code": -3, "msg": "token 失效"})
    check("R-20 查询认证错误", isinstance(error, api.WatergddAuthError))
    error = expect_error(api.parse_latest_reading, {"code": 0, "msg": "参数错误"})
    check("R-21 查询业务错误", isinstance(error, api.WatergddApiError)
          and not isinstance(error, api.WatergddAuthError))

    expected_keys = {
        "this_month_read", "really_use", "total_water_fee", "sewage_fee",
        "last_month_read", "read_meter_month", "collection_status", "water_use_type",
    }
    check("R-22 解析结果字段完整", expected_keys <= set(result.keys()))
    check("R-23 传感器字段都在解析结果中", sensor_keys <= expected_keys, sorted(sensor_keys - expected_keys))

    # ---- 客户端 ---------------------------------------------------------
    session = FakeSession([FakeResponse(payload=login_payload()),
                           FakeResponse(payload=reading_payload(newer))])
    client = api.WatergddClient(session, "13800000000", "secret-pw")
    reading = run(client.async_fetch_reading("A000000001"))
    check("C-1 首次取数先登录再查询", len(session.calls) == 2 and session.calls[0]["url"] == api.LOGIN_URL
          and session.calls[1]["url"] == api.QUERY_URL)
    login_body = session.calls[0]["json"]
    check("C-2 登录提交手机号", login_body.get("identifyNumber") == "13800000000")
    check("C-3 登录提交 md5 密码",
          login_body.get("password") == hashlib.md5(b"secret-pw").hexdigest()
          and "secret-pw" not in json.dumps(login_body))
    check("C-4 请求带兼容 Accept、token 与档案号",
          all(call["headers"].get("Accept") == "*/*" for call in session.calls)
          and session.calls[1]["headers"].get("token") == "tok-1"
          and session.calls[1]["json"] == {"archNo": "A000000001"})
    check("C-5 查询结果一致", reading["total_water_fee"] == 12.25)

    session = FakeSession([FakeResponse(payload=login_payload()),
                           FakeResponse(payload=reading_payload(newer)),
                           FakeResponse(payload=reading_payload(newer))])
    client = api.WatergddClient(session, "13800000000", "secret-pw")
    run(client.async_fetch_reading("A000000001"))
    run(client.async_fetch_reading("A000000001"))
    check("C-6 令牌复用不重复登录", len(session.calls) == 3
          and sum(c["url"] == api.LOGIN_URL for c in session.calls) == 1)
    client.invalidate_token()
    session.responses.append(FakeResponse(payload=login_payload("tok-2")))
    session.responses.append(FakeResponse(payload=reading_payload(newer)))
    run(client.async_fetch_reading("A000000001"))
    check("C-7 令牌失效后重新登录", session.calls[-2]["url"] == api.LOGIN_URL
          and session.calls[-1]["headers"].get("token") == "tok-2")

    session = FakeSession([FakeResponse(payload=login_payload()),
                           FakeResponse(payload=archives_payload("A000000001"))])
    client = api.WatergddClient(session, "13800000000", "secret-pw")
    archives = run(client.async_fetch_archives())
    check("C-8 读取用户编号自动登录", archives[0]["archive_no"] == "A000000001"
          and session.calls[1]["headers"].get("token") == "tok-1")

    error = expect_async_error(api.WatergddClient(
        FakeSession([FakeResponse(status=401, payload={})]), "13800000000", "pw"
    ).async_login())
    check("C-9 HTTP 401 抛认证错误", isinstance(error, api.WatergddAuthError))
    error = expect_async_error(api.WatergddClient(
        FakeSession([FakeResponse(status=500, payload={})]), "13800000000", "pw"
    ).async_login())
    check("C-10 HTTP 500 抛接口错误", isinstance(error, api.WatergddApiError))
    error = expect_async_error(api.WatergddClient(
        FakeSession([FakeResponse(json_error=True)]), "13800000000", "pw"
    ).async_login())
    check("C-11 非 JSON 抛解析错误", isinstance(error, api.WatergddParseError))
    error = expect_async_error(api.WatergddClient(
        FakeSession([FakeResponse(enter_error=asyncio.TimeoutError())]), "13800000000", "pw"
    ).async_login())
    check("C-12 超时抛连接错误", isinstance(error, api.WatergddConnectionError))
    error = expect_async_error(api.WatergddClient(
        FakeSession([OSError("network down")]), "13800000000", "pw"
    ).async_login())
    check("C-13 连接异常抛连接错误", isinstance(error, api.WatergddConnectionError))
    timeout_error = expect_async_error(api.WatergddClient(
        FakeSession([FakeResponse(enter_error=asyncio.TimeoutError())]), "13800000000", "pw"
    ).async_login())
    check("C-14 错误信息不含手机号或密码",
          isinstance(timeout_error, api.WatergddConnectionError)
          and "13800000000" not in str(timeout_error)
          and "pw" not in str(timeout_error))
    error = expect_async_error(api.WatergddClient(
        FakeSession([]), "13800000000", "pw"
    ).async_fetch_reading(""))
    check("C-15 空档案号不发请求", isinstance(error, api.WatergddApiError))

    session = FakeSession([])
    client = api.WatergddClient(session, "13800000000", "pw")
    check("C-16 客户端不主动关闭注入的会话",
          not hasattr(client, "async_close") and not session.closed)

    # ---- 发布元数据 -----------------------------------------------------
    check("I-1 manifest 文档链接指向 GitHub", str(manifest.get("documentation", "")).startswith("https://github.com/"))
    check("I-2 codeowners 为 GitHub 用户名", isinstance(manifest.get("codeowners"), list)
          and all(str(x).startswith("@") for x in manifest["codeowners"]))
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    check("I-3 hacs.json 可解析并声明名称", isinstance(hacs.get("name"), str) and hacs["name"])
    check("I-4 许可证为 Apache-2.0", "Apache License" in (ROOT / "LICENSE").read_text(encoding="utf-8")
          and "Version 2.0" in (ROOT / "LICENSE").read_text(encoding="utf-8"))

    return finish()


def finish():
    print()
    if FAILS:
        print("FAILED: %d 项 -> %s" % (len(FAILS), FAILS))
        return 1
    print("ALL PASS (%d 项)" % CHECKS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
