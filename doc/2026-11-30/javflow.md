> **状态：历史设计（0.1.x 编排器版本）。2026-12-10 已重构为自包含实现，见 [doc/2026-12-10/self-contained-scraping.md](../2026-12-10/self-contained-scraping.md)。**

# JavFlow：JavSP 与 Gfriends Inputer 一体化流水线

- 状态：设计稿（待实施）
- 日期：2026-11-30
- 目标仓库：https://github.com/ErQi/javflow

## 1. 需求

1. 本地新建一个项目，把 [JavSP](https://github.com/Yuukiy/JavSP)（影片刮削整理）与 [Gfriends Inputer](https://github.com/gfriends/gfriends-inputer)（演员头像下载导入）的能力整合成一条流水线。
2. **启动即执行**：先盘点本地影片文件并刮削整理，再盘点本地头像并补全。
3. **全程无确认、无交互**；执行完毕进程自动退出（控制台窗口自动关闭）。
4. 两个上游程序及其配置位于项目**上级目录**：`..\JavSP-1.8.2-windows-x64\`、`..\Gfriends-Inputer-Windows-v3.04\`。
5. 分阶段交付、功能拆分，最终创建 GitHub 仓库并推送。

## 2. 环境与上游事实（调研结论）

| 项 | 事实 | 影响 |
| --- | --- | --- |
| JavSP | CLI 仅 `-c/--config`、`-i/--input-directory`；`other.interactive=false` 时缺参数直接 `exit(1)`；`scanner.manual` 控制人工核对番号 | 必须生成非交互配置 |
| JavSP | `RunNormalMode` 每部影片只有 `try/finally`，`except` 被注释；任一部失败会抛出并**中断整批** | 需要失败隔离 |
| JavSP | 未扫描到影片时 `sys.exit(1)`；成功结束 `sys.exit(0)` | 退出码需区分“无文件” |
| JavSP | `movie.nfo` 的演员写作 `<actor><name>演员名</name></actor>` | 本地影片清单即演员清单来源 |
| JavSP | 不写日志文件，输出走 stdout/tqdm | 以文件系统变化 + 输出尾部判定结果 |
| Gfriends | `-c` 实际无效，配置固定读取 **CWD 下 `config.ini`**；`./Getter`、`./image`、`./Avatar`、`./Lib` 均按 CWD 解析 | 必须以它自己的目录为 cwd 启动，不传 `-c` |
| Gfriends | `-q` 只抑制启动/结束/手动挑选三处暂停；无配置、配置读失败、`Lib/*.pb` 缺失、下载异常仍会 `pause`/`input` | stdin 接 NUL，且预检 `config.ini` 与 `Lib` |
| Gfriends | 遍历 `GET /Persons` 的**全部**人员（本机 1069 人），不支持按库或名单过滤 | 只能全量增量导入，无法只处理指定演员 |
| Gfriends | 头像判定为 `ImageTags` 非空；本地 `Avatar/<姓名>.jpg` 优先，其次 `image/` 缓存，最后仓库 `Filetree.json` | 盘点口径与此一致 |
| Gfriends | 退出码几乎恒为 0，结果只能解析 stdout / `Getter/logger.log` | 以运行前后 Emby 状态差 + 日志判定 |
| Gfriends | `OverWrite=2` 为增量，基线是 `config.ini` 的 MD5；`Conflict_Proc` 必须为 0 | 不改配置即天然增量 |
| Emby | 4.10.2，`GET /Persons` 1069 人；小电影库（`G:\电影\小电影`，库 ID 493）369 人，其中 241 人已有头像、128 人没有 | 明确缺口规模 |
| Emby | `ScheduledTasks` 中 `Key=RefreshLibrary` 带 `LastExecutionResult.StartTimeUtc` | 用开始时间变化 + 空闲判定扫描完成 |
| 本地头像 | `image/` 已有 325 张缓存、`Avatar/` 为空、`Getter/Filetree.json` 已缓存（6.5 MB，34127 个名字键） | 盘点需同时覆盖三个来源 |

## 3. 目标与非目标

**目标**

- 一条命令（或双击 `javflow.exe` / `启动.bat`）跑完：本地文件盘点 → 刮削整理 → 刷新媒体库 → 本地头像盘点 → 头像补全 → 汇总退出。
- 零配置可用：自动发现上级目录的上游程序与配置；可选 `config.toml` 覆盖。
- 无人值守：不询问、不等待按键、超时可收敛；单部影片刮削失败不影响其余影片。
- 可重复执行：已整理文件不再处理、头像增量导入、媒体库已是最新时快速返回。
- 可观测：逐步控制台输出 + 完整日志 + `summary.json`。

**非目标**：见第 7 节「不做清单」。

## 4. 架构

语言：Python 3.11+，**仅标准库**（便于 PyInstaller 单文件打包，不引入 PyYAML / requests）。

```
javflow/
  __main__.py     入口（python -m javflow）
  cli.py          参数解析、退出码
  config.py       配置加载、上游程序与配置自动发现
  runner.py       子进程执行（cwd、stdin=NUL、超时、编码兜底、输出落盘）
  scanner.py      本地影片扫描（扩展名/大小/忽略目录）、NFO 解析、库统计
  javsp.py        非交互配置生成、JavSP 调用、失败隔离
  emby.py         Emby 客户端：刷新与等待、人员与头像状态
  gfriends.py     本地头像索引（Avatar/image/Filetree）、Inputer 调用与日志解析
  inventory.py    头像状态归类与缺口统计
  pipeline.py     阶段编排与结果汇总
  report.py       控制台/JSON/日志渲染
config.example.toml
tests/            unittest
build.ps1         PyInstaller 打包
启动.bat          双击运行
```

数据流：

```
待处理目录 ──scan──> 待整理清单 ──JavSP──> 小电影库(NFO/海报)
                                   │
                                   └─ 刷新 Emby ──> Persons(含 ImageTags)
小电影库 NFO ──演员清单──┐
Avatar/ image/ Filetree ──┴── 盘点 ──> 状态分类 ──Gfriends──> 头像导入 ──复核──> summary
```

运行产物：`logs/javflow-<时间戳>.log`、`logs/javflow-<时间戳>/{files,avatars,summary}.json`；输入目录内的 `_javflow_stage/`（隔离临时）与 `#整理失败/`（隔离结果），两者均被扫描与 JavSP 排除。

## 5. 阶段拆分（功能拆分）

| 阶段 | 内容 | 交付物 | 验收 |
| --- | --- | --- | --- |
| S1 | 项目骨架：包结构、配置发现、日志、子进程 runner、CLI 骨架 | `config.py`/`runner.py`/`cli.py` + `tests/test_config.py` | `python -m javflow --help` 正常；发现上游路径 |
| S2 | 本地文件盘点：待处理目录扫描、库 NFO 演员解析、统计与 JSON | `scanner.py` + `tests/test_scanner.py` | 输出待整理数量、库影片/演员数 |
| S3 | 刮削整理：生成非交互 JavSP 配置、执行、失败隔离、结果统计 | `javsp.py` + `tests/test_javsp.py` | 无文件快速返回；失败文件隔离后其余继续 |
| S4 | 媒体库刷新：Emby 客户端、触发刷新、轮询完成、拉取人员 | `emby.py` + `tests/test_emby.py` | 刷新后演员数/头像数刷新 |
| S5 | 本地头像盘点：Avatar/image/Filetree 三源索引、状态归类 | `gfriends.py`（索引部分）、`inventory.py` + `tests/test_inventory.py` | 输出六类状态计数与缺口清单 |
| S6 | 头像补全：调用 Gfriends（cwd/参数/stdin/超时/日志）、前后差异复核 | `gfriends.py`（执行部分）+ `tests/test_gfriends.py` | 增量运行不重复导入；失败可读 |
| S7 | 编排与报告：阶段串联、汇总 JSON、控制台摘要、退出码 | `pipeline.py`/`report.py` + `tests/test_pipeline.py` | `--steps`/`--dry-run` 生效；退出码正确 |
| S8 | 交付：打包 exe、启动器、README、GitHub 仓库推送 | `build.ps1`、`启动.bat`、`README.md` | 单测全绿；exe 双击运行后自动退出 |

执行顺序：S1 → S2 → S3 → S4 → S5 → S6 → S7 → S8，每阶段一个提交（单测随阶段提交，不留到最后）。

## 6. 关键设计

### 6.1 自动发现（零配置）

- 基准目录：源码运行时为项目根目录（`__file__` 上两级）；PyInstaller 打包后为 **exe 所在目录**（`sys.frozen` 分支）。打包产物放在 `dist/`，向上两级即 `G:\电影`，可发现同级上游目录。
- 依次在 `基准目录`、`基准目录/..`、`基准目录/../..` 中匹配 `JavSP-*\JavSP.exe`、`Gfriends-Inputer-*\Gfriends Inputer.exe`（多份时按版本号自然序取最新）。
- JavSP 配置优先 `JavSP-*\config.yml`；读取 `scanner.input_directory`、`summarizer.path.output_folder_pattern`（推出媒体库根目录）、`summarizer.move_files`（决定成功判定方式）。
- Emby `Host_Url` / `Host_API` 从 Gfriends 的 `config.ini` 读取（`utf-8-sig`）。
- `config.toml` 任意项可覆盖；发现失败给出明确的中文错误与期望路径。

### 6.2 非交互 JavSP 配置

以用户 `config.yml` 原文为模板，做**行级改写**（保留其余抓取器/命名规则/代理设置），改写后校验每个目标键都存在，否则报配置错误：

| 键 | 值 | 原因 |
| --- | --- | --- |
| `scanner.input_directory` | 输入目录 | 为空会弹 tkinter 目录选择框 |
| `scanner.manual` | `false` | 手动核番号会等待输入；实测打包版把 `no` 当 Truthy，必须写 `false` |
| `scanner.ignored_folder_name_pattern` | 原列表 + `^_javflow_stage$`、`^#整理失败$` | 避免重扫临时目录 |
| `other.interactive` | `false` | 缺参数时直接退出而不是等待 |
| `other.check_update` | `false` | 跳过联网检查 |
| `other.auto_update` | `false` | 自动更新会替换 exe 后重启并退出 0，导致“一部未整理却成功” |

改写机制：逐行匹配 `^\s*<key>:` 替换值；`ignored_folder_name_pattern` 为单行 YAML 列表，解析后追加再回写。写入 `logs/<run>/javsp.config.yml`，以**绝对路径**通过 `-c` 传入；**不修改用户原配置**。

运行方式：`cwd = JavSP 目录`（`resource_path` 相对 CWD 读取 `data/`、`image/`、默认 `config.yml`），命令 `JavSP.exe -c <绝对配置>`。

**不传 `-i`**：实测 1.8.3 打包版会把 `-i` 写进自身目录的 `override.yml`，该文件用 GBK 写入、再按 UTF-8 读取，中文路径下启动即报 `'utf-8' codec can't decode byte …`，且会残留并覆盖后续配置。因此输入目录只通过生成配置的 `scanner.input_directory` 传入；若用户目录里存在旧的 `override.yml`，日志会提示删除。

### 6.3 失败隔离与成功判定

1. 批量执行一次（正常路径最快）。
2. 成功判定不只看退出码：整理完成 = 文件从输入目录消失（`summarizer.move_files: true`），或同目录出现运行开始后写入的 `.nfo`（`move_files: false`）。未满足者视为未完成。
3. 若仍有未完成文件：逐文件隔离——把单个文件移入 `<输入目录>/_javflow_stage/`，以该目录为 `-i` 再跑；仍失败则移入 `<输入目录>/#整理失败/` 并记录输出尾部。
4. `_javflow_stage`、`#整理失败` 同时加入我们自己的扫描排除与 JavSP 的 `ignored_folder_name_pattern`，保证下一轮不会重扫重跑（失败文件由用户移回待处理目录重试）。
5. 每次启动先把 `_javflow_stage` 残留文件移回输入目录（崩溃恢复）。
6. 无文件或仅“未找到影片文件”退出码 → 视为无需处理，不报错。
7. 子进程整体超时（默认 3600 s）→ `taskkill /T /F` 杀进程树，避免 `urlretrieve` 无超时导致挂死。

### 6.4 Emby 刷新等待

`POST /Library/Refresh` 前记录 `RefreshLibrary.LastExecutionResult.StartTimeUtc`；轮询 `GET /ScheduledTasks`，直到 `StartTimeUtc` 变化且 `State=Idle`，或超时（默认 300 s，超时记警告不中断）。随后按库 `ParentId` 拉取全部人员（200/页）并缓存。

### 6.5 头像状态归类

演员来源：库内 `movie.nfo` 的 `<actor><name>`（本地文件优先）；只有“同时存在视频与 NFO”的目录
才算影片，仅剩 NFO 的目录（影片已删除）不参与演员统计。

对每位演员按以下顺序归类：

| 顺序 | 状态 | 判据 |
| --- | --- | --- |
| 1 | `imported` | Emby 人员存在且 `ImageTags` 非空 |
| 2 | `unmatched` | Emby 中找不到该人员（影片可能尚未入库，无法上传头像） |
| 3 | `local` | 无头像，`Avatar/<姓名>.jpg` 存在 |
| 4 | `cached` | 无头像、无本地文件，`image/<姓名>.jpg` 或 `<姓名>-N.jpg` 存在 |
| 5 | `repo` | 无头像，`Filetree.json` 有同名条目（`AI-Fix-` 前缀归一） |
| 6 | `none` | 以上都没有 |

### 6.6 Gfriends 调用
- `cwd = Gfriends 目录`，`argv = [-q, --skip-update]`（两者均已在上游 `--help` 与源码确认），`stdin = DEVNULL`，超时可配（默认 1800 s，超时 `taskkill /T /F` 杀进程树）。
- 预检：`config.ini`、`Lib\opencv_face_detector*.pb*` 存在；否则跳过并给出原因（缺失时上游会 `input()` 挂起）。
- 结果判定：运行前后 Emby 人员头像数差值 + `Getter/logger.log` 尾部的“本次导入/更新头像 N 枚”解析；退出码仅作参考（上游几乎恒为 0）。
- 不修改上游 `config.ini`（`OverWrite=2` 天然增量，改配置反而会重置基线）。

### 6.7 本地头像直传（实测补充）

实测发现：Gfriends 在 `OverWrite=2` 下只导入“本轮新下载”的头像（`actorname in link_dict`），
并且只对“Emby 中已有头像”的人做增量跳过判断。结果是 `image/` 里已存在、但 Emby 缺头像的演员
（本机 70 位）永远不会被再次导入；仓库已下架这些名字时更是无法补全。

因此 avatars 阶段增加一步“本地直传”，顺序为：

1. 盘点（`imported / local / cached / repo / unmatched / none`）；
2. 对 `local`、`cached` 且 Emby 中确实没有头像的演员，读取 `Avatar/` 优先、其次 `image/` 的文件，
   按上游同样的接口 `POST /Items/{id}/Images/Primary`（body 为 base64 JPEG）直接上传；
3. 再调用 Gfriends 处理仓库下载与增量更新；
4. 重新拉取人员状态并重算盘点，输出本地直传数、上游导入数、库内头像前后差值。

只对“无头像”的人上传，不覆盖已有头像；仓库下载、选图、AI 裁剪仍交给 Gfriends，不重复实现。

### 6.8 幂等与退出码

- 重复运行：输入目录为空 → 跳过刮削；媒体库无新增 → 刷新很快结束；头像无缺口 → 头像阶段空跑。
- 退出码：`0` 全部成功或无需处理；`1` 有阶段失败（刮削全部失败、Emby 不可达、头像阶段异常）；`2` 配置/环境错误（找不到上游程序、配置缺失）。

### 6.9 日志与汇总

- 控制台：阶段标题 + 每阶段一行结果 + 末尾汇总表。
- 文件：`logs/javflow-<ts>.log` 记录全部子进程输出与阶段细节。
- `summary.json`：各阶段计数、耗时、失败清单、头像状态分布。

### 6.10 CLI 语义
- `--steps`：逗号分隔，取值 `files,scrape,refresh,avatars`（`report` 始终在末尾执行）；未知值报错退出 2。
- `--dry-run`：只执行本地读取（扫描、NFO 解析、Emby GET 人员、头像索引），不运行两个子进程、不 POST 刷新、不移动文件。
- `--config`：指定 `config.toml`；缺省依次查找 `<基准目录>/config.toml`、`<基准目录>/config.example.toml`。
- `--version` / `--verbose`。
- 无参数 = 全流程（`files,scrape,refresh,avatars`），不询问、不等待。

### 6.11 运行期进度

上游输出按 `\r` / `\n` 切分后实时解析，控制台单行原地刷新“动作 + 已用秒数”：

- JavSP：`整理影片 62%`、`步骤 25%`、`整理：文件名`；
- Gfriends：`正在下载/正在优化/正在导入/搜索信息：演员名`、`连接 Emby…`、`下载头像…` 等；
- 本地直传：`演员名（3/12）`。

即使上游长时间无输出，也会每 5 秒刷新已用时间；重定向到管道时改为按行输出（动作变化 ≥1 秒一条、
静默 ≥5 秒一条），避免刷屏。完整原始输出仍逐条写入日志文件。

## 7. 不做清单（Rejected）

1. **不重写刮削器与头像下载逻辑**：站点适配、AI 裁剪、别名归一都在上游成熟实现里；本工具只编排与补足缺口，避免重复维护。
2. **不做 GUI / 托盘 / 常驻服务**：需求是“启动即执行、执行完自动关闭”，常驻与界面都会违背该语义。
3. **不修改上游 `config.ini` / `config.yml`**：JavSP 用临时副本；Gfriends 改动会重置增量基线并污染用户配置。
4. **不做演员白名单过滤导入**：Gfriends 不支持按名单/按库过滤（`/Persons` 全量），改为“盘点 + 全量增量导入”，并在汇总里给出库内演员的精确状态。
5. **不做自动去重、删除、改名等库维护**：超出需求，且删除类操作不可逆。
6. **不引入第三方依赖**（PyYAML、requests 等）：标准库足以完成 HTTP/YAML 取值/INI 解析，打包更小更稳。
7. **不做多服务器/多媒体库并行**：只处理 Emby 配置中与媒体库根目录匹配的那一个库。
8. **不自己实现仓库下载与头像裁剪**：仓库索引、选图、AI 裁剪、去括号别名匹配仍交给 Gfriends；本工具只补它增量逻辑覆盖不到的“本地/缓存头像直传”。
9. **不做日志自动清理**：`logs/` 按运行次数增长，README 说明手动清理；不上定时清理任务。
10. **不做并发锁**：重复双击由用户自行避免，不加进程锁（单体个人工具，收益低于复杂度）。

## 8. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| JavSP 单部失败中断整批 | 后续影片不整理 | 批量失败后逐文件隔离，失败入 `#整理失败/` |
| 上游静默 `pause` 卡死 | 无人值守挂起 | stdin=NUL；预检 `config.ini`、`Lib`；整体超时 |
| 上游退出码不可信 | 误判成功 | 以文件系统变化、Emby 状态差、日志文本为准 |
| 控制台编码（GBK/UTF-8）混杂 | 日志乱码 | 字节捕获 + utf-8→mbcs 兜底解码 |
| 站点被墙/限流 | 抓取失败 | 沿用上游重试与代理配置；失败隔离并汇总 |
| Emby 扫描耗时不可控 | 阻塞流水线 | 轮询超时（默认 300 s）后记警告继续 |
| 网络下载 429 | 头像补全失败 | 沿用上游 `MAX_DL/MAX_Retry` 与代理；汇总提示 |

## 9. 验收标准

1. `python -m javflow --dry-run` 在本机输出：待整理文件数、库影片/演员数、头像状态分布。
2. `python -m javflow --steps files,avatars --dry-run` 可只跑指定阶段。
3. 单元测试覆盖配置发现、YAML 改写、NFO 解析、扫描规则、头像归类、Emby 轮询、编排顺序，`python -m unittest discover -s tests` 全绿。
4. `dist/javflow.exe` 双击（或 `启动.bat`）后无人值守执行、结束自动退出；以 `summary.json` 的 `status` 与 `logs/` 判定成功（双击场景看不到退出码），命令行方式再验证退出码为 0。
5. GitHub 仓库 `ErQi/javflow`（public）创建并推送 `main`；认证使用本机 Windows 凭据管理器中 `git:https://github.com` 的 token（已确认具备 `repo`、`workflow` scope），通过 REST API 建库，`git push` 推送。README 含安装、配置、阶段说明与免责声明。

## 10. 执行计划与提交拆分

| 提交 | 范围 | 随提交的测试 |
| --- | --- | --- |
| `chore: 初始化 javflow 项目骨架` | 包结构、`config.py`、`runner.py`、CLI 参数、`.gitignore` | `test_config.py`、`test_runner.py` |
| `feat(scanner): 本地影片与媒体库盘点` | `scanner.py`、NFO 解析、统计输出 | `test_scanner.py` |
| `feat(scrape): JavSP 非交互集成与失败隔离` | `javsp.py`、配置改写、批量/隔离执行 | `test_javsp.py` |
| `feat(emby): 媒体库刷新与人员头像查询` | `emby.py`、刷新轮询、人员分页 | `test_emby.py` |
| `feat(avatars): 本地头像盘点与补全` | `gfriends.py`、`inventory.py`、状态归类 | `test_inventory.py`、`test_gfriends.py` |
| `feat(cli): 流水线编排、报告与退出码` | `pipeline.py`、`report.py` | `test_pipeline.py` |
| `build: 打包脚本与启动器` | `build.ps1`、`启动.bat`、`config.example.toml` | 打包后 `javflow --version` |
| `docs: 使用说明与设计文档` | `README.md`、本文档 | — |

GitHub：owner `ErQi`、仓库名 `javflow`、public、默认分支 `main`；首次推送前 `git init -b main`。
