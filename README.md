# HF Model Manager

现代风格的 Hugging Face 模型下载管理桌面应用：浏览/搜索模型、查看详情、断点续传下载、管理本地模型、通过推理引擎运行本地 GGUF 模型，并内置使用文档（程序使用指南与 llama.cpp serve API 参考），支持 Nuitka 单文件分发。

界面基于 PySide6 自绘（无外部图片资源），内置暗色与亮色现代主题（可在设置中切换），包含淡入、悬停高亮、进度动画、Toast 提示与弹出层详情。

## 功能

- **模型浏览**：调用 Hugging Face `/api/models` 的全部搜索字段——关键词 `search`、作者 `author`、任务 `pipeline_tag`、库 `library`、语言 `language`、标签 `filter`、参数量 `num_parameters`、训练数据集 `trained_dataset`、应用 `apps`、`gated`、`inference`、排序 `sort/direction`；卡片网格展示作者、点赞、下载量、更新时间、标签与 GGUF 标记；点击卡片弹出详情层（模型卡摘要、文件列表及大小、GGUF 文件元数据）；本地下载目录命中的模型标记「已下载」，正在下载的标记「下载中」。
- **下载管理**：查看所有下载任务、实时进度条、速度、ETA、当前文件与文件计数；支持暂停 / 继续 / 取消 / 重试 / 删除 / 清除已完成；断点续传；并发上限与限速在设置中调整后即时生效。
- **本地模型管理**：扫描下载目录中的模型，展示大小、完成时间、文件完整性（缺失 / 大小不符标记）、GGUF 量化类型与参数量；可打开目录、复制路径、查看详情、删除模型；本地模型卡片操作行仅常驻「详情」与「运行模型」/「停止运行」，打开目录、复制路径与删除折叠进「更多操作」弹出菜单——鼠标移入展开图标约 140ms 后自动弹出，移入菜单保持显示，离开后关闭，点击图标也可切换；卡片等宽可收缩，窄屏自动降为单列，避免模型卡片被裁剪。卡片可直接选择推理引擎、模型文件与运行参数启动模型，运行时卡片显示运行标记与「关闭模型运行」按钮；同一模型的多任务批次还会在运行标记上显示任务进度（如「运行中 2/5」）。
- **推理引擎**：可扩展的引擎适配器架构，首期支持 `llama.cpp` 的 `llama serve`（由 `llama` 可执行文件服务子命令提供的 OpenAI 兼容 HTTP 服务）与 `llama-tts`（文本转语音输出 WAV）两种模式。在本地模型卡片点击「运行」，选择引擎、模式、GGUF 文件并设置 `-ngl`、上下文长度、线程数、设备、监听地址/端口（`llama serve`）或提示词、输出文件、说话人文件（`llama-tts`）及额外参数；「运行参数」卡片最大高度为 400px，内容超出时在卡片内部纵向滚动（引擎/模型区与底部按钮保持固定），避免对话框高度超出屏幕；使用 `llama.cpp` 时，程序调用 `llama` 同目录的 `llama-cli --list-devices` 获取可用设备列表作为选项，选中后以 `--device <设备>` 传给 `llama`/`llama-tts`，未选择时不传 `--device`，设备列表获取失败时仅在设备栏提示且不影响默认运行；`llama-tts` 的提示词输入框为五行文本高度，并提供默认关闭的「多行拆分」开关：开启时先去除首尾空白并把连续换行合并为单换行，再按行拆分为多个合成任务，每个任务独立运行并写入各自日志，输出文件名在扩展名前插入从 1 开始的序号（如 `voice_1.wav`、`voice_2.wav`）；关闭时使用完整文本合成且输出文件名不变；选择主模型文件后会自动匹配同目录下的 mmproj 多模态投影文件并选中，也可手动改选、浏览其他文件或选择不使用（不使用时不传 `--mmproj`）；运行日志写入程序同级 `logs/` 目录；停止 `llama serve` 运行时，程序会关闭由本次运行启动的 llama 后台服务并释放端口（优先 `llama service stop`，必要时按 PID 终止），启动前已存在的后台服务不会被关闭，多个运行共享同一服务时仅在最后一个运行退出后关闭。侧边栏「模型运行状态」面板实时展示运行状态、模型、引擎/模式、监听端口（或输出文件名）与日志路径，并可一键关闭对应运行；同一批次的多个任务会合并为一张模型任务卡，显示进度条与「已完成/总数」，卡片上的关闭按钮会停止整批任务，全部结束后卡片自动消失。
- **设置**：HF 镜像地址（默认 `https://hf-mirror.com`，留空使用官方 `https://huggingface.co`）、模型下载目录（默认 HF 默认缓存目录 `HF_HUB_CACHE`）、并发下载数量（默认 1，范围 1–8）、下载速度限制（默认不限，KB/s）、代理（协议、IP 地址、端口三项分开填写；支持 HTTP/HTTPS 与 SOCKS：`socks5`、`socks5h`、`socks4`、`socks4a`，IP 栏可填 `user:pass@host`）、HF Token（密文输入，可切换显示；用于 Hub API 与下载请求的 `Authorization: Bearer` 鉴权，留空时回退到环境变量 `HF_TOKEN` 或 HF CLI 已登录 token）、默认推理引擎与各引擎可执行文件路径（`llama` / `llama-tts`；`llama` 可执行文件用于 `llama serve`，路径可填可执行文件或所在目录，留空时依次在程序目录与 `PATH` 中查找）、主题（暗色 / 亮色）、显示语言（简体中文 / English）。设置保存到程序同目录的 `settings.json`。
- **使用文档**：侧边栏「使用文档」入口（`Ctrl+5`），以可展开的目录树组织内置文档；当前包含「程序使用文档」与「llama.cpp serve 模式 API 文档」，左侧目录按「文档 → 章节 → 小节」分级，右侧阅读区渲染标题、段落、列表、表格、引用、行内代码与代码块，支持目录跳转与文档内锚点，外部链接用系统浏览器打开；文档资源内置在程序中，随语言切换并支持 `zh_CN` / `en_US`，打包时一并收纳。
- **多语言**：语言文件位于程序同目录 `locale/`（`zh_CN.json`、`en_US.json`），首次运行从内置资源复制；切换语言即时刷新界面，支持手动重新加载语言文件。
- **GGUF 小工具**：纯 Python 解析 GGUF 文件头（无需 gguf 包），读取架构、量化类型（文件级 `general.file_type` 或由张量类型推断）、参数量（`general.size_label` 或按张量维度累加）、上下文长度等；远程文件通过 HTTP Range 只拉取文件头（先 256 KB，必要时 8 MB）；本地文件带缓存。

## 快速开始

要求 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)。

```powershell
uv sync                 # 安装运行依赖（含项目本身，可编辑安装）
uv run hf-model-manager # 启动应用（等价于 uv run python main.py）
uv run python -m hf_model_manager
```

首次运行会在程序目录（开发时为项目根目录）生成：

- `settings.json`：设置；
- `locale/zh_CN.json`、`locale/en_US.json`：语言文件；
- `downloads.json`：下载任务状态（重启后未完成任务保留为暂停，可继续）；
- `logs/`：模型运行日志（首次启动推理引擎时创建，文件名形如 `inference_YYYYmmdd_HHMMSS_<模型名>_<运行ID>.log`，包含启动头信息与引擎标准输出/错误）；
- 下载目录中每个模型下的 `.hf-model-manager.json`：模型清单与完成信息。

## 使用说明

- 程序内置「使用文档」页面（侧边栏书本图标），以目录树组织「程序使用文档」和「llama.cpp serve 模式 API 文档」，涵盖程序各页面操作、运行参数与 API 用法；Markdown 源文档位于 `docs/llama-cpp-serve-api.md`（仓库原文）与内置资源 `src/hf_model_manager/resources/docs/`。
- 浏览页按 `Ctrl+1`，下载页 `Ctrl+2`，本地模型 `Ctrl+3`，设置 `Ctrl+4`，使用文档 `Ctrl+5`。
- 浏览页筛选面板包含 API 支持的所有检索字段；顶部快捷筛选为 全部 / GGUF / transformers / safetensors。
- 设置页修改镜像、代理、HF Token、并发、限速、主题、语言后点「保存」立即生效（切换主题会重建窗口并保留当前位置与窗口大小）；修改下载目录后本地模型页会自动刷新。
- 运行模型：在本地模型卡片点「运行」，确认引擎可执行文件路径已配置并选择 GGUF 文件与参数；启动后侧边栏出现运行卡片，本地卡片显示「运行中」标记。点击侧边栏或卡片上的停止按钮均可关闭运行（先尝试终止进程，超时后强制结束）。模型异常退出会在本地卡片与侧边栏面板中提示，详情见 `logs/` 下对应日志。
- 语言文件可直接编辑后点设置页「重新加载语言文件」。

## 架构设计

```
src/hf_model_manager/
  app.py            应用入口：主题、设置、语言、Hub、下载管理器、主窗口装配
  paths.py          程序目录 / 语言目录 / 设置文件路径（Nuitka onefile 下基于 __compiled__.containing_dir）
  config.py         Settings 数据类、校验与 SettingsStore（原子写）
  i18n.py           Translator、语言发现、从内置资源补齐 locale 文件、语言切换信号
  docs.py           内置文档加载、标题/章节解析与轻量 Markdown→富文本渲染（无第三方 Markdown 依赖）
  core/
    hub.py          HubService：模型搜索、详情、README、resolve URL、代理/token、缓存与错误映射
    download.py     DownloadManager：任务队列、线程池、Range 断点续传、限速、进度快照与持久化
    gguf.py         GGUF 头部解析与量化/参数量推断（流式）
    local_models.py 本地模型扫描、清单校验、GGUF 缓存与删除
    inference/
      base.py       EngineAdapter 抽象、EngineMode、RunSpec、LaunchPlan 与引擎注册表
      llama_cpp.py  llama.cpp 适配器（llama serve / llama-tts 可执行文件解析、设备列表与命令构建）
      manager.py    InferenceManager：启动/停止子进程、端口分配、日志重定向、状态快照与事件
  ui/
    theme.py        颜色 token 与全局 QSS（跨平台字体栈）
    icons.py        QPainter 矢量图标与应用 Logo
    widgets/        自定义控件：开关、下拉框、进度条、Toast、详情弹层、确认/输入弹层等
    pages/          browse / downloads / local / docs / settings 页面与公共卡片网格、空状态等
    run_dialog.py   运行模型对话框（引擎/模式/模型文件/运行参数）
    run_panel.py    侧边栏模型运行状态面板
    main_window.py  侧边栏导航、页面栈、事件桥接、快捷键
    context.py      共享应用上下文与系统文件管理器/浏览器打开
  resources/locale/ 内置语言资源
  resources/docs/  内置使用文档（zh_CN / en_US，含 guide.md 与 llama-cpp-serve-api.md）
tests/              178 项 pytest 测试（config / gguf / local_models / hub / download / inference / 后台服务生命周期 / mmproj 匹配 / 设备列表与 --device / TTS 多行拆分 / 多任务进度聚合 / i18n / UI 主题切换、Toast 圆角、模态框自适应高度、推理界面、tooltip 与本地卡片操作折叠 / 使用文档解析与渲染）
scripts/build.py    Nuitka 单文件构建脚本
scripts/ui_preview.py 离屏界面截图脚本
main.py             Nuitka 与命令行入口
```

### 下载引擎（与原始技术提示的偏差）

`huggingface_hub` 2.8 的 `snapshot_download` 在内部使用进程唯一的临时文件，并在异常/取消时删除未完成的文件，**不支持真正的断点续传，也无法细粒度暂停/取消单个任务**。因此下载引擎改为自研：

- 只使用 SDK 的 `hf_hub_url` / `get_token` / `HF_HUB_CACHE` / 元数据接口，下载走 `requests` 流式请求；使用设置在 `settings.json` 中的 Token（留空回退 SDK 登录态），搜索、详情、README、GGUF Range 与文件下载请求都会携带；
- 每个文件写到 `<name>.incomplete`，使用 HTTP `Range` 续传，校验 `Content-Range`，服务器不支持 Range（返回 200）时从头重下；支持 `206`、`416`、`Content-Length` 变化、ETag 变化重下；
- 线程池并发（任务级线程 + 文件级 `FILE_WORKERS=8`），每个任务支持暂停（等待在途分块结束、保留 `.incomplete`）、继续、取消（清理 `.incomplete`）；
- 全局下载限速通过令牌桶式 `RateLimiter` 实现；并发上限由调度循环控制，可在运行中修改；
- 进度通过监听回调（`tick` 约 5 次/秒、`structure` 变化时）发给 Qt 桥接对象，由主线程更新 `QProgressBar`，不阻塞界面；
- 任务与进度持久化到 `downloads.json`，重启后从 `.incomplete` 恢复已下载字节数；
- 失败重试：网络/5xx/限流等可重试错误最多 3 次；401/403/404 等直接失败并提示。

### 推理引擎

- 适配器接口位于 `core/inference/base.py`：实现 `EngineAdapter.modes()`（模式列表）、`resolve_executable(settings, mode, app_dir)`（定位可执行文件）与 `prepare(spec, settings, app_dir)`（校验参数并返回 `LaunchPlan`，包含命令行、工作目录、监听地址/端口、日志路径），调用 `register_engine()` 注册后即出现在运行对话框与设置页，无需修改管理器或界面；
- `InferenceManager` 统一管理子进程：启动时创建日志文件并把引擎的 stdout/stderr 直接重定向到其中，记录 PID、命令行、引擎/模式、监听地址与端口；进程退出后状态转为 `completed`（退出码 0）、`failed`（非零退出，记录退出码）或 `stopped`（用户主动停止）；
- `llama serve` 模式使用设置中的 `llama` 可执行文件，默认以 `llama serve -m <模型> --host 127.0.0.1 --port <端口> -c <上下文> -ngl <层数>` 启动，端口会自动避开正在运行的实例；`llama-tts` 模式以 `llama-tts -m <模型> -p <提示词> --output <输出文件> -ngl <层数>` 运行，输出路径相对值按模型目录解析并自动创建父目录；通过 `llama` 同目录的 `llama-cli --list-devices` 解析可用设备（如 `CUDA0`、`CPU`）作为「设备（--device）」选项，选中后在模型/mmproj 参数之后追加 `--device <设备>`，未选择时不追加；线程数大于 0 时追加 `-t`，额外参数原样追加在末尾；开启多行拆分时，对话框先对全部任务做预校验再逐个启动；若后续任务启动失败，已启动的任务会被停止；同一批次的任务共享 `batch_id` 并记录序号与总数（日志中写入 `任务: i/N`），快照层按批次聚合进度供侧边栏与本地卡片展示；启动前通过 `llama service status` 探测后台路由：若由本次运行启动服务，停止或自然退出时调用 `llama service stop` 并复查状态，未停止则按 `service status` 报告的 PID 兜底终止；若复用启动前已有的服务则只停止本次客户端、保留服务；复用时自动对齐该服务的监听地址与端口，并从服务锁文件读取启动时的原始 `--host`，避免 `llama service status` 将 `127.0.0.1` 显示为 `localhost` 导致后续模型改用别名；多运行共享同一服务时仅在最后一个关联运行退出后停止；旧版无 `service` 子命令时自动回退为终止整个进程树（Windows 使用 `taskkill /T /F`，POSIX 终止进程组）；
- 多模态模型需要 mmproj 时，运行对话框会列出模型文件同目录下所有名称包含 `mmproj` 的 `.gguf` 文件，并按与主模型文件名的词元重合度排序预选最佳匹配（例如 `Qwen2.5-VL-7B` 优先匹配 `mmproj-Qwen2.5-VL-7B-F16.gguf`）；`RunSpec.mmproj_path` 非空时适配器校验文件存在，并在 `-m <模型>` 之后追加 `--mmproj <绝对路径>`（相对路径按模型目录解析），server 与 tts 两种模式均适用；未选择或路径为空白时不追加该参数；
- 程序退出或关闭主窗口时会停止全部运行中的模型并等待子进程结束。

### 线程模型

- `DownloadManager` 内部有调度线程、监控线程（采样速度、发 tick、写状态）和任务线程；
- Qt 侧通过 `ManagerBridge(QObject)` 信号把事件转发到主线程，各页面在 `on_manager_event` 中刷新；
- 界面线程只做 UI 更新，所有网络请求在后台线程（浏览搜索、详情、README、GGUF 远程头）或 `QThreadPool`（本地扫描、删除）中执行。

## 测试

```powershell
uv run pytest -q
```

共 178 项测试，使用本地 `ThreadingHTTPServer` 模拟文件服务器与 Hub，不依赖外网；推理测试使用可控的假子进程验证启动、停止、日志与失败状态，并覆盖 `llama serve` 子命令与 `llama` 可执行文件解析、设置项标签、`llama service status/stop` 解析与探测、共享服务复用原始 host（不采用 localhost 显示别名）、停止超时按 PID 兜底、共享服务仅由最后退出运行清理、已有服务不关闭、自然退出清理、Windows `taskkill /T /F` 进程树终止、`llama-cli --list-devices` 输出解析/调用与失败提示、`--device` 按需透传，mmproj 文件识别、自动匹配排序与 `--mmproj` 参数构建，`llama-tts` 多行拆分的空白归一化、输出编号命名、五行输入高度与多任务启动，以及批次元数据、进度聚合与整批停止；UI 测试在 offscreen 平台下运行，并覆盖 Toast 圆角矩形、运行模型对话框在模式切换、错误提示显隐后的高度自适应，以及设备下拉框的选项填充、默认不选择和选择后启动参数；本地卡片测试覆盖操作折叠菜单、悬停移入菜单保持与离开关闭、双主题弹层着色与 `ActionMenu` 显式边框，以及两列/单列响应式宽度和防裁剪；运行对话框测试覆盖参数卡片 400px 高度上限、内容超高时内部滚动、llama serve 与 llama-tts 切换后的高度收缩复位。

## 构建单文件

Nuitka 不能交叉编译，需要在每个目标系统上分别构建（Windows / Linux / macOS）。

```powershell
uv run python scripts/build.py            # 当前平台
uv run python scripts/build.py --clean    # 清理 Nuitka 缓存后重建
uv run python scripts/build.py --debug    # Windows 保留控制台窗口便于排查
```

产物位于 `dist/`：

- Windows：`dist/hf-model-manager-windows-x64.exe`（无控制台窗口，带应用图标，附带版本信息）
- Linux：`dist/hf-model-manager-linux-x64`
- macOS：`dist/hf-model-manager-macos-x64`

说明：

- 脚本根据当前系统自动附加 Nuitka 参数：`--onefile`、`--enable-plugin=pyside6`、`--include-module=socks`（PySocks）、打包语言资源到 `hf_model_manager/resources/locale` 与 `locale`、打包使用文档到 `hf_model_manager/resources/docs` 与 `docs`、Windows 下生成并嵌入 `.ico`、设置版本/产品信息；
  传入 `--onefile-no-compression` 时追加 Nuitka 的 `--onefile-no-compression`，跳过 onefile 载荷的 zstd 压缩（产物更大，但可避免构建时 zstd 内存分配失败）；
- Windows 上脚本会优先查找本机 MSYS2 的 gcc/g++（`ucrt64` / `mingw64`，常见路径或 `MSYS2_ROOT` 环境变量），通过 `CC`/`CXX` 与 `--experimental=force-accept-windows-gcc` 交给 Nuitka 使用，无需下载工具链；找不到时回退到 MSVC（需 Windows SDK），再回退到 Nuitka 自动下载的 MinGW-w64（需能访问 GitHub，网络受限时可先设置 `HTTP_PROXY` / `HTTPS_PROXY`）。设置 `HF_MM_NO_LOCAL_GCC=1` 可跳过本机 gcc 检测；
- Linux 首次构建 Nuitka 会自动下载 `patchelf` 等工具（`--assume-yes-for-downloads`），系统需有 C 编译器；macOS 需 Xcode Command Line Tools；
- 单文件运行时 `settings.json`、`locale/`、`downloads.json` 都落在可执行文件所在目录（由 `paths.app_dir()` 基于 Nuitka 的 `__compiled__.containing_dir` 解析，而非临时解压目录）；
- macOS 单文件为命令行可执行文件，首次运行如被 Gatekeeper 拦截需在「系统设置 → 隐私与安全性」中允许。

### 构建优化方案

#### 1. 关闭 onefile 压缩：`--onefile-no-compression`

Nuitka 的 `--onefile` 在打包阶段会用 zstd 压缩载荷。载荷较大或可用内存不足时，可能出现：

```
zstandard.backend_c.ZstdError: zstd compress error: Allocation error : not enough memory
```

传入 `--onefile-no-compression` 后，脚本会追加 Nuitka 的同名参数，跳过 zstd 压缩：

```powershell
uv run python scripts/build.py --onefile-no-compression
```

- 优点：完全绕过 zstd，避免压缩阶段内存不足；首次启动无需解压载荷，启动更快。
- 代价：生成的可执行文件会明显变大（具体大小取决于打包的依赖与资源）。
- 不影响 `scripts/package.py`：发布时仍会把可执行文件与 `locale/` 打成 zip 压缩上传。
- 不传该参数时保持默认压缩流程，产物更小。

#### 2. 限制并行编译：`--jobs`

`--jobs` 控制 Nuitka 并行执行的 C 编译任务数，默认等于当前机器的 CPU 核数。并行编译 PySide6 等依赖时内存占用较高，可能导致构建阶段内存紧张甚至 zstd 压缩失败。内存较小的机器建议降低并行度：

```powershell
uv run python scripts/build.py --jobs 2
uv run python scripts/build.py --jobs 4
```

#### 3. 组合使用

构建时遇到内存分配失败，可直接组合两个参数并清理缓存重建：

```powershell
uv run python scripts/build.py --onefile-no-compression --jobs 2 --clean
```

如果仍失败，可关闭其他高内存程序、确认使用 64 位 Python、适当增大系统页面文件，或升级 Nuitka / zstandard 后重试。

### CI 多平台矩阵

`.github/workflows/build.yml` 在推送 `v*` 标签时触发（也可在 Actions 页面手动触发）：

- 矩阵在 `windows-latest`（windows-x64）、`ubuntu-22.04`（linux-x64）、`macos-15-intel`（macos-x64）上依次执行 `uv sync --dev` → `uv run pytest -q` → `uv run python scripts/build.py` → `uv run python scripts/package.py`；Linux 任务会先安装 Qt 运行库（`libegl1`、`libgl1`、`libxkbcommon0` 等）供界面测试使用；
- 每个平台把可执行文件与 `locale/zh_CN.json`、`locale/en_US.json` 打包为 `dist/hf-model-manager-<platform>-<arch>.zip`（压缩包根目录为程序，`locale/` 为语言文件），作为 artifact 上传；
- 全部平台构建成功后，`release` 任务汇总三个 zip 发布到该标签对应的 GitHub Release（`softprops/action-gh-release`，自动生成 release notes）。

本地打包单个平台可运行：

```bash
uv run python scripts/build.py
uv run python scripts/package.py
```

发布示例：

```bash
git tag v0.1.0
git push origin v0.1.0
```

## 已知限制

- 代理支持 HTTP(S) 与 SOCKS（通过 PySocks，Nuitka 已包含 `socks` 模块）；设置中的 HF Token 以明文保存在 `settings.json`，请勿共享该文件；
- 浏览搜索在 `hf-mirror.com` 等镜像上依赖镜像对 `/api/models` 的实现，若镜像不支持某些参数可能返回空结果；
- 远程仓库的 `.gguf` 元数据解析只读取文件头；个别 GGUF 超大元数据（如巨大分词表）在 8 MB 内无法拿到全部字段时会显示未知并给出提示，本地文件不受此限制；
- `gated`（需授权）模型下载会返回 401/403 并在下载页显示鉴权错误，需先在 Hugging Face 网站接受协议，并在设置页填写 HF Token（留空时读取环境变量 `HF_TOKEN` 或 `huggingface_hub` 的登录状态）。
- 推理引擎可执行文件需自行准备（如 llama.cpp 官方发布的 `llama`（通过 `llama serve` 启动服务）/ `llama-tts`），程序不随包分发；不同版本 llama.cpp 的参数可能有差异，可在运行对话框的「额外参数」中补充。
- 运行中/停止中删除本地模型可能造成引擎读取失败，建议先在侧边栏关闭对应运行再删除模型。