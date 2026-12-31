"""watergdd.com 在线服务查询客户端与响应解析。

本模块只依赖 Python 标准库，不导入 Home Assistant，也不自行创建 HTTP
会话：调用方传入 aiohttp 风格的会话，便于离线自检和现场排查。

接口路径、请求字段和响应字段于 2026-12-31 从 watergdd.com 网上营业厅
（https://www.watergdd.com/bussiness/）的前端代码核对：

* 登录：POST /hall_service/rest/serviceCenterService/login，
  请求体为 {identifyNumber, password}，password 是明文的 md5 十六进制；
  成功时 code 为 1，token 在顶层。
* 用户编号：POST .../connArch.sc，成功时 data 为 [{archiveNo, ...}]。
* 抄表数据：POST .../userMeterInfoQuery.sc，请求体为 {archNo}，成功时
  data.readingArray 为抄表记录数组（可能嵌套）。记录字段包括
  readMeterMonth、lastMonthRead、thisMonthRead、reallyUse、
  totalWaterFee、sewWaFee、collecFeesSign、waterUseTyepName。

解析失败一律抛异常，绝不把缺失字段补成 0，避免把接口故障显示成
"用水量为 0"。
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import math
import re
from collections.abc import Mapping
from typing import Any

DOMAIN = "watergdd"
DEFAULT_NAME = "Water Meter"

BASE_URL = "https://www.watergdd.com/hall_service"
LOGIN_URL = f"{BASE_URL}/rest/serviceCenterService/login"
ARCHIVE_URL = f"{BASE_URL}/rest/serviceCenterService/connArch.sc"
QUERY_URL = f"{BASE_URL}/rest/serviceCenterService/userMeterInfoQuery.sc"

USER_AGENT = "homeassistant-water-meter/2.0"

CONF_PHONE_NUMBER = "phone_number"
CONF_PASSWORD = "password"
CONF_ARCHIVE_NO = "archive_no"
CONF_ARCHIVE_LABEL = "archive_label"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 1800
MIN_SCAN_INTERVAL = 300
MAX_SCAN_INTERVAL = 86400
DEFAULT_TIMEOUT = 20.0

_AUTH_CODES = {-2, -3, 401, 403}
_AUTH_HINTS = ("token", "登录", "会话", "过期", "未授权", "认证", "授权", "密码")

_REQUIRED_FIELDS = ("thisMonthRead", "reallyUse", "totalWaterFee")


class WatergddError(Exception):
    """集成内部错误的基类。"""


class WatergddConnectionError(WatergddError):
    """网络连接或超时错误。"""


class WatergddAuthError(WatergddError):
    """登录状态或登录凭据无效。"""


class WatergddApiError(WatergddError):
    """接口返回业务错误。"""


class WatergddParseError(WatergddApiError):
    """接口响应结构或字段不符合预期。"""


def mask_archive_no(archive_no: str) -> str:
    """只保留用户编号末 4 位，用于实体名称等长期保存的位置。"""
    text = str(archive_no or "").strip()
    if len(text) <= 4:
        return text
    return f"尾号 {text[-4:]}"


def _message(payload: Mapping[str, Any]) -> str:
    """提取可展示的接口消息，并限制长度。"""
    for key in ("msg", "message", "errorMsg", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:200]
    return ""


def _is_success(payload: Mapping[str, Any]) -> bool:
    code = payload.get("code")
    return code == 1 or code == "1"


def _raise_for_error(payload: Mapping[str, Any], context: str) -> None:
    message = _message(payload)
    code = payload.get("code")
    lowered = message.lower()
    if code in _AUTH_CODES or any(hint in lowered for hint in _AUTH_HINTS):
        raise WatergddAuthError(f"{context}失败：{message or '登录状态无效'}")
    detail = f"{context}失败"
    if message:
        detail += f"：{message}"
    elif code is not None:
        detail += f"（code={code}）"
    raise WatergddApiError(detail)


def parse_login(payload: Any) -> str:
    """从登录响应中提取 token；登录失败抛认证错误。"""
    if not isinstance(payload, Mapping):
        raise WatergddParseError("登录响应不是 JSON 对象")
    if not _is_success(payload):
        _raise_for_error(payload, "登录")
    token = payload.get("token")
    if not isinstance(token, str) or not token.strip():
        data = payload.get("data")
        if isinstance(data, Mapping):
            token = data.get("token")
    if not isinstance(token, str) or not token.strip():
        raise WatergddParseError("登录响应缺少 token")
    return token.strip()


def parse_archives(payload: Any) -> list[dict[str, str]]:
    """解析账号名下的用户编号列表。"""
    if not isinstance(payload, Mapping):
        raise WatergddParseError("用户编号响应不是 JSON 对象")
    if not _is_success(payload):
        _raise_for_error(payload, "读取用户编号")
    data = payload.get("data")
    if data is None:
        return []
    if not isinstance(data, list):
        raise WatergddParseError("用户编号响应缺少 data 数组")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, Mapping):
            continue
        archive_no = item.get("archiveNo")
        if not isinstance(archive_no, str):
            continue
        archive_no = archive_no.strip()
        if not archive_no or archive_no in seen:
            continue
        seen.add(archive_no)
        result.append({"archive_no": archive_no, "label": archive_no})
    if data and not result:
        raise WatergddParseError("用户编号列表中没有 archiveNo 字段")
    return result


def _flatten_dicts(value: Any) -> list[Mapping[str, Any]]:
    """把可能嵌套的列表展开成字典列表。"""
    rows: list[Mapping[str, Any]] = []

    def walk(item: Any) -> None:
        if isinstance(item, list):
            for child in item:
                walk(child)
        elif isinstance(item, Mapping):
            rows.append(item)

    walk(value)
    return rows


def _month_key(value: Any) -> int | None:
    """把 202611、2026-11、2026年11月 等写法归一成 YYYYMM。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return None
        text = str(int(value))
    elif isinstance(value, str):
        text = value
    else:
        return None
    parts = re.findall(r"\d+", text)
    if not parts:
        return None
    if len(parts) == 1 and len(parts[0]) >= 6:
        year = int(parts[0][:4])
        month = int(parts[0][4:6])
        if 1900 <= year <= 2200 and 1 <= month <= 12:
            return year * 100 + month
    for index in range(len(parts) - 1):
        year = int(parts[index])
        month = int(parts[index + 1])
        if 1900 <= year <= 2200 and 1 <= month <= 12:
            return year * 100 + month
    return None


def _pick_latest_row(rows: list[Mapping[str, Any]]) -> Mapping[str, Any]:
    """按抄表月份选最新的一条；月份都不可识别时取第一条。"""
    best_row = rows[0]
    best_key: int | None = None
    for row in rows:
        key = _month_key(row.get("readMeterMonth"))
        if key is not None and (best_key is None or key > best_key):
            best_key = key
            best_row = row
    return best_row


def _number(value: Any, field: str) -> float:
    """解析非负有限数值；失败抛解析错误。"""
    if isinstance(value, bool) or value is None:
        raise WatergddParseError(f"字段 {field} 不是数值")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            raise WatergddParseError(f"字段 {field} 为空")
        try:
            number = float(text)
        except ValueError as err:
            raise WatergddParseError(f"字段 {field} 不是数值") from err
    else:
        raise WatergddParseError(f"字段 {field} 不是数值")
    if not math.isfinite(number) or number < 0:
        raise WatergddParseError(f"字段 {field} 的数值无效")
    return number


def _optional_number(row: Mapping[str, Any], field: str) -> float | None:
    if field not in row or row[field] is None or row[field] == "":
        return None
    return _number(row[field], field)


def _optional_text(row: Mapping[str, Any], field: str) -> str | None:
    if field not in row or row[field] is None:
        return None
    value = row[field]
    if isinstance(value, bool):
        raise WatergddParseError(f"字段 {field} 不是文本")
    if isinstance(value, (str, int, float)):
        text = str(value).strip()
        return text or None
    raise WatergddParseError(f"字段 {field} 不是文本")


def parse_latest_reading(payload: Any) -> dict[str, Any]:
    """解析抄表数据，返回最新一期读数与费用。

    返回的键：
    this_month_read / really_use / total_water_fee / sewage_fee /
    last_month_read / read_meter_month / collection_status / water_use_type。
    """
    if not isinstance(payload, Mapping):
        raise WatergddParseError("查询响应不是 JSON 对象")
    if not _is_success(payload):
        _raise_for_error(payload, "查询水表数据")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise WatergddParseError("查询响应缺少 data 对象")
    reading_array = data.get("readingArray")
    if not isinstance(reading_array, (list, Mapping)):
        raise WatergddParseError("查询响应的 readingArray 不是数组")
    rows = _flatten_dicts(reading_array)
    if not rows:
        raise WatergddApiError("接口未返回抄表记录")
    row = _pick_latest_row(rows)
    missing = [field for field in _REQUIRED_FIELDS if field not in row]
    if missing:
        available = ", ".join(sorted(str(key) for key in row)[:20])
        raise WatergddParseError(
            "抄表记录缺少字段: " + ", ".join(missing) + "；可用字段: " + available
        )
    result: dict[str, Any] = {
        "this_month_read": _number(row["thisMonthRead"], "thisMonthRead"),
        "really_use": _number(row["reallyUse"], "reallyUse"),
        "total_water_fee": _number(row["totalWaterFee"], "totalWaterFee"),
        "sewage_fee": _optional_number(row, "sewWaFee"),
        "last_month_read": _optional_number(row, "lastMonthRead"),
        "read_meter_month": _optional_text(row, "readMeterMonth"),
        "collection_status": _optional_text(row, "collecFeesSign"),
        "water_use_type": _optional_text(row, "waterUseTyepName"),
    }
    return result


class WatergddClient:
    """供水服务的最小异步客户端，令牌只保存在内存中。"""

    def __init__(
        self,
        session: Any,
        phone_number: str,
        password: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._phone_number = phone_number
        self._password = password
        self._timeout = timeout
        self._token: str | None = None

    @property
    def authenticated(self) -> bool:
        return bool(self._token)

    def invalidate_token(self) -> None:
        """清掉内存中的令牌，下次请求会重新登录。"""
        self._token = None

    async def async_login(self) -> None:
        password_hash = hashlib.md5(self._password.encode("utf-8")).hexdigest()
        payload = await self._post(
            LOGIN_URL,
            context="登录",
            body={"identifyNumber": self._phone_number, "password": password_hash},
        )
        self._token = parse_login(payload)

    async def async_fetch_archives(self) -> list[dict[str, str]]:
        await self._ensure_login()
        payload = await self._post(ARCHIVE_URL, context="读取用户编号", token=self._token)
        return parse_archives(payload)

    async def async_fetch_reading(self, archive_no: str) -> dict[str, Any]:
        archive_no = str(archive_no or "").strip()
        if not archive_no:
            raise WatergddApiError("缺少用户编号")
        await self._ensure_login()
        payload = await self._post(
            QUERY_URL,
            context="查询水表数据",
            body={"archNo": archive_no},
            token=self._token,
        )
        return parse_latest_reading(payload)

    async def async_close(self) -> None:
        close = getattr(self._session, "close", None)
        if close is None:
            return
        result = close()
        if inspect.isawaitable(result):
            await result

    async def _ensure_login(self) -> None:
        if not self._token:
            await self.async_login()

    async def _post(
        self,
        url: str,
        *,
        context: str,
        body: Mapping[str, Any] | None = None,
        token: str | None = None,
    ) -> Any:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if token:
            headers["token"] = token
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.post(url, json=body, headers=headers) as response:
                    status = int(response.status)
                    if status in (401, 403):
                        raise WatergddAuthError(f"{context}失败：HTTP {status}")
                    if status >= 400:
                        raise WatergddApiError(f"{context}失败：HTTP {status}")
                    try:
                        payload = await response.json(content_type=None)
                    except Exception as err:  # noqa: BLE001 - 响应解析失败统一归类
                        raise WatergddParseError(f"{context}响应不是有效 JSON") from err
        except WatergddError:
            raise
        except (asyncio.TimeoutError, TimeoutError) as err:
            raise WatergddConnectionError(f"{context}超时") from err
        except Exception as err:  # noqa: BLE001 - 网络库异常统一归类
            raise WatergddConnectionError(f"{context}连接失败：{type(err).__name__}") from err
        return payload
