# HF Model Manager

现代风格的 Hugging Face 模型下载管理桌面应用：浏览/搜索模型、查看详情、断点续传下载、管理本地模型，并支持 Nuitka 单文件分发。

界面基于 PySide6 自绘（无外部图片资源），内置暗色与亮色现代主题（可在设置中切换），包含淡入、悬停高亮、进度动画、Toast 提示与弹出层详情。

## 功能

- **模型浏览**：调用 Hugging Face `/api/models` 的全部搜索字段——关键词 `search`、作者 `author`、任务 `pipeline_tag`、库 `library`、语言 `language`、标签 `filter`、参数量 `num_parameters`、训练数据集 `trained_dataset`、应用 `apps`、`gated`、`inference`、排序 `sort/direction`；卡片网格展示作者、点赞、下载量、更新时间、标签与 GGUF 标记；点击卡片弹出详情层（模型卡摘要、文件列表及大小、GGUF 文件元数据）；本地下载目录命中的模型标记「已下载」，正在下载的标记「下载中」。
- **下载管理**：查看所有下载任务、实时进度条、速度、ETA、当前文件与文件计数；支持暂停 / 继续 / 取消 / 重试 / 删除 / 清除已完成；断点续传；并发上限与限速在设置中调整后即时生效。
- **本地模型管理**：扫描下载目录中的模型，展示大小、完成时间、文件完整性（缺失 / 大小不符标记）、GGUF 量化类型与参数量；可打开目录、复制路径、查看详情、删除模型。
- **设置**：HF 镜像地址（默认 `https://hf-mirror.com`，留空使用官方 `https://huggingface.co`）、模型下载目录（默认 HF 默认缓存目录 `HF_HUB_CACHE`）、并发下载数量（默认 1，范围 1–8）、下载速度限制（默认不限，KB/s）、代理（协议、IP 地址、端口三项分开填写；支持 HTTP/HTTPS 与 SOCKS：`socks5`、`socks5h`、`socks4`、`socks4a`，IP 栏可填 `user:pass@host`）、HF Token（密文输入，可切换显示；用于 Hub API 与下载请求的 `Authorization: Bearer` 鉴权，留空时回退到环境变量 `HF_TOKEN` 或 HF CLI 已登录 token）、主题（暗色 / 亮色）、显示语言（简体中文 / English）。设置保存到程序同目录的 `settings.json`。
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
- 下载目录中每个模型下的 `.hf-model-manager.json`：模型清单与完成信息。

## 使用说明

- 浏览页按 `Ctrl+1`，下载页 `Ctrl+2`，本地模型 `Ctrl+3`，设置 `Ctrl+4`。
- 浏览页筛选面板包含 API 支持的所有检索字段；顶部快捷筛选为 全部 / GGUF / transformers / safetensors。
- 设置页修改镜像、代理、HF Token、并发、限速、主题、语言后点「保存」立即生效（切换主题会重建窗口并保留当前位置与窗口大小）；修改下载目录后本地模型页会自动刷新。
- 语言文件可直接编辑后点设置页「重新加载语言文件」。

## 架构设计

```
src/hf_model_manager/
  app.py            应用入口：主题、设置、语言、Hub、下载管理器、主窗口装配
  paths.py          程序目录 / 语言目录 / 设置文件路径（Nuitka onefile 下基于 __compiled__.containing_dir）
  config.py         Settings 数据类、校验与 SettingsStore（原子写）
  i18n.py           Translator、语言发现、从内置资源补齐 locale 文件、语言切换信号
  core/
    hub.py          HubService：模型搜索、详情、README、resolve URL、代理/token、缓存与错误映射
    download.py     DownloadManager：任务队列、线程池、Range 断点续传、限速、进度快照与持久化
    gguf.py         GGUF 头部解析与量化/参数量推断（流式）
    local_models.py 本地模型扫描、清单校验、GGUF 缓存与删除
  ui/
    theme.py        颜色 token 与全局 QSS（跨平台字体栈）
    icons.py        QPainter 矢量图标与应用 Logo
    widgets/        自定义控件：开关、下拉框、进度条、Toast、详情弹层、确认/输入弹层等
    pages/          browse / downloads / local / settings 四个页面与公共卡片网格、空状态等
    main_window.py  侧边栏导航、页面栈、事件桥接、快捷键
    context.py      共享应用上下文与系统文件管理器/浏览器打开
  resources/locale/ 内置语言资源
tests/              84 项 pytest 测试（config / gguf / local_models / hub / download / i18n / UI 主题切换）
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

### 线程模型

- `DownloadManager` 内部有调度线程、监控线程（采样速度、发 tick、写状态）和任务线程；
- Qt 侧通过 `ManagerBridge(QObject)` 信号把事件转发到主线程，各页面在 `on_manager_event` 中刷新；
- 界面线程只做 UI 更新，所有网络请求在后台线程（浏览搜索、详情、README、GGUF 远程头）或 `QThreadPool`（本地扫描、删除）中执行。

## 测试

```powershell
uv run pytest -q
```

共 84 项测试，使用本地 `ThreadingHTTPServer` 模拟文件服务器与 Hub，不依赖外网；UI 测试在 offscreen 平台下运行。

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

- 脚本根据当前系统自动附加 Nuitka 参数：`--onefile`、`--enable-plugin=pyside6`、`--include-module=socks`（PySocks）、打包语言资源到 `hf_model_manager/resources/locale` 与 `locale`、Windows 下生成并嵌入 `.ico`、设置版本/产品信息；
- Windows 上脚本会优先查找本机 MSYS2 的 gcc/g++（`ucrt64` / `mingw64`，常见路径或 `MSYS2_ROOT` 环境变量），通过 `CC`/`CXX` 与 `--experimental=force-accept-windows-gcc` 交给 Nuitka 使用，无需下载工具链；找不到时回退到 MSVC（需 Windows SDK），再回退到 Nuitka 自动下载的 MinGW-w64（需能访问 GitHub，网络受限时可先设置 `HTTP_PROXY` / `HTTPS_PROXY`）。设置 `HF_MM_NO_LOCAL_GCC=1` 可跳过本机 gcc 检测；
- Linux 首次构建 Nuitka 会自动下载 `patchelf` 等工具（`--assume-yes-for-downloads`），系统需有 C 编译器；macOS 需 Xcode Command Line Tools；
- 单文件运行时 `settings.json`、`locale/`、`downloads.json` 都落在可执行文件所在目录（由 `paths.app_dir()` 基于 Nuitka 的 `__compiled__.containing_dir` 解析，而非临时解压目录）；
- macOS 单文件为命令行可执行文件，首次运行如被 Gatekeeper 拦截需在「系统设置 → 隐私与安全性」中允许。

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
