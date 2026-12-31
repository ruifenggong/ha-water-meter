# Home Assistant 水表

[English](README.md) · [更新日志](CHANGELOG.md)

非官方 Home Assistant 自定义集成：使用 watergdd.com 在线服务的手机号和密码登录，读取最新一期
抄表数据，提供用水量和费用传感器。支持 HACS 自定义仓库和手动安装。

> **状态**：接口路径和字段于 2026-12-31 从该服务的网页前端核对；一位邻居在修正请求头
> `Accept` 后，用真实账号确认登录成功、4 个传感器都有读数（2026-12-31 反馈），2.0.2 已包含该
> 修复以及配置流程会话清理。多用户编号、重新认证、长期令牌续期和未来接口改版仍需观察，建议定期
> 与服务方官方渠道的读数核对。本项目不是该服务运营方的官方项目，与其无关；使用的是非公开承诺
> 稳定的网页接口，接口改版后可能需要更新。

## 功能

- 手机号 + 密码登录（密码按网页端要求以 md5 提交），读取并选择账号下的用户编号（`archiveNo`）。
- 从 `readingArray` 里按抄表月份取最新一期，生成 4 个只读传感器：

| 传感器 | 字段 | 单位 | 说明 |
| --- | --- | --- | --- |
| 本期读数 | `thisMonthRead` | m³ | 本次抄表读数，`water` / `total_increasing` |
| 实用水量 | `reallyUse` | m³ | 本期实用水量，`water` / `total_increasing` |
| 实收水费 | `totalWaterFee` | CNY | 实收水费，`monetary` / `total` |
| 实收污水处理费 | `sewWaFee` | CNY | 实收污水处理费，`monetary` / `total` |

英文界面下的传感器名称为 Current reading / Water used / Water charge / Sewage charge。

共同属性：`read_meter_month`（抄表月份原文）、`last_month_read`（上月读数）、
`collection_status`（收费状态原文）、`water_use_type`（用水类型原文）。

- 接口失败、字段缺失、数值非法都会让实体变为 `unavailable`，**不会把故障显示成 0**。
- 只读：不缴费、不充值、不控制阀门；不保存姓名、地址、联系电话。

## 安装

### HACS 自定义仓库

1. HACS → 集成 → 右上角菜单 → **自定义存储库**。
2. 添加 `https://github.com/ruifenggong/ha-water-meter`，类别选择 **Integration**。
3. 在 HACS 中搜索「Water Meter」并安装。
4. 重启 Home Assistant。

### 手动安装

把 `custom_components/watergdd/` 整个目录放到 Home Assistant 配置目录的
`custom_components/watergdd/`，然后重启 Home Assistant。注意不要在中间多套一层目录：

```text
config/custom_components/watergdd/manifest.json
```

无需额外 Python 依赖（只使用 Home Assistant 自带的 aiohttp 和标准库）。

## 配置

设置 → 设备与服务 → 添加集成 → 搜索「Water Meter」。

1. 输入网上营业厅或公众号绑定的手机号和密码。
2. 登录成功后：
   - 只有一个用户编号：直接创建条目；
   - 多个用户编号：出现「选择用户编号」步骤，选择一个；
   - 没有用户编号：提示「该账号下没有可用的水表档案」。
3. 生成设备和 4 个传感器。

密码保存在 Home Assistant 配置条目（`.storage/`，私有目录）；日志不打印手机号、密码和
token。设备名、条目标题和实体属性里没有手机号或完整用户编号。

### 选项

设置 → 设备与服务 → Water Meter → 配置：

- **刷新间隔（秒）**：默认 `1800`，范围 `300`–`86400`。水表抄表后数值才变化，建议保持
  6 小时以上（`21600`）。

### 重新认证

密码修改或登录失效后，Home Assistant 会提示「重新认证」。重新输入手机号和密码即可；如果原
用户编号不在该账号下，会重新选择或自动换到新编号。

## 数据与可靠性

- 默认每 30 分钟查询一次；登录令牌只保存在内存中，HA 重启或令牌失效时会自动重新登录一次。
- 认证错误会触发 Home Assistant 的重新认证；网络错误、接口错误转为 `UpdateFailed`，
  实体保持 `unavailable`，不会出现伪造的 0。
- 可选字段（如 `sewWaFee`）缺失时对应传感器显示 `unknown`，不会补 0。
- 刷新间隔在集成选项里修改，修改后条目自动重载。

## 隐私与安全

- 开启 TLS 证书校验，使用 Home Assistant 提供的 aiohttp 会话；不使用 `requests`，不关闭
  证书验证。
- 手机号、密码不进入实体属性、设备名或日志；诊断信息会对手机号、密码、用户编号脱敏。
- 集成源码只用标准库和 Home Assistant 自带组件；没有额外依赖。

## 安全声明

本集成只做只读查询：

- 使用用户提供的账号密码登录 watergdd.com 在线服务，调用抄表数据接口。
- 不缴费、不充值、不修改账户资料、不控制阀门或设备，也不注册、变更账号。
- 不绕过验证码或其他验证，不收集、不上传数据到第三方，所有请求只发往 `https://www.watergdd.com`。
- 凭据只保存在本机 Home Assistant 配置条目中，不写入日志。

## 故障排查

| 现象 | 可能原因 |
| --- | --- |
| 添加集成提示「手机号或密码错误」 | 手机号/密码不对，或账号未在网上营业厅设置密码 |
| 添加集成提示「无法连接供水服务」 | 网络、DNS、TLS 证书链或站点维护 |
| 提示「该账号下没有可用的水表档案」 | 账号下没有绑定户号，先到公众号/网厅绑定 |
| 提示「供水服务返回错误，请查看日志」 | 站点返回了业务错误或接口结构变化，查看 HA 日志中的「水表数据更新失败」 |
| 实体显示 `unavailable` | 最近一次取数失败；查看日志中的错误原因，修复后自动恢复 |
| 某个金额/水量实体 `unknown` | 该字段本次响应中没有返回（可选字段），不是 0 |
| 修改密码后提示重新认证 | 正常行为，重新输入手机号和密码即可 |

排查时先看 Home Assistant 日志：

```yaml
logger:
  logs:
    custom_components.watergdd: debug
```

日志和诊断里不会出现密码或 token。缺字段时，错误信息会列出缺失字段名和本次可用字段名，
便于接口改版后更新解析。

## 已知限制

- 只取最新一期抄表记录；欠费、月度历史、余额和缴费入口未接入。
- 只支持手机号 + 密码登录，不支持微信 OAuth 或短信验证码。
- 一个配置条目对应一个用户编号；多个用户编号需要分别添加。
- 接口路径和字段来自 2026-12-31 的网页前端代码，邻居已用真实账号验证基本登录和取数；
  多用户编号、重新认证、长期令牌续期和接口改版后的行为仍需观察。
- 站点证书当前有效期到 2027-01-08；证书过期后 `verify_ssl=True` 会连接失败，应等站点续期，
  不要用关闭证书校验绕过。

## 开发与自检

本仓库只依赖 Python 3.11+ 标准库即可运行离线自检：

```bash
python3 -B tests/selftest_watergdd.py
```

当前自检 91 项通过，覆盖登录/用户编号/抄表解析、成功码、缺字段与非数字报错、不补 0、
md5 登录体、token 请求头、超时与连接错误、静态安全约束、manifest 与三份翻译一致、
发布元数据。GitHub Actions 还会运行 hassfest 和 HACS 校验。

目录结构：

```text
custom_components/watergdd/   Home Assistant 集成
tests/selftest_watergdd.py    离线自检
.github/workflows/validate.yml CI 校验
```

## 许可

[Apache License 2.0](LICENSE)。Copyright 2026 mijia_auto contributors。

本仓库是独立实现，接口路径与字段依据该服务的公开网页前端代码核对，未复制第三方代码。

## 免责声明

本项目与该供水服务运营方无关，未获其授权或技术支持。使用本项目可能违反相关服务的用户
协议；因使用本项目造成的账号、数据或费用问题，维护者与贡献者不承担责任。
