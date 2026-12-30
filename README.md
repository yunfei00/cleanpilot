# CleanPilot - Windows 磁盘清理助手

## 当前桌面版

打开 CleanPilot，选择磁盘或文件夹后点击「开始扫描」。结果按同级项目的大小降序显示，选中项目可在右侧查看说明。「可清理项」按已知缓存和临时目录汇总，可直接点击「清空」或展开查看明细。「全部项目」也支持手动选择普通文件和子文件夹。点击行上的「删除」，或勾选多项后点击底部「移到回收站」，会直接将项目移到 Windows 回收站，结果显示在底部。系统目录、用户根目录和受保护的应用根目录不可直接清理。

- 安装 [WinDirStat 2.5 或更高版本](https://github.com/windirstat/windirstat/releases) 后可使用其扫描和报告导出功能。在「设置 → 扫描」中可以指定便携版 `WinDirStat.exe`。WinDirStat 的权限、加速设置与筛选条件会影响结果。不可用时，CleanPilot 使用本地扫描并按文件大小排序；右侧详情区会区分磁盘占用和文件大小。
- 在「全部项目」中，用户临时目录的「清空」按钮会将本次扫描中可移动的内容批量移到回收站，保留目录本身。占用中、受保护或已变化的项目会跳过，可在底部查看结果。
- 等待 Windows 准备或移动文件时，底部会显示当前批次已等待多久。大目录可能需要较长的准备时间，等待期间可以点击「停止清理」。
- 「大文件」只显示单个文件，按文件大小降序排列，可筛选大于 100 MB 的文件。可清理的行支持勾选、Shift 多选和直接移到回收站。
- AI 默认关闭。通过「设置 → 模型」选择 Ollama 或 OpenAI 兼容接口，填写服务地址、选择模型并保存。Ollama 可连接本机或局域网服务，例如 `http://192.168.1.10:11434`。兼容接口的地址应包含服务要求的 API 前缀（例如 `/v1`）。点击「AI 解释」会直接发送当前项目的摘要；本机 Ollama 使用原路径，其他模型使用自动遮盖盘符、用户名和文件名的路径。API Key 保存在 Windows 凭据管理器。
- 下载发布包后解压运行 `CleanPilot.exe`。从源码启动可使用 `python -m cleanpilot`。

以下是旧版规则清理和迁移功能的说明，供查看历史实现。

CleanPilot 是一个面向 Windows 的安全磁盘清理桌面工具。它采用“规则驱动清理”：每个清理目录都有名称、分类、路径、风险等级、描述、影响和建议说明。用户必须先扫描预览，再执行清理。

当前版本 V0.2 支持将文件或目录移至回收站，也支持在用户明确选择后永久删除自定义目录。不清理注册表，不做 Windows Update 深度清理，不删除浏览器 Cookies、History、Login Data，也不会清理 `node_modules` 或用户主目录整体。

## 功能

- PySide6 桌面主窗口
- 首页概览、清理规则、扫描结果、自定义规则、缓存迁移、清理历史六个页面
- YAML 内置规则和自定义规则加载
- 自定义清理规则新增、编辑、删除、启用、禁用
- 自定义规则保存到 `%LOCALAPPDATA%\CleanPilot\config\user_rules.yaml`，下次启动自动加载
- 内置 Python 项目缓存模板
- 清理规则支持搜索、分类筛选和风险等级筛选
- 首页显示扫描进度百分比，并支持取消扫描
- 扫描结果支持搜索、按规则/风险/状态过滤
- 扫描结果文件明细可导出 CSV
- 支持按规则删除扫描后产生的空子目录
- 缓存迁移：将常用开发缓存迁移到其他磁盘，支持环境变量、命令配置、Windows Junction 和仅检测策略
- pydantic 配置校验
- 扫描前安全路径检查
- 支持环境变量路径、递归、文件/目录模式、排除模式、按修改时间过滤
- 扫描和清理均使用 QThread，避免阻塞 UI
- 清理结果保存到 SQLite
- 风险等级颜色提示

## 安装

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

如需运行测试，安装开发依赖：

```powershell
pip install -r requirements-dev.txt
```

## 启动

```powershell
python -m cleanpilot
```

也可以直接运行：

```powershell
python src/cleanpilot/app.py
```

## 测试

```powershell
python -m pytest
```

## 自定义规则

左侧进入“自定义规则”页面后，可以新增、编辑、删除、刷新和保存自定义规则。自定义规则会保存到用户数据目录：

```text
%LOCALAPPDATA%\CleanPilot\config\user_rules.yaml
```

示例配置：

```yaml
rules:
  - id: custom_example
    name: 我的项目缓存
    category: 开发缓存
    enabled: true
    risk_level: low
    paths:
      - "D:\\code_2026"
    recursive: true
    patterns:
      - "__pycache__"
      - ".pytest_cache"
      - "build"
      - "dist"
    exclude_patterns:
      - "*.lock"
    older_than_days: 0
    delete_empty_dirs: true
    delete_target: contents
    delete_mode: recycle_bin
    require_admin: false
    description: "清理项目缓存。"
    impact: "不会影响源码。"
    recommendation: "建议扫描确认后再清理。"
    source: user
    updated_at: "2026-05-03 15:30:12"
```

自定义规则 ID 会自动生成，格式类似：

```text
custom_20260503_153012_a8f2
```

## Python 项目缓存模板

“自定义规则”页面提供“添加 Python 项目缓存模板”按钮，会创建一条面向 Python 开发目录的规则，默认路径为：

```text
D:\code_2026
```

如果该路径当前不存在，规则仍可以保存；扫描时不存在的路径会自动跳过。你可以后续编辑为自己的项目根目录。

模板默认匹配：

- `__pycache__`
- `.pytest_cache`
- `.mypy_cache`
- `.ruff_cache`
- `build`
- `dist`
- `*.egg-info`

## 删除目标和删除方式

自定义规则可以选择删除目标和删除方式：

- `delete_target: contents`：删除目录内容，保留规则路径本身。自定义文件夹规则会删除根目录下一级子项，避免逐个处理大量深层小文件。
- `delete_target: directory`：删除整个目录，包括规则路径本身。
- `delete_mode: recycle_bin`：移至回收站。
- `delete_mode: permanent`：永久删除，不进入回收站。

例如要删除旧的 Gradle 缓存目录本身：

```yaml
delete_target: directory
delete_mode: permanent
paths:
  - C:\Users\yunfei\.gradle
```

目录级删除会按目录输出摘要日志，不会为每个小文件刷日志。Junction 或符号链接目录会被识别为链接目录；删除整个目录时只删除链接本身，不递归删除链接指向的目标目录。

## 安全说明

CleanPilot 禁止直接清理以下危险根路径：

- `C:\`
- `C:\Windows`
- `C:\Windows\System32`
- `C:\Program Files`
- `C:\Program Files (x86)`
- `C:\Users`
- `%USERPROFILE%`
- `%APPDATA%`
- `%LOCALAPPDATA%`
- 当前用户主目录，例如 `C:\Users\yunfei`
- 当前程序所在目录
- 任意磁盘根目录，例如 `D:\`

允许清理这些路径下的明确缓存子目录，例如：

- `%LOCALAPPDATA%\pip\Cache`
- `%APPDATA%\Code\Cache`
- `D:\code_2026\some_project\build`

新增和编辑自定义规则时，CleanPilot 会检查每个路径。危险路径会被拒绝；当前不存在的路径会弹窗提醒，用户确认后可以保存。

## 缓存迁移

缓存迁移用于把经常使用、但长期占用 C 盘空间的缓存目录放到其他磁盘。当前实现按规则选择不同策略：pip、Gradle 等使用用户环境变量，VS Code / Cursor 缓存目录使用 Windows Junction，Chrome / Edge 默认仅检测占用、不执行迁移。npm cache 建议手动配置；旧 npm-cache 目录可作为普通自定义目录清理。

示例：

```text
源路径：
%LOCALAPPDATA%\pip\Cache

目标路径：
D:\CleanPilotCache\pip\Cache
```

以 Junction 策略为例，创建目录联接后：

```text
软件仍访问：
C:\Users\xxx\AppData\Local\pip\Cache

实际存储：
D:\CleanPilotCache\pip\Cache
```

### 迁移策略

- 环境变量：复制现有缓存到目标盘，并设置用户环境变量，例如 `PIP_CACHE_DIR`、`GRADLE_USER_HOME`。迁移后需要重新打开终端或相关软件。
- Junction：复制缓存到目标盘，将原目录移动为备份，然后在原路径创建 Windows 目录联接。
- 仅检测：只统计占用和风险提示，不允许执行迁移。

Junction 是 Windows 的目录联接。它不是普通快捷方式，也不是简单复制文件；对软件来说，原目录仍然存在，但目录内容会被重定向到目标磁盘。CleanPilot 在 Junction 策略中使用：

```powershell
mklink /J "原缓存目录" "目标缓存目录"
```

### 和清理的区别

- 清理规则：删除不用的缓存，释放空间。
- 缓存迁移：把仍然需要使用的缓存改到其他磁盘，保留功能，并按规则使用环境变量、命令配置或 Junction 让软件继续访问缓存。

迁移规则不会混入清理规则列表。扫描清理时如果检测到 Junction，会跳过该目录，避免误删迁移后的目标缓存。

### 内置迁移规则

- pip 缓存迁移
- Gradle 缓存迁移
- VS Code Cache 迁移
- VS Code CachedData 迁移
- Cursor Cache 迁移
- Cursor CachedData 迁移
- Chrome Cache 检测
- Edge Cache 检测

### 迁移前注意

迁移前请关闭相关软件，例如 VS Code、Cursor、终端、正在运行的包管理器等。Chrome 和 Edge 规则默认只用于检测 `Cache` 子目录占用，不迁移账号、收藏夹、历史记录或整个 `User Data`。

### 恢复

“缓存迁移”页面提供恢复操作。环境变量策略会恢复旧环境变量；Junction 策略会删除原路径 Junction，并从备份目录还原。恢复前同样需要关闭相关软件。

为避免误删，迁移不会默认清空原缓存目录或删除 Junction 备份。确认新缓存路径工作正常后，可以按清理规则清理旧缓存；Junction 规则也可以在页面中手动删除备份以释放空间。

### 风险提示

缓存迁移比普通清理更谨慎。CleanPilot 会禁止系统目录、Program Files、用户主目录、AppData/LocalAppData 整体目录、磁盘根目录等危险路径；目标路径不能等于源路径，也不能互相嵌套。目标仍在 C 盘时会提示无法达到释放 C 盘空间的目的。
