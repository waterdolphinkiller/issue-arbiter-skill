# Project Constitution (L2 项目宪法)

- **project_name**: my-awesome-oss
- **stage**: growth  # 可选值: alpha (ROI≥1.2) | growth (ROI≥1.8) | mature (ROI≥2.5)

## Core Positioning (核心定位)
专注于轻量、零运行时依赖的浏览器端渲染引擎。

## Non-Goals (明确不做的事 - Gate 0 直接拦截依据)
1. 不内置网络请求重试与资源托管逻辑（交由宿主层处理）。
2. 不为兼容已停止维护的旧版浏览器增加 Polyfill 体积。
3. 核心包 Gzip 体积严禁突破 35KB。
