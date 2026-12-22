# 影视热度榜 · MoviePilot V3

在[抖音开放平台](https://open.douyin.com/platform/resource/docs/openapi/data-open-service/douyin-tv-tops-data/get-douyin-tv-tops/)申请 discovery.ent。个人抖音登录无法替代应用授权。只向抖音官方接口提交应用凭据，请限制 MP 管理权限。

1. 填写应用 Client Key 和 Client Secret，勾选电影或电视剧，分别填写热度下限并保存。
2. 在数据页点击「刷新预览」。读取本周榜的综合热度 hot，等于门槛也算达标。手动刷新只更新榜单，不会添加订阅。官方榜每日更新，电影最多 30 条，电视剧最多 10 条。
3. 确认预览后启用「每日刷新」和「自动添加订阅」。默认按 MP 时间每天 01:05 检查，先电影后电视剧，各自按热度降序，合计最多新增 3 条。仅启用每日刷新时只预览。
4. 限制为片名、年份、类型一致且有媒体 ID 的条目。多季剧没有明确季号且识别到多季时跳过。已有订阅、已入库和最近 2000 条成功记录不重复添加。取消订阅不会自动重新添加。不会取消降温的订阅。

插件只创建 MP 订阅，后续搜索和下载使用 MP 自身规则。配置中包含应用凭据，请勿公开分享。数据页显示最后一次检查结果，手动预览会替换上次展示。

前端源码在 frontend/douyinheat，运行 npm ci 和 npm run build 生成 dist/assets/remoteEntry.js。宿主提供 Vue 实例。
