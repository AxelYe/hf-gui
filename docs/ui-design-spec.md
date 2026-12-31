# HF Model Manager UI 设计规范

> 适用对象：所有修改界面、主题、控件、样式表（QSS）与自定义绘制的开发者及智能体。
> 规范来源：`src/hf_model_manager/ui/theme.py`（颜色与圆角 token）、`ui/widgets.py`（通用控件）。
> 变更 UI 前必须先阅读本文件；如规范与实际代码冲突，以本规范为设计基准并在同一次改动中修正实现。

## 1. 核心原则

1. **单一事实来源**：所有语义颜色、圆角、按钮变体角色只在 `ui/theme.py` 定义，业务代码只能通过 token（`C.XXX`、`RADIUS_XXX`、`button_icon_color()` 等）引用。
2. **一个主题内组件样式统一**：同一种控件在任意页面、弹窗、侧边栏中必须使用同一套组件（`make_button` / `ThemedButton`、`IconButton`、`SurfaceCard`、`Pill`、输入框全局 QSS），不得在局部另写一套颜色、圆角或内边距。
3. **不跨主题混用**：禁止把深色主题的强调色/错误色/背景色写死成数字 `rgba(...)` 或十六进制字符串；浅色主题必须由 `LIGHT_TOKENS` 提供对应值。
4. **圆角收敛**：圆角只能取第 3 节定义的 token；禁止随意新增 `border-radius: 13px` 之类的孤立值。圆角容器内不得露出子控件的直角背景。
5. **文字与图标同角色**：按钮文字颜色由 QSS 的 `variant` 决定，图标颜色必须使用同一个角色 token（`button_fg_color` / `button_icon_color`），并随主题、禁用状态刷新。

## 2. 主题系统与切换约定

### 2.1 Token 与激活主题

- `DARK_TOKENS` / `LIGHT_TOKENS` 定义两套完整调色板；`set_theme(name)` 将当前主题 token 写入 `C` 并同步 `PILL_KINDS`。
- `apply_theme(app, name)` 依次完成：切换 token → 设置 Fusion 字体与 `QPalette` → 使用 `build_stylesheet()` 刷新全局 QSS → 同步 tooltip 与弹出层调色板 → 发出 `theme_bus.changed` 信号。
- 主窗口切换主题时通过 `MainWindow._recreate_window()` 重建整个窗口；需要跨主题复用（不重建）的控件必须订阅 `theme_bus.changed` 并在回调中刷新图标/重绘。
- **禁止**在模块导入或窗口创建时把 `C.XXX` 解析成十六进制字符串后长期保存；自定义绘制应在 `paintEvent` 中实时读取 `C.XXX`。确有缓存需求时必须订阅 `theme_bus.changed` 刷新。

### 2.2 新增颜色 token

1. 同时在 `DARK_TOKENS` 与 `LIGHT_TOKENS` 中添加同名键，值使用 `#RRGGBB` 或 `rgba(...)`。
2. 在 `theme.py` 或本文档中登记用途；不得只给一个主题添加 token。
3. 业务代码使用 `C.NEW_TOKEN` / `rgba(C.NEW_TOKEN, alpha)`，不得直接写值。

### 2.3 主要颜色 token 一览

| Token | 深色 | 浅色 | 用途 |
| --- | --- | --- | --- |
| `BG` | `#0E1117` | `#F3F5FA` | 主窗口/对话框背景 |
| `BG_SIDEBAR` / `SIDEBAR_TOP` | `#12161F` / `#131823` | `#EAEEF7` / `#F8FAFE` | 侧边栏渐变 |
| `SURFACE` | `#171C26` | `#FFFFFF` | 卡片、面板底色 |
| `SURFACE_2` | `#1E2432` | `#F2F5FB` | 输入框、次级按钮、菜单 |
| `SURFACE_3` | `#252C3D` | `#E5EAF4` | 悬停、聚焦输入框、Tooltip |
| `BORDER` / `BORDER_LIGHT` | `#272F40` / `#39445C` | `#D9E0EC` / `#B9C4D8` | 边框、分隔线 |
| `TEXT` / `TEXT_MUTED` / `TEXT_FAINT` | `#E9EDF6` / `#8F99AE` / `#616B80` | `#1A2233` / `#5C6880` / `#8994A9` | 主/次/弱文字与默认图标 |
| `ACCENT` / `ACCENT_2` | `#6D8BFF` / `#9A7BFF` | `#4F6EF7` / `#7C5CFC` | 强调色、主按钮渐变 |
| `ACCENT_HOVER` / `ACCENT_PRESSED` | 见 `theme.py` | 见 `theme.py` | 主按钮悬停/按下 |
| `ON_ACCENT` | `#FFFFFF` | `#FFFFFF` | 主按钮文字与图标、勾选标记、开关滑块、徽标数字 |
| `PRIMARY_DISABLED_BG` / `PRIMARY_DISABLED_FG` | `#3E4F96` / `#C9D2EA` | `#D5DCF7` / `#8E99BC` | 主按钮禁用态 |
| `OK` / `WARN` / `ERR` / `INFO` / `PURPLE` | 见 `theme.py` | 见 `theme.py` | 状态语义色 |
| `OVERLAY` | `#FFFFFF` | `#0B1220` | 悬停叠层/遮罩用途（按主题变化，不等同于白色文字） |

状态色与透明背景一律使用 `rgba(C.ERR, 0.12)` 这类即时计算；**禁止**写 `rgba(255, 107, 122, 0.12)` 或 `rgba(109, 139, 255, 0.16)` 等直接取自某一主题的数值。

## 3. 圆角规范

### 3.1 圆角 token

| Token | 值 | 适用组件 |
| --- | --- | --- |
| `RADIUS_XS` | `6px` | Tooltip、菜单项、下拉列表项、Checkbox、SpinBox 箭头悬停块 |
| `RADIUS_SM` | `8px` | 小号按钮、`IconButton`（flat）、标签页按钮、文件行、弹出层容器、错误提示条 |
| `RADIUS_MD` | `10px` | 常规按钮、输入框、搜索框、图标底块、运行状态卡片、二级信息条、本地文件子卡片 |
| `RADIUS_LG` | `14px` | 页面主卡片、设置分区卡片、下载任务卡片、浏览模型卡片、确认弹窗卡片、骨架卡片、Toast 消息提示 |
| `RADIUS_PILL` | `999px` | Pill 状态徽标、计数徽标、筛选 Chip、开关轨道、滚动条滑块、空状态圆形图标底 |

圆角实现优先级：**token → QSS `border-radius` → 自定义绘制 `drawRoundedRect`**。同一组件不得在不同页面出现不同圆角值。

允许的例外（不属于组件圆角，可保持几何形状）：

- `Avatar` 等严格圆形/椭圆（使用 `drawEllipse`）；
- 进度条轨道/填充按高度取半圆（`r = h / 2`）；
- 图标内部的小圆角（`icons.py` 中绘制在 24×24 画布内的图形）；
- 细小的指示条（侧边栏左侧 3px 激活条可按高度取半圆）。

### 3.2 圆角完整性：不允许“圆角后面还有直角”

1. **圆角容器必须包住或裁剪子控件**：圆角卡片内的背景块、行高亮、按钮、下拉框不得贴到卡片边界形成直角外露；优先使用 `SurfaceCard` 并由布局内边距（≥ 14px）保证子控件完整落在圆角内部。
2. 若子控件必须铺满圆角容器（例如通栏行背景），子控件自身也必须使用相同或更小的圆角，或者由容器通过 `QPainterPath`/`setMask` 将子控件裁剪为同一圆角形状。
 3. 原生弹出窗口（`QComboBox` 下拉、`QMenu`、自绘弹层）若在 QSS 中设置了圆角，必须同时对原生顶层容器启用圆角 mask/透明背景；仅设置 `QAbstractItemView` 的 `border-radius` 会露出方形窗口底色。`ComboBox` 已通过 `_round_popup()` 处理，`ActionMenu` 通过 `_round_menu()` 处理；新增弹出类控件必须复用同样做法。
4. 圆角容器内禁止使用“无选择器的 `background: transparent`”大面积清空背景；这不会裁剪圆角，反而会把子控件样式表规则中的圆角背景清除，留下直角色块或透明缺口。
5. `QScrollArea` 的视口天然是方形裁剪边界：滚动内容在视口边缘被截断属于滚动行为，不得据此给卡片使用直角；同时不应通过固定高度把圆角卡片截成半张（运行状态面板按实际 `sizeHint` 计算高度，超过上限才滚动）。
6. **模态框高度必须随内容自适应**：模式切换、错误提示显隐或其他内容变化后，必须重新按当前宽度计算并调整窗口高度（`layout.heightForWidth(width)` / `sizeHint()` / `minimumSizeHint()`），不得保留已隐藏区块的高度形成底部空白，也不得裁切内容。禁止只在显隐切换的信号回调里直接调用 `adjustSize()`：父布局缓存尚未刷新时会算入刚隐藏的区块；应在布局失效/激活后或通过 `QTimer.singleShot(0, ...)` 在下一事件循环再拟合。

## 4. 组件规范

### 4.1 按钮（`ThemedButton` / `make_button`）

**必须**使用 `make_button(text, variant, icon_name, small=...)` 或 `ThemedButton` 创建带文字按钮；不要在业务代码里直接 `QPushButton(...)` 后再手写颜色/图标。

| 变体 | 背景 | 文字 token（QSS） | 图标 token（代码） | 悬停 | 禁用 |
| --- | --- | --- | --- | --- | --- |
| `primary` | `ACCENT → ACCENT_2` 渐变 | `ON_ACCENT` | `ON_ACCENT` | `ACCENT_HOVER → ACCENT_HOVER_2` | `PRIMARY_DISABLED_BG` / `PRIMARY_DISABLED_FG` |
| `secondary` | 透明，`1px BORDER_LIGHT` 边框 | `TEXT` | `TEXT` | `SURFACE_2` 背景，`ACCENT` 边框 | `TEXT_FAINT` |
| `ghost` | 透明 | `TEXT_MUTED`（悬停 `TEXT`） | `TEXT_MUTED` | `SURFACE_2` | `TEXT_FAINT` |
| `danger` | `rgba(ERR, 0.12)` | `ERR` | `ERR` | `rgba(ERR, 0.22)` | `SURFACE` / `TEXT_FAINT` |

- 图标统一使用 `button_fg_color(variant, enabled)` / `button_icon_color(...)` 取色，**禁止**按变体写死 `#FFFFFF`（`danger` 按钮因此曾出现白图标 + 红文字）。
- 图标尺寸：小按钮 15px、常规按钮 16–17px，图标由 `icons.icon()` 实时生成；按钮启用/禁用、主题变化时 `ThemedButton` 自动重新生成图标并重抛光。
- 运行中切换状态时用 `set_variant()` / `set_icon_name()`，不要在外部直接 `setProperty` 后忘记 `repolish`。
- 裸 `QPushButton`（含 `ConfirmDialog` 等）必须转换为 `ThemedButton`；`make_button` 的定义唯一保留在 `ui/widgets.py`，`ui/pages/common.py` 仅作转发。

### 4.2 图标按钮（`IconButton`）

- 无边框方形按钮，`flat=True`，圆角由 `QPushButton[flat="true"]` 统一为 `RADIUS_SM`。
- 默认颜色为 `TEXT_MUTED`；传入 `C.ACCENT` / `C.ERR` 等语义 token 时会记录 token 名并在 `theme_bus.changed` 时按当前主题重新取色。
- 业务上若需状态色（如停止按钮悬停/运行状态点），同样使用 `C.*` token，不得写死色值。

### 4.3 输入控件

- `QLineEdit`、`QPlainTextEdit`、`ComboBox`、`SpinBox`：背景 `SURFACE_2`、文字 `TEXT`、边框 `BORDER`、圆角 `RADIUS_MD`；悬停 `BORDER_LIGHT`，聚焦 `ACCENT` 边框 + `SURFACE_3` 背景。
- 搜索框（`#searchInput`）与其他输入框保持同一圆角档位 `RADIUS_MD`，不再单独使用 13px。
- `ComboBox` 弹出列表圆角 `RADIUS_SM`、列表项 `RADIUS_XS`，顶层弹出容器由 `_round_popup()` 裁剪，显示前必须显式设置当前主题调色板。
- `SpinBox` 箭头由控件自绘（读取 `C.TEXT_MUTED`/`C.ACCENT`/`C.TEXT_FAINT`），悬停底块圆角 `RADIUS_XS`；不得改回依赖 QSS 三角形。

### 4.4 卡片与容器（`SurfaceCard`）

- 页面级/分区级卡片：`RADIUS_LG`（14px）；`SurfaceCard` 默认已是 `RADIUS_LG`。
- 嵌套信息条、本地详情中的 GGUF/文件子卡片、运行状态列表项：`RADIUS_MD`（10px）。
- 卡片内边距保持统一：页面卡片左右 ≥ 18px、上下 ≥ 14px；嵌套子卡片 ≥ 12px；按钮与卡片边缘之间不得为 0。
- 卡片背景/边框颜色来自 `C.SURFACE`/`C.BORDER`；悬停高亮使用 `SURFACE_3` 与 `ACCENT` 混合，不得写死。

### 4.5 Pill、计数徽标与 Toast

- `Pill` 使用 `RADIUS_PILL`，颜色来自 `PILL_KINDS`（由 `C.*` 派生），业务代码只用语义 `kind`：`accent/ok/warn/err/info/purple/muted`。
- 侧边栏运行数量徽标、运行状态行内计数：`rgba(C.ACCENT, 0.16)` 背景 + `C.ACCENT` 文字 + `RADIUS_PILL`。
- `Toast` 消息提示使用圆角矩形 `RADIUS_LG`，不得用 `RADIUS_PILL` 画成椭圆/胶囊形；图标颜色取自对应语义 token；阴影/边框按当前主题 token 绘制。

### 4.6 滚动区域与容器级样式（重点）

- 全局 QSS 已统一设置 `QScrollArea` 透明、无边框，以及 `QScrollArea > QWidget > QWidget` 内容透明；页面只需使用 `ScrollColumn`。
- **禁止**在容器（QWidget / QScrollArea 内容 / 弹窗 holder）上调用 `setStyleSheet("background: transparent;")` 或不带限定的 `background: transparent;` 规则。Qt 会把无选择器规则应用到后代，覆盖按钮 `variant` 的背景，导致本地模型「运行模型 / 停止运行 / 删除」等按钮丢失主题底色，文字与图标颜色看似“没有继承主题样式”。
- 必须让容器透明时：优先不设样式（`WA_TranslucentBackground` / `setAutoFillBackground(False)`）；需要 QSS 时必须用类型/objectName/动态属性限定，例如 `QScrollArea > QWidget > QWidget#scrollContent { background: transparent; }`。
- 局部 QSS 只能匹配自身，例如对话框用 `QDialog { background: ...; }`、确认遮罩用 `ConfirmDialog { ...; }`，禁止写会影响后代的裸声明。
- 不要在长生命周期控件上缓存主题解析结果（如 `QColor(C.SURFACE)` 后不再更新）；主题切换重建窗口的控件可在创建时取值，跨主题保留的控件必须用 `theme_bus` 或 `paintEvent` 实时读取。

### 4.7 弹窗、菜单与提示

- `ModelDetailDialog` / `LocalDetailDialog` / `RunModelDialog`：根级 `QDialog` 背景用 `C.BG`，内部使用 `SurfaceCard` 与全局输入框/按钮样式；不自创卡片圆角。
- 运行模型等会动态显隐内容块的模态框：内容变化后调用统一的拟合方法（`RunModelDialog._fit_to_content`），保留当前宽度、按 `heightForWidth(width)` 重算高度并 `resize`；切换是否显示子区块时用 `QTimer.singleShot(0, ...)` 延后到布局失效生效后再拟合，避免 `adjustSize()` 使用过期缓存导致高度变大和底部空白。
- 运行模型对话框的「运行参数」卡片（`RunModelDialog.params_card`）最大高度固定为 `PARAMS_MAX_HEIGHT = 400`：标题固定，下面的 `params_scroll`（`QScrollArea`）按内容高度自适应，内容超出可用高度时在卡片内部纵向滚动。滚动区高度变化后必须同步刷新待处理布局（`sendPostedEvents(..., LayoutRequest)` 后再次 `activate`）并重新拟合窗口，确保从 llama-tts 切回 llama serve 后卡片收缩且滚动条消失；不要在容器上写裸 `background: transparent`，滚动内容保持透明但后代按钮保留主题背景。
- Tooltip：`QToolTip` 使用 `SURFACE_3` 背景、`TEXT` 文字、`RADIUS_XS`；`_TooltipThemeSync` 负责把原生 tooltip 窗口调色板与当前主题同步。
- 弹出菜单统一使用 `ActionMenu`（`ui/widgets.py`，继承 `QMenu`）：背景 `C.SURFACE_2`、边框 `C.BORDER_LIGHT`、圆角 `RADIUS_SM`；在 `showEvent`/`resizeEvent` 中按当前主题同步调色板并重建圆角 mask，不得直接使用未定制的原生 `QMenu` 或沿用旧主题的黑色窗口。
- `ActionMenu` 必须在 `paintEvent` 中、菜单项绘制完成之后，用当前主题的 `C.BORDER_LIGHT` 沿 `RADIUS_SM` 圆角显式重绘 1px 边框（矩形内缩 0.5px 以免被抗锯齿和 mask 裁掉）；不得只依赖 QSS 的 `QMenu { border: ... }`。原生弹出层在 Windows 上可能不绘制 QSS 边框，而菜单背景 `C.SURFACE_2` 与卡片背景相同，缺少边框会让菜单与卡片融为一体。
- `ActionMenu.popup_for(anchor)`：菜单右对齐锚点下方 2px 弹出；下方空间不足时翻到锚点上方，并按可用屏幕区域保留 8px 边距。
- 菜单项图标在 `action.setData(icon_name)` 中保存图标名，显示前按当前主题 token 重绘；危险操作（删除）使用 `C.ERR`，其余操作使用 `C.TEXT_MUTED`，危险项与普通项之间加分隔线。
- 菜单关闭（`aboutToHide`）后必须复位触发器状态（如 `chevron-down` 图标），并停止悬停计时器。

### 4.8 自定义绘制控件

1. `paintEvent` 内实时读取 `C.*`；如需保存状态色，存 token 名（如 `_color_token`）而不是解析后的 QColor。
2. 勾选标记、开关滑块、徽标文字、头像文字等“放在强调色之上”的内容统一使用 `C.ON_ACCENT`，不要写死白色；如未来浅色主题改为浅强调底，只需调整 token。
3. 背景与边框用带抗锯齿的 `drawRoundedRect`，圆角取 `RADIUS_*`；需要裁剪渐变时使用 `QPainterPath` 圆角裁剪，不要用 `drawRect` 直接盖在圆角底上。
4. 自定义绘制控件（`NavButton`、`Chip`、`TabButton`、`FileRow`、`StatCard` 等）如需局部高亮，高亮区域必须自身带圆角，不得在圆角容器内画直角矩形高亮。

### 4.9 卡片操作折叠与响应式网格

- 本地模型卡片等操作较多的条目，在操作行只常驻「详情」（`ghost`）与「运行模型」（`primary`）；运行中时「运行模型」替换为「停止运行」（`danger`），右侧保留「更多操作」`IconButton`（`chevron-down`，`C.TEXT_MUTED`）。
- 次要操作（打开文件夹、复制路径、删除）统一折叠进 `ActionMenu`：不直接暴露在卡片操作行；删除项使用 `C.ERR` 图标，并与前项之间加分隔线。菜单项在 `retranslate` 时同步文本与图标。
- 悬停展开：指针进入「更多操作」后延时约 140ms 打开菜单；菜单打开后，指针位于触发器或菜单矩形（外扩 4px）内时保持显示，离开约 450ms 后关闭；点击触发器可切换菜单，点击打开的菜单不自动关闭；菜单关闭后复位箭头图标。
- `CardGrid` 重排前必须 `takeAt(0)` 清空旧单元格再 `addWidget`，避免跨 Qt 版本重复 `addWidget` 不移动旧单元格；卡片需设置合理的 `minimumSizeHint`，随列宽等宽收缩，窄屏自动降为单列且右侧不越界。

## 5. QSS 编写规则

- 全局 QSS 只由 `theme.build_stylesheet()` 生成，使用 f-string 注入 `C.*` 与 `RADIUS_*`；不要在页面中拼接大段全局样式。
- 选择器必须限定到目标控件（类型 + objectName / 动态属性）。局部 `setStyleSheet` 只用于语义明确的控件（如 `TabButton`、`Chip`），且必须在主题切换或状态变化后重新应用。
- 动态属性（`variant`、`size`、`flat`）必须在控件 polish 前设置，或使用 `restyle()` / `repolish()` 重新应用。
- 禁止在 QSS 中写裸色值（`#FFFFFF`、`rgba(255, 107, 122, ...)`）；`ON_ACCENT` 等语义角色必须来自 token。
- 原生弹出层（ComboBox 下拉、Tooltip）不受普通 QSS 背景级联控制，需显式设置 palette，并在显示时同步当前主题。

## 6. 主题验证与测试要求

每次涉及 UI/主题的改动，提交前必须完成：

1. **双主题检查**：`HF_PREVIEW_THEME=dark` 与 `HF_PREVIEW_THEME=light` 各运行一次 `uv run python scripts/ui_preview.py zh_CN 1.5`（至少检查 本地模型、设置、运行状态面板、运行模型对话框）；确认按钮文字/图标颜色一致、圆角完整、无旧主题残留色。
2. **自动化测试**：`uv run python -m compileall -q src` 与 `uv run pytest -q` 全部通过；主题相关测试至少覆盖：
   - 每个按钮变体在 dark/light 下的图标颜色与文字 palette 一致（primary=ON_ACCENT、secondary/ghost=TEXT、danger=ERR）；
   - 图标在 `apply_theme()` 后无需重建按钮即可刷新；
   - 位于 `ScrollColumn` 内的 primary 按钮仍保留强调色背景（防止容器级透明规则回归）；
   - 侧边栏运行状态面板位于「设置」正上方；
    - Toast 消息提示为圆角矩形而非胶囊/椭圆；
     - 运行模型对话框在 llama serve 与 llama-tts 模式间往返切换、错误提示显隐后，高度等于当前内容的拟合高度且不留空白；
   - 新主题 token 在 `DARK_TOKENS` / `LIGHT_TOKENS` 成对出现。
3. **组件一致性自查**（提交前逐项确认）：
   - [ ] 新按钮是否通过 `make_button` / `ThemedButton` 创建？是否有多余的硬编码 `#FFFFFF` / `rgba(...)`？
   - [ ] 新图标是否用 `C.*` 或 `button_icon_color()` 取色？是否会在主题切换后刷新？
   - [ ] 新圆角是否取 `RADIUS_*`，没有新增孤立像素值？
   - [ ] 圆角容器内是否有通栏直角子背景？弹出层是否做了 mask/调色板同步？
   - [ ] 是否在容器上调用了裸 `background: transparent` 或局部 QSS 影响了后代按钮/输入框？
   - [ ] 是否在 `theme.py` 同时更新了深浅两套 token？

## 7. 常见错误速查

| 错误写法 | 后果 | 正确做法 |
| --- | --- | --- |
| `color = "#FFFFFF"` 给 danger 图标 | 浅色主题白图标配红文字，几乎不可见；深色主题同样与文字角色不一致 | `button_icon_color(variant, enabled)` |
| `QWidget.setStyleSheet("background: transparent;")` 用于滚动内容/面板 | 子按钮 QSS 变体背景被覆盖，文字/图标像“没跟主题” | 限定选择器或设置 `autoFillBackground(False)`；用全局 QSS `#scrollContent` |
| `rgba(255, 107, 122, 0.1)` 写进错误提示 | 浅色主题仍用深色主题的错误色 | `rgba(C.ERR, 0.1)` |
| 页面里写 `border-radius: 13px` / `12px` / `16px` | 圆角风格发散 | 选 `RADIUS_XS/SM/MD/LG/PILL` |
| 给圆角卡片内加通栏 `QWidget` 背景 | 卡片圆角处露出直角色块 | 保持内边距或让子块自身带圆角/裁剪 |
| `Toast` 使用 `RADIUS_PILL` | 44px 高的消息条两端全圆，呈胶囊/椭圆而非圆角矩形 | 使用 `RADIUS_LG` |
| 模态框在信号回调中直接 `adjustSize()` 后切换模式 | 布局缓存仍含刚隐藏的区块，窗口变高并出现底部空白 | 布局失效/激活或在 `QTimer.singleShot(0, ...)` 中按 `heightForWidth(width)` 重算并 `resize` |
| 图标 pixmap 在控件构造时写死颜色 | 主题切换或状态切换后图标仍是旧色 | `ThemedButton` / `theme_bus.changed` 刷新 |

## 8. 相关文件索引

- 主题 token、圆角、QSS、`theme_bus`、按钮角色：`src/hf_model_manager/ui/theme.py`
- `ThemedButton` / `IconButton` / `SurfaceCard` / `Pill` / `Toast`：`src/hf_model_manager/ui/widgets.py`
- 页面公共组件（`make_button` 转发、`ScrollColumn`、`PageHeader`、`EmptyState`）：`src/hf_model_manager/ui/pages/common.py`
- 侧边栏与运行状态面板：`src/hf_model_manager/ui/main_window.py`、`src/hf_model_manager/ui/run_panel.py`
- 文档索引：`AGENTS.md`
