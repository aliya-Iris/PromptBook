# 喵鲸魔导书（PromptBook）

本地 AI 绘画提示词与例图预览管理桌面软件（Windows 原生窗口，基于 `PySide6 + SQLite3 + Pillow`）。

> 面向按服装大类归档 AI 绘画提示词与对应例图的使用场景：本地保存轻量预览图避免裂图，同时记录原图路径与原文件名，方便在修改工作流后随时找回内嵌 ComfyUI 元数据的原图。

---

## 核心功能（v1）

1. **三级页面结构**
   - **主目录页**：按服装大类归档，显示每类下的次目录条目数量。
   - **次目录页**：每条记录对应 1 段提示词 + 1 张例图，支持右上角切换**卡片网格 / 横向列表**并持久化记住视图模式。
   - **提示词详情页**：左右分栏（约 `42% : 58%`），左侧高清预览图 + 原文件名与原路径展示，右侧一整块纯记事本提示词编辑框。
2. **防裂图预览策略**
   - 通过「选择图片」导入（支持 `png / jpg / jpeg / webp / bmp`），自动校正 EXIF 方向并将透明通道铺浅灰白底转 RGB，等比缩放至最长边 `<= 1600px` 后存为 `data/previews/<uuid>.jpg`（JPEG `quality=88`）。
   - 界面内所有缩略图、详情大图、全屏放大图**一律只读本地预览图**，原图移走也不会裂图；数据库单独记录 `original_path` 与 `original_filename`。
   - 点击详情页大图可弹出全屏看图窗，支持滚轮以光标为中心缩放、拖拽平移、双击重置与 `Esc` 关闭。
3. **高效整理与全局搜索**
   - 主目录与次目录均支持**置顶 / 取消置顶**与**跟手鼠标拖动排序**（列表锁定 X 轴、不跨置顶/普通分区、`Esc` 或失焦自动回退）。
   - 新建条目默认不置顶、追加至末尾；次目录支持「搬家」到其他主目录，删除主目录时若含子项提供连同删除或迁移选项。
   - 顶部固定全局搜索框：不区分大小写模糊匹配**主目录名、次目录名、原文件名**三个字段（刻意不搜提示词正文）。
4. **防手滑保护与双主题**
   - 详情页手动保存（支持 `Ctrl+S`），修改后显示 `● 未保存` 标识，离开或关闭窗口时弹窗拦截；提供「编辑信息」「换图」「搬家」「一键复制」功能。
   - 内置深色「护眼低眩光炭灰风」（默认）与浅色两套主题并持久化记忆，同时记住上次窗口尺寸与最大化状态。

## v1 范围红线（刻意不做）

- 不做拖入图片上传、不做 `Ctrl+V` 剪贴板粘贴图片
- 不拆场景/色系等多输入框表单（次目录标题为单条自由文本）
- 不做提示词正文全文搜索
- 不做本地回收站（删除确认后直接硬删并清理对应预览图）
- 不动态读取原图路径渲染详情页大图、不做 ComfyUI JSON 解析
- 不做克隆/复制条目、最近编辑列表及内置压缩备份功能

> 完整架构设计、五阶段施工与岔路口拍板记录、图标设定及未来可选迭代方向，详见 [PROJECT_ARCHIVE.md](./PROJECT_ARCHIVE.md)。

---

## 技术栈与项目结构

- **运行环境**：Windows + Python 3.10+
- **主要依赖**：`PySide6`、`Pillow`、`PyInstaller`（见 `requirements.txt`）

```text
PromptBook/
├── main.py                # 入口、Windows AppUserModelID、图标与主窗口启动
├── database.py            # SQLite 三表建表、CRUD、置顶排序与搬家逻辑
├── image_utils.py         # Pillow 预览图预处理与安全清理
├── requirements.txt       # 运行与打包依赖
├── run.bat                # 源码态一键启动脚本
├── build.bat              # PyInstaller 一键打包脚本（保留 dist/PromptBook/data）
├── 打包与备份说明.md        # 打包与日常数据备份指南
├── PROJECT_ARCHIVE.md     # 完整项目档案与历史拍板规范
├── assets/                # 应用图标资源（icon.png / app.ico）
├── tools/                 # 图标生成脚本（build_app_icon.py）
├── ui/                    # PySide6 界面视图、弹窗、拖动排序与主题样式
├── tests/                 # 自动化单元测试与界面快照脚本
└── data/                  # 运行时自动创建（本地私有数据，已被 .gitignore 忽略）
    ├── prompts.db         # SQLite 数据库
    └── previews/          # 本地 JPEG 预览图
```

---

## 本地运行与打包

### 1. 安装依赖并运行（源码态）

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
run.bat
```

### 2. 一键打包独立桌面版

直接运行根目录下的 `build.bat`，会在 `dist\PromptBook\` 下生成 `PromptBook.exe`（`--onedir --noconsole` 模式）。脚本会自动保护已有的 `dist\PromptBook\data\` 目录，仅更新程序与运行时文件。

### 3. 日常备份与升级

- **日常备份**：只需完整复制程序同级目录下的 `data/` 文件夹（包含 `prompts.db` 和 `previews/`）。
- **重打包升级**：先备份 `dist/PromptBook/data/`，更新程序后确保 `data/` 原样位于 `PromptBook.exe` 同级目录即可。
