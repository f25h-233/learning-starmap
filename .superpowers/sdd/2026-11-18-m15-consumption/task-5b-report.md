# T5b Report — 星座路由与 UI

## 实施内容

- `/cards` 无 `status`、`q`、`view` 时渲染主题首页；`status`、`q`、`view=dormant` 保持旧平铺流程，并各自只记一次 `cards_view`。
- 新增 `/collections` 主题页别名、`/theme/{id}` 详情页，以及重命名、合并、归档 API。
- 新增主题首页/详情模板，主题卡按主题链接隔离；页面返回和全部卡入口保留 subject。
- `observe.summary()` 增加按 subject 过滤的 `theme_views` 计数；主题详情访问只记 `theme_view`。
- 前端增加 `renameTheme(themeId)` JSON 请求；平铺页增加回星座链接。
- 新增 `tests/m15_05_themes_http.py` 覆盖 HTTP、SSR、API、事件差值和学科隔离。

## TDD

- 红灯：先运行新增 HTTP 测试；默认 `/cards` 主题视图、`/collections`、主题详情/API、主题视图计数、主题模板及前端接线等预期失败。
- 绿灯：实现后新增 HTTP 套件全部通过。
- 断言调整：主题首页使用非 `.card-item` 的 `.theme-row`，满足 brief「没有 `.card-item` 平铺卡片」的明示断言；其它需求保持原口径。

## 测试

通过：

- `tests/m15_05_themes_http.py`
- `tests/m15_05_themes.py`
- `tests/m15_04_digest.py`
- `tests/m15_03_lifecycle.py`
- `tests/m1_02_page_events.py`
- `tests/m2_00_consumption.py`
- `tests/m1_01_ui_event.py`, `m1_03` 至 `m1_05`, `m1_09` 至 `m1_13`, `m1_15`
- `tests/m2_01_frontend_codeblock.py`
- `tests/m15_01_migration.py`
- `tests/smoke_slice.py`
- `node --check static/app.js`

未通过：

- `tests/m1_06_embed_health.py`, `m1_07_reindex.py`, `m1_08_message_index.py`, `m1_14_embed_robust.py`：向量建索引/查询失败，运行环境报告 `sqlite-vec 扩展不可用，无法写向量表`；这些失败与本次路由、模板、计数改动无关。
- `tests/m15_02_auto_accept.py`：两个失败。其卡库断言访问无参数 `/cards?subject=math` 并要求其中出现 `archiveCard(`，与本任务明确要求的默认主题视图冲突；另一项向量索引样本为空，与上述 sqlite-vec 环境失败一致。该既有测试不在 T5b 允许修改范围内。

总计完整回归集合 24 个测试脚本：19 通过，5 失败。另已单独运行 brief 指定的 T5b 定向套件。

## 偏差与边界

- `m15_02_auto_accept.py` 的默认平铺断言无法与 T5b 默认主题首页要求同时成立；按 brief 实现默认主题视图，未改该越界测试。
- `theme_view` 采用测试前后事件计数差值，并核验其它事件与另一学科计数不变。
- 真实请求 `/theme/999999` 验证 404；空主题文案与全部卡入口分开断言，没有使用 `A or B`。
- `cards_page` 保留完整 `status_map`、休眠与搜索逻辑，只在其前插入默认主题分支。
- 空守卫：仅暂存并提交 `app/main.py`、`app/services/observe.py`、`templates/cards.html`、新建 `templates/themes.html`、`templates/theme.html`、`static/app.js`、新建 `tests/m15_05_themes_http.py`；不包含计划文件、T5a service/test 或其它工作区修改。
