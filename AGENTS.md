# AGENTS.md

本文件面向在本仓库工作的智能体与贡献者，提供文档索引和硬性约定。

## 文档索引

| 文档 | 内容 | 何时必读 |
| --- | --- | --- |
| [UI 设计规范](docs/ui-design-spec.md) | 主题 token、圆角 token、按钮/输入框/卡片/滚动区域/弹窗组件规范、主题切换与 QSS 陷阱、验证清单 | 任何涉及界面、主题、颜色、圆角、图标、QSS 或自定义绘制的改动 |
| [README](README.md) | 功能说明、快速开始、架构设计、推理引擎、构建与测试 | 了解项目全貌或排查功能时 |

## UI 改动约定（摘要）

- 改 UI 前先阅读 [docs/ui-design-spec.md](docs/ui-design-spec.md)，遵守其中的 token、组件与圆角规范。
- 所有语义颜色、圆角、按钮文字/图标角色必须来自 `src/hf_model_manager/ui/theme.py` 的 token（`C.*`、`RADIUS_*`、`button_icon_color()`）；禁止在页面或控件中写死跨主题十六进制色值或数字 `rgba(...)`。
- 带文字按钮统一用 `ui/widgets.py` 的 `make_button` / `ThemedButton`（`ui/pages/common.py` 仅转发），`IconButton` 用于纯图标按钮；文字与图标必须使用同一主题角色并随主题切换刷新。
- 圆角统一使用 `RADIUS_XS/SM/MD/LG/PILL`，不要新增任意像素圆角；圆角容器内不得露出直角子背景，原生弹出层需做圆角 mask 与主题调色板同步。
- Toast/消息提示层使用圆角矩形 `RADIUS_LG`，不得使用 `RADIUS_PILL` 画成椭圆或胶囊形。
- 弹出菜单统一使用 `ui/widgets.py` 的 `ActionMenu`（`RADIUS_SM`、当前主题调色板与窗口 mask、`popup_for(anchor)`）；`ActionMenu` 需在 `paintEvent` 中显式绘制 `C.BORDER_LIGHT` 圆角边框，不能只依赖 QSS（原生弹层可能不画边框，背景与卡片相同会融为一体）；本地模型卡片操作行只常驻「详情」和「运行模型」/「停止运行」，其余操作折叠进 `ActionMenu`，悬停约 140ms 打开、指针在触发器或菜单内保持显示、离开后关闭；`CardGrid` 重排前用 `takeAt(0)` 清空旧单元格，卡片随列宽收缩不裁剪。
- 模态框内容（模式切换、错误提示等）变化时必须自适应高度：按当前宽度以 `heightForWidth(width)` 等重算并 `resize`，显隐区块变化后延后到布局失效生效（如 `QTimer.singleShot(0, ...)`）再拟合；禁止只在信号回调里直接 `adjustSize()`，否则会保留已隐藏内容的高度并出现空白。运行模型对话框的「运行参数」卡片最大高度 400px，超出时内部滚动；滚动高度变化后需同步布局并重新拟合窗口。
- 禁止在容器上设置无选择器的 `background: transparent`（会级联清空后代按钮变体背景）；滚动内容透明使用全局 QSS 或限定选择器。
- 涉及主题/UI 的改动需运行 `uv run python -m compileall -q src`、`uv run pytest -q`，并用 `scripts/ui_preview.py` 分别检查 dark 与 light 主题截图。

## 常用命令

```powershell
uv sync
uv run hf-model-manager
uv run pytest -q
$env:HF_PREVIEW_THEME='light'; uv run python scripts/ui_preview.py zh_CN 1.5   # 截图输出到 build/screenshots
```

## 工作习惯
- 所有代码必须在 `src/` 目录下，禁止在 `src/` 以外的目录下创建文件或目录。
- 每次完成任务后，如果项目有新的功能或变更，必须在 `README.md` 中更新说明。
- 项目文件修改后，自动提交到本地仓库。
- 开发出现的错误和问题，记录到记忆文件或项目规范中，避免重复出现。

## 测试与目录提示

- 测试位于 `tests/`，主题相关测试见 `tests/test_theme_switch.py`，推理界面测试见 `tests/test_inference_ui.py`。
- 开发模式下 `paths.app_dir()` 为项目根目录；运行时设置、语言文件、`downloads.json`、`logs/` 均位于程序同级目录。
