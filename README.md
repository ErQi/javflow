# JavFlow

自包含的影片刮削、翻译、归档与演员头像补全工具。**不依赖任何外部 exe**：
番号识别、元数据抓取、标题/简介翻译、封面裁剪、NFO 生成、头像下载与 Emby 导入都在本程序内完成。

> 启动即执行 → 盘点本地文件 → 刮削翻译归档 → 刷新媒体库 → 补全演员头像 → 汇总退出。全程无需确认。

## 功能

| 阶段 | 做什么 |
| --- | --- |
| `files` | 扫描待处理目录；统计媒体库影片与演员；识别缺失/孤立的 NFO |
| `scrape` | 从文件名识别番号 → JavDB/JAV321 抓取元数据 → 翻译标题与简介 → 下载封面 → 生成 NFO、`poster.jpg`、`fanart.jpg` → 归档文件名与目录 |
| `refresh` | 触发 Emby 扫描并等待完成，拉取人员与头像状态 |
| `avatars` | 盘点 `Avatar/`、下载缓存与 Gfriends 仓库索引 → 下载并按 2:3 裁剪 → 上传 Emby |
| `localize` | 把**已有媒体库** NFO 里的标题与简介汉化；已是中文跳过，原 NFO 备份到本次结果目录 |
| `polish` | 修掉抓错的简介（页头/下载区被当成简介）并重新抓取；确实没有简介的条目清空；同时修正标题里的已知机翻错误 |
| `tidy` | 整理**已有媒体库**：番号去掉 `-C` 等字幕后缀、演员名统一（中文/日文同名合并到同一人）、补全缺失的简介与演员、写入添加时间、归档重复影片与残留目录 |

## 环境

- Windows 10/11，Python 3.11+
- 依赖：`Pillow`（`pip install -r requirements.txt` 或 `pip install Pillow`）
- Emby 4.x（可选；只用刮削可不配）
- 网络：需要能访问 JavDB / JAV321 / Google 翻译 / 头像仓库；国内网络请配本地代理

## 快速开始

> 不想装 Python：直接下载 [Releases](https://github.com/ErQi/javflow/releases) 里的
> `JavFlow-<版本>-windows-x64.zip`，解压后双击 `JavFlow.exe` 即可。

1. 复制配置并填写：

```powershell
copy config.example.toml config.toml
notepad config.toml
```

必填项：

```toml
[paths]
input_dir   = 'G:\电影\待处理'
library_dir = 'G:\电影\小电影'

[network]
proxy = 'http://127.0.0.1:7890'   # 留空则直连

[emby]
host    = 'http://localhost:8096/'
api_key = '你的 Emby API Key'
```

2. 运行：

```powershell
python -m javflow                 # 全流程
python -m javflow --dry-run       # 只盘点，不联网、不改文件
python -m javflow --steps files,scrape
python -m javflow --steps localize,refresh   # 汉化已有库并刷新 Emby
python -m javflow --steps tidy,refresh       # 整理已有库（分类合并/补全/去重/清残留）并刷新
python -m javflow --steps tidy --dry-run     # 只看整理计划，不动文件
python -m javflow --steps polish,refresh     # 修简介/标题并刷新 Emby
python -m javflow --verbose
python -m javflow --version
```

3. 打包 / 双击：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

产物：

```
dist\JavFlow.exe                              # 单文件，可直接双击（无需 Python）
dist\JavFlow-0.3.1-windows-x64\               # 可直接运行的目录（exe + config + 待处理/媒体库/Avatar）
dist\JavFlow-0.3.1-windows-x64.zip            # 分发压缩包
```

把 `JavFlow-0.3.1-windows-x64` 整个目录拷到任意位置，双击 `JavFlow.exe` 即可运行；
也可以只拷 `JavFlow.exe`，把它和 `config.toml` 放在同一目录（或上一级目录）。

## 配置说明

| 段 | 键 | 说明 |
| --- | --- | --- |
| `paths` | `input_dir` / `library_dir` | 待处理目录 / 媒体库根目录 |
| `network` | `proxy` | 本地 HTTP 代理（Clash/V2Ray 的 HTTP 入口）；留空直连 |
| | `timeout` / `retries` / `interval` | 超时、429/5xx 重试次数、请求最小间隔（秒） |
| `scraper` | `sites` | 站点顺序，默认 `["javdb","jav321","fanza"]`（javdb 标题/封面/演员/类型，jav321 简介，fanza 补简介与日文标题） |
| | `min_size_mb` | 小于该大小的文件不当作影片 |
| `translate` | `engine` | `google`（免费）/ `openai`（OpenAI 兼容）/ `local`（本机 Ollama/LM Studio）/ `none` |
| | `target` | 目标语言，默认 `zh-CN` |
| | `interval` / `workers` | 翻译请求间隔（秒）与并发数（默认 0.4 / 3） |
| | `openai_url` / `openai_api_key` / `openai_model` | `engine=openai` 时使用（DeepSeek 等） |
| | `local_url` / `local_model` | `engine=local` 时使用（默认 `http://127.0.0.1:11434/v1/chat/completions` + `qwen2.5:7b`） |
| `organize` | `folder_pattern` | 目录模板，变量：`{actress}` `{num}` `{title}` `{original_title}` `{maker}` `{series}` `{date}` `{year}` |
| | `max_title` | 标题截断长度 |
| | `crop_bias` | 封面裁 2:3 时保留的纵向位置（0 顶部、1 底部，默认 0.45） |
| `emby` | `host` / `api_key` / `refresh_timeout` | Emby 地址、密钥、扫描等待超时 |
| `avatars` | `local_dir` / `cache_dir` | 自定义头像目录 / 下载缓存目录 |
| | `repository` | Gfriends 仓库地址（默认官方 master） |
| | `prefer_ai` | 优先使用仓库里的 AI 放大版本 |
| `pipeline` | `steps` / `log_dir` | 默认阶段 / 日志目录 |

## 刮削与字段来源

| 字段 | 来源 |
| --- | --- |
| 番号 | 文件名识别（支持 `ABP-123`、`abp123`、`FC2-1234567`、`118abp00123`、`[组名]SSIS-001ch` 等） |
| 标题（中文） | JavDB 中文标题；缺失时翻译日文标题 |
| 原始标题 | JavDB origin-title / JAV321 标题 |
| 简介 | FANZA（DMM）作品说明优先，缺失时用 JAV321 作品说明；翻译为目标语言 |
| 封面 | JavDB `video-cover`，失败时用 JAV321 的 DMM 封面 |
| 演员 / 类型 / 日期 / 片商 / 系列 / 时长 / 评分 | JavDB 详情页 |
| NFO / 海报 | 本地生成：`movie.nfo`、`poster.jpg`（2:3 裁剪）、`fanart.jpg`（原图） |

抓取失败或缺少标题/封面时不移动文件，计入失败并在汇总中列出。

## 头像

- 来源优先级：`Avatar/<演员名>.jpg`（自己收集）→ `cache_dir` 缓存 → Gfriends 仓库。
- 只处理媒体库 NFO 中出现的演员，不会处理无关人员。
- 下载后统一裁剪为 2:3 再上传；上传成功后 Emby 立即生效。
- 仓库索引 `Filetree.json` 缓存 7 天，过期自动更新；仓库不可用时用旧缓存。

## 特殊用词词典与本地 AI

- **内置词表**：`javflow/glossary.py` 收了常见 AV 术语（`中出し`、`パイズリ`、`エロ尻`、`インフルエンサー`…），
  以及最容易被机翻按字面拆坏的说法（`箱入り娘`→`千金小姐`、`箱入りお嬢様`→`千金大小姐`、`性処理`→`性欲处理`、
  `本中専属`→`本中专属`、`清楚`→`清纯`、`オホ声`→`浪叫`）和一批专有名词（`紫陽`→`紫阳`、`かれん`→`花恋`）。
- **译后纠正**：按**日文原文**判定要不要改——原文含 `箱入りお嬢様` 才把译文里的 `盒装小姐`/`盒女` 换成 `千金大小姐`，
  原文是 `四葉`（人名）时不会把 `四叶` 误改成 `紫阳`；结构性错译（`イキまくり`→`并射精`、`盒装××`）用带上下文的正则规则。
- **存量回修**：`python tools/apply_glossary.py`（`--apply` 写回、`--rename` 顺带按新标题重命名目录）拿本地日文缓存
  当依据，把全库 NFO 的标题与简介按词库过一遍，不重译整句。
- **演员名保护**：翻译前把人名替换成占位符、译后还原，避免 `涼森れむ` 被音译成 `Remu Suzumori`。
- **本地 AI 翻译**：`translate.engine = "local"`，走本机 Ollama / LM Studio 的 OpenAI 兼容接口。
- **术语挖掘**：`python tools/mine_glossary.py` 用本地模型分析库里的日文标题/简介，产出 `日文 → 中文` 词条，
  写入 `.cache/glossary.json`，启动时自动合并进内置词表（不覆盖内置条目）。

```powershell
ollama serve
ollama pull qwen2.5:7b
python tools/mine_glossary.py --limit 200
```

## 代理与反爬

- 所有请求（站点、封面、翻译、头像）都走 `network.proxy`；
- 请求间至少间隔 `network.interval` 秒，429/5xx 指数退避重试（上限 30 秒）；
- 使用桌面浏览器 UA 与 `Accept-Language`；失败只影响单部影片/单张头像，不会中断整批。

## 控制台输出

刮削时逐部打印抓到的内容，跑完再看也一眼能对上：

```
▶ [2/4] 刮削、翻译与归档
[1/2] PPPE-456  桃園怜奈
    标题  PPPE-456 我女朋友的姐姐用她的巨乳和中出来诱惑我
    原名  彼女のお姉さんは巨乳と中出しOKで僕を誘惑 桃園怜奈
    简介  129 字：当我和我最喜欢的女朋友在她家做爱时……我姐姐目睹了我！
    来源 javdb、jav321、fanza   封面 1.2 MB   翻译 标题+简介   2026-11-13
    归档  桃園怜奈\[PPPE-456] 我女朋友的姐姐用她的巨乳和中出来诱惑我  （9.4s）
```

抓取失败时打印 `[2/2] XXX-123` + 失败原因，失败的文件留在待处理目录。

## 退出码与日志

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功或无需处理（可能有警告） |
| 1 | 有阶段失败（刮削全部失败、Emby 不可达、头像全部失败等） |
| 2 | 配置错误（缺 config.toml、目录不存在、缺 Emby 密钥等） |

```
logs/javflow-<时间戳>.log            # 完整过程
logs/javflow-<时间戳>/summary.json   # 阶段状态与指标
logs/javflow-<时间戳>/files.json     # 待整理清单与媒体库统计
logs/javflow-<时间戳>/scrape.json    # 本次刮削成功/跳过/失败明细
logs/javflow-<时间戳>/avatars.json   # 演员头像状态明细
```

## 常见问题

- **某部影片抓不到**：站点未收录或改版；日志里会写明“所有站点均未获取到影片信息”。可换 `sites` 顺序或先手动确认番号。
- **标题/简介没翻译**：`translate.engine = "none"` 或 Google 接口不可达（看日志）；可改用 `openai`。
- **封面被裁掉人脸**：调整 `organize.crop_bias`（0.35~0.5 之间）。
- **头像补不上**：先确认该演员在 Emby 中存在（`Emby 无此人` 表示影片/演员尚未入库）；再确认仓库收录（`无来源` 表示本地与仓库都没有）。
- **Emby 刷新很慢**：调大 `emby.refresh_timeout`，或暂时只跑 `--steps files,scrape`。

## 与 0.1.x 的区别

0.1.x 是“编排器”：调用外部的 `JavSP.exe` 与 `Gfriends Inputer.exe`。
0.2.0 起改为**自包含实现**：删除了子进程调用、exe 自动发现与上游配置兼容层，刮削、翻译、归档、头像全部在本项目内完成。

## 许可

本项目代码以 [MIT](LICENSE) 发布。头像数据来自 [Gfriends](https://github.com/gfriends/gfriends)（MIT）；站点内容版权归各自权利人所有。
仅供技术交流与个人媒体库管理使用，请遵守所在地法律法规，使用后果自负。
