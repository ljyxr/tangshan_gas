# 唐山燃气网上营业厅 · Home Assistant 集成

从微信小程序「唐山燃气网上营业厅」获取账户余额与用量数据的 Home Assistant 自定义集成。生成的传感器与 `xiaoshi-state-grid-button` 水电燃气卡片格式兼容，可直接绑定到燃气按钮。

## 功能

- **余额传感器**：`sensor.tangshan_gas_<户号>_balance`（数值，单位「元」，`state_class: total`，图标 `mdi:cash`）
- **用量/费用传感器**：月费、月用量、日用量、燃气单价
- **日历属性**：余额实体携带 `daylist` / `monthlist` / `yearlist`，供燃气卡片日历跨月显示
- **分析区**：余额实体携带 `计费标准`（平均单价），供卡片右上角分析区渲染
- **集成品牌图标**：`brand/` 目录内置小程序 logo（兼容 Home Assistant 2026.3+ 本地品牌图片机制）

## 安装

### HACS（推荐）

1. HACS → 集成 → 右上角 ⋮ → 自定义存储库
2. 填入本仓库地址，类别选「集成」
3. 搜索「唐山燃气」并安装
4. 重启 Home Assistant

### 手动安装

将 `custom_components/tangshan_gas/` 整个目录复制到 HA 配置目录下的 `custom_components/`，然后重启 Home Assistant。

```
<config>/
└── custom_components/
    └── tangshan_gas/
        ├── __init__.py
        ├── api.py
        ├── config_flow.py
        ├── const.py
        ├── coordinator.py
        ├── sensor.py
        ├── manifest.json
        ├── translations/
        │   ├── en.json
        │   └── zh-Hans.json
        └── brand/
            ├── icon.png
            ├── icon@2x.png
            ├── logo.png
            ├── logo@2x.png
            ├── dark_logo.png
            └── dark_logo@2x.png
```

## 配置

设置 → 设备与服务 → 添加集成 → 搜索「唐山燃气网上营业厅」。

- **openId**：微信小程序鉴权标识（敏感信息，请勿外泄）。可通过抓包小程序请求获取。
- **刷新间隔**：默认 30 分钟
- **userType**：默认 1

## 数据接口

后端：`https://rqkf.tangshangas.net:4430/apis/business-gas-rqjt-wkf//wkf/`

| 用途 | 接口 |
|------|------|
| 账户列表/余额 | `account/accountBindingList` |
| 月度用量 | `account/gasConsumption` |
| 每日明细 | `account/gasConsumptionList` |

> 用量接口较慢（20~85 秒）且偶发超时，集成采用持久化缓存 + 后台定时刷新策略，首次加载与常规刷新从缓存读取，避免阻塞 HA 启动。

## 说明

- 本项目仅供个人在自有 Home Assistant 环境中使用，请遵守当地法律法规及服务条款。
- openId 属于敏感凭据，仓库中不含任何真实账号信息。
