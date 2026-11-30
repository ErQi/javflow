# JavFlow

把 [JavSP](https://github.com/Yuukiy/JavSP)（影片刮削整理）与
[Gfriends Inputer](https://github.com/gfriends/gfriends-inputer)（演员头像下载导入）
串成一条**无人值守流水线**：

> 启动即执行 → 先盘点本地影片文件并刮削整理 → 刷新媒体库 → 再盘点本地头像并补全 → 输出汇总后自动退出。

全程不需要任何确认、不等待按键。双击 `javflow.exe` 或 `启动.bat` 即可，窗口在结束时自动关闭。

## 功能

| 阶段 | 做什么 |
| --- | --- |
| `files` | 盘点待处理目录的影片文件；统计媒体库影片数与演员，识别缺失/孤立 NFO |
| `scrape` | 生成非交互 JavSP 配置并整理影片；单部失败不影响其余，失败文件移入 `#整理失败/` |
| `refresh` | 触发 Emby 扫描并等待完成，拉取媒体库人员与头像状态 |
| `avatars` | 盘点 `Avatar/`、`image/` 缓存与仓库索引；把本地已有头像直传 Emby；再调用 Gfriends 下载补全 |

运行中会实时显示上游进度（正在下载/导入的演员、JavSP 整理百分比与已用秒数），
不会出现“卡住不动”的观感；完整输出仍写入日志文件。

重复运行是安全的：待处理目录为空时跳过刮削，Emby 已是最新时刷新很快返回，头像按增量处理。

## 环境要求

- Windows 10/11，Python 3.11+（仅源码运行需要；`dist/javflow.exe` 自带运行时）
- 上游两个程序及其配置放在本项目**上一级目录**（推荐布局）：

```
G:\电影\
├─ JavSP-1.8.2-windows-x64\              # JavSP.exe + config.yml
├─ Gfriends-Inputer-Windows-v3.04\       # "Gfriends Inputer.exe" + config.ini
└─ jav\                                  # 本项目
   ├─ dist\javflow.exe                   # 打包产物（也可双击根目录的 启动.bat）
   └─ …
```

设计与实现细节见 [doc/2026-11-30/javflow.md](doc/2026-11-30/javflow.md)。

- Emby 4.x（已在 4.10.2 验证），`config.ini` 中填好 `Host_Url` 与 `Host_API`

## 快速开始

### 1. 配置上游（只需一次）

- **JavSP**：在 `config.yml` 里设置 `scanner.input_directory`（待处理目录）与
  `summarizer.path.output_folder_pattern`（整理到哪个媒体库）。本工具会自动读取这两项，
  并生成一份关闭人工核对、关闭交互、关闭自动更新的临时配置，**不修改你的原文件**。
- **Gfriends Inputer**：填好媒体服务器地址与 API 密钥，先手动运行一次生成
  `Getter/Filetree.json` 仓库索引（之后本工具会复用它）。

### 2. 运行

双击：

```
启动.bat
```

或命令行：

```powershell
python -m javflow                 # 全流程
python -m javflow --dry-run       # 只盘点，不运行上游、不改动文件
python -m javflow --steps files,avatars
python -m javflow --verbose
python -m javflow --version
```

打包：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
# 产物：dist\javflow.exe
```

## 配置（可选）

不填也能用：程序会在自身目录、上一级、上两级查找上游程序，并从它们各自的配置里读取
待处理目录、媒体库目录与 Emby 连接信息。需要覆盖时，把 `config.example.toml` 复制为
`config.toml` 再取消注释即可（该文件已被 `.gitignore` 忽略，可安全填写本机路径与密钥）。

## 工作细节

### 为什么需要“本地头像直传”

Gfriends Inputer 在 `OverWrite=2`（增量）下只导入**本轮新下载**的头像；`image/` 里已经存在、
但 Emby 中缺头像的演员不会被再次导入。本工具因此增加一步：对 `Avatar/` 或 `image/` 中有文件、
Emby 中确实没有头像的演员，按上游同样的接口直接上传，然后再交给 Gfriends 处理仓库下载与更新。
已有头像不会被覆盖；仓库下载、选图与 AI 裁剪仍由 Gfriends 负责。

### 失败隔离

JavSP 打包版在任一部影片整理失败时会中断整批。批量执行后若仍有文件未完成，本工具会逐个文件
单独重试；仍失败的移入 `#整理失败/`（该目录与 `_javflow_stage/` 都会被扫描忽略，不会重复处理）。
确认失败原因后把文件移回待处理目录即可重试。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | 全部成功或无需处理（可能有警告） |
| 1 | 有阶段失败（如刮削全部失败、Emby 不可达、头像补全超时） |
| 2 | 配置/环境错误（找不到上游程序、配置缺失等） |

每次运行都会写日志与结果文件：

```
logs/javflow-<时间戳>.log            # 完整过程与上游输出
logs/javflow-<时间戳>/summary.json   # 阶段状态与指标
logs/javflow-<时间戳>/files.json     # 待整理清单与媒体库统计
logs/javflow-<时间戳>/avatars.json   # 演员头像状态明细
```

## 常见问题

- **整理行为异常，或提示检测到 `override.yml`**：JavSP 1.8.3 会把命令行参数写进自身目录的
  `override.yml`（GBK 编码，中文路径下会启动失败），本工具不传 `-i` 且只通过配置传入目录。
  若该文件是旧版本留下的，删掉即可。
- **`Emby 无此人`**：影片在本地有 NFO，但 Emby 尚未识别该影片/演员。刷新媒体库后仍存在时，
  通常是该影片目录未被 Emby 扫描（检查媒体库路径与文件命名）。
- **头像补全很慢**：Gfriends 的 `Get_Intro=1` 会逐位访问外部站点，`Size_Fix=3` 会本地跑人脸裁剪，
  都可以在它的 `config.ini` 里调整；本工具不改动该配置。
- **`logs/` 越来越大**：日志按运行次数累积，手动清理即可。

## 边界

- 只编排上游能力，不重新实现站点爬取、头像仓库下载与裁剪。
- 不修改上游配置文件，不做删库、去重、改名等破坏性操作。
- 不支持按演员白名单过滤（上游 `/Persons` 接口全量返回），只做盘点与增量补全。

## 许可与致谢

本项目代码以 [MIT](LICENSE) 许可发布。它调用（但不包含、不修改）以下上游程序，使用时请遵守其各自许可：

- [JavSP](https://github.com/Yuukiy/JavSP) — GPL-3.0
- [Gfriends Inputer](https://github.com/gfriends/gfriends-inputer) — MIT，数据来自 [gfriends](https://github.com/gfriends/gfriends)

仅供技术交流与个人媒体库管理使用，请遵守所在地法律法规，使用后果自负。
