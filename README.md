# CleanPilot - Windows 磁盘清理助手

CleanPilot 是一个面向 Windows 的安全磁盘清理桌面工具。它采用“规则驱动清理”：每个清理目录都有名称、分类、路径、风险等级、描述、影响和建议说明。用户必须先扫描预览，再执行清理。

当前版本 V0.2 只支持通过 `send2trash` 删除到回收站，不做永久删除，不清理注册表，不做 Windows Update 深度清理，不删除浏览器 Cookies、History、Login Data，也不会清理 `node_modules` 或用户主目录整体。

## 功能

- PySide6 桌面主窗口
- 首页概览、清理规则、扫描结果、自定义规则、清理历史五个页面
- YAML 内置规则和自定义规则加载
- 自定义清理规则新增、编辑、删除、启用、禁用
- 自定义规则保存到 `config/user_rules.yaml`，下次启动自动加载
- 内置 Python 项目缓存模板
- 清理规则支持搜索、分类筛选和风险等级筛选
- 首页显示扫描进度百分比，并支持取消扫描
- 扫描结果支持搜索、按规则/风险/状态过滤
- 扫描结果文件明细可导出 CSV
- 支持按规则删除扫描后产生的空子目录
- 缓存迁移：将常用缓存目录迁移到其他磁盘，并在原路径创建 Windows Junction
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

左侧进入“自定义规则”页面后，可以新增、编辑、删除、刷新和保存自定义规则。自定义规则会保存到：

```text
config/user_rules.yaml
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

允许清理这些路径下的明确缓存子目录，例如：

- `%LOCALAPPDATA%\pip\Cache`
- `%APPDATA%\Code\Cache`
- `D:\code_2026\some_project\build`

新增和编辑自定义规则时，CleanPilot 会检查每个路径。危险路径会被拒绝；当前不存在的路径会弹窗提醒，用户确认后可以保存。

## 缓存迁移

缓存迁移用于把经常使用、但长期占用 C 盘空间的缓存目录移动到其他磁盘，并在原路径创建 Windows Junction 目录联接。软件仍然访问原路径，实际文件则存储在新磁盘。

示例：

```text
源路径：
%LOCALAPPDATA%\pip\Cache

目标路径：
D:\CleanPilotCache\pip\Cache
```

创建 Junction 后：

```text
软件仍访问：
C:\Users\xxx\AppData\Local\pip\Cache

实际存储：
D:\CleanPilotCache\pip\Cache
```

### Junction 是什么

Junction 是 Windows 的目录联接。它不是普通快捷方式，也不是简单复制文件；对软件来说，原目录仍然存在，但目录内容会被重定向到目标磁盘。

CleanPilot 第一版缓存迁移使用：

```powershell
mklink /J "原缓存目录" "目标缓存目录"
```

### 和清理的区别

- 清理规则：删除不用的缓存，释放空间。
- 缓存迁移：移动仍然需要使用的缓存，保留功能，并通过 Junction 让软件继续访问原路径。

迁移规则不会混入清理规则列表。扫描清理时如果检测到 Junction，会跳过该目录，避免误删迁移后的目标缓存。

### 内置迁移规则

- pip 缓存迁移
- npm 缓存迁移
- VS Code Cache 迁移
- VS Code CachedData 迁移
- Cursor Cache 迁移
- Cursor CachedData 迁移
- Chrome Cache 迁移
- Edge Cache 迁移

### 迁移前注意

迁移前请关闭相关软件，例如浏览器、VS Code、Cursor、终端、正在运行的包管理器等。Chrome 和 Edge 规则只迁移 `Cache` 子目录，不迁移账号、收藏夹、历史记录或整个 `User Data`。

### 恢复

“缓存迁移”页面提供恢复操作：删除原路径 Junction，并将目标目录移回原路径。恢复前同样需要关闭相关软件。

### 风险提示

缓存迁移比普通清理更谨慎。CleanPilot 会禁止系统目录、Program Files、用户主目录、AppData/LocalAppData 整体目录、磁盘根目录等危险路径；目标路径不能等于源路径，也不能互相嵌套。目标仍在 C 盘时会提示无法达到释放 C 盘空间的目的。

## 打包发布建议（Windows）

不要只分发一个裸 `exe`。推荐发布一个包含 `exe + 配置文件 + 规则文件 + 样式文件` 的压缩包（zip）。

### 1）安装打包工具

```powershell
pip install pyinstaller
```

### 2）执行打包

```powershell
pyinstaller --noconfirm --windowed --name CleanPilot ^
  --add-data "config;config" ^
  --add-data "src/cleanpilot/resources;src/cleanpilot/resources" ^
  src/cleanpilot/app.py
```

### 3）发布目录（建议）

将 `dist/CleanPilot/` 整个目录打成 zip 后再分发，例如：

```text
dist/CleanPilot/
  CleanPilot.exe
  _internal/...
  config/
    app_config.yaml
    builtin_rules.yaml
    migration_rules.yaml
    user_rules.yaml
  src/cleanpilot/resources/
    app.qss
```

这样最终用户解压后即可直接运行，且样式与配置与开发环境保持一致。
