# JavFlow 0.2：自包含刮削与头像实现

- 日期：2026-12-10
- 状态：已实现
- 前置决策：路线 B（自研精简实现），不再调用 JavSP / Gfriends Inputer 的可执行文件

## 1. 需求

1. 把两个上游的能力整合进**同一个新程序**：不启动外部 exe、不依赖它们的目录与配置。
2. 核心能力：
   - 能刮削；
   - 能走本地代理反爬；
   - 信息刮削：标题、简介、翻译；
   - 演员头像、裁剪；
   - 与原有两套功能等价（整理归档、NFO、Emby 导入）。

## 2. 目标与非目标

**目标**

- 单一 `config.toml`、单一进程、单一产物；
- 番号识别 → 多站点抓取合并 → 翻译 → 封面下载/裁剪 → NFO/归档 → Emby 刷新 → 头像补全；
- 所有网络请求统一走本地代理，带间隔与退避；
- 失败按“单部影片 / 单张头像”隔离，不中断整批。

**非目标（Rejected）**

1. 不内嵌 JavSP 源码（GPL-3 传染、依赖重、需要跟随上游改版）。
2. 不做全站点覆盖：只维护 JavDB（元数据/封面/演员/类型）与 JAV321（简介）两个源，够用且可控。
3. 不做磁链下载、播放器、去重、改名历史等库维护功能。
4. 不做 AI 人脸检测裁剪：采用 2:3 比例裁剪 + 可调纵向焦点（`crop_bias`），避免引入 OpenCV 与模型文件。
5. 不做多服务器/多媒体库并行：只处理配置里的一个 Emby 库。
6. 不做翻译引擎全家桶：`google`（免费、免密钥）与 `openai` 兼容接口两种，够覆盖 DeepSeek 等。

## 3. 架构

```
javflow/
  cli.py           参数、日志、退出码
  config.py        config.toml：路径/网络/站点/翻译/整理/Emby/头像
  http.py          代理、UA、限速、429/5xx 退避、gzip、重定向后的最终 URL
  identify.py      文件名 → 番号（DVD / FC2 / cid）
  models.py        Movie / VideoId，字段补齐合并
  scrapers/
    __init__.py    站点协议、合并与 scrape 入口
    javdb.py       搜索 + 详情解析（标题/封面/演员/类型/日期/片商/系列/时长/评分）
    jav321.py      搜索（POST sn=）+ 详情解析（简介/演员/类型/封面）
    _html.py       去标签、属性提取
  translate.py     Google 免费接口 / OpenAI 兼容接口 / 语言判断
  images.py        Pillow：打开、2:3 裁剪、JPEG 编码
  organize.py      命名模板、NFO、封面/海报、移动文件、重名避让
  avatars.py       Gfriends Filetree 索引、下载、裁剪、缓存（本地优先）
  inventory.py     头像状态归类（已导入/本地/缓存/仓库/未匹配/无来源）
  scanner.py       待处理目录与媒体库统计
  emby.py          刷新等待、人员分页、头像上传
  pipeline.py      四阶段编排与统计
  report.py        控制台汇总与 JSON 产物
  progress.py      单行实时进度
```

数据流：

```
待处理目录 ──identify──> VideoId ──javdb+jav321──> Movie ──translate──> Movie
                                        │
                                        ├─ 下载封面 → fanart.jpg + poster.jpg(2:3)
                                        ├─ movie.nfo
                                        └─ 移动影片到 library/{模板}
library NFO ──演员清单──> 头像盘点 ──本地/缓存/仓库──> 裁剪 2:3 ──> Emby 上传
```

## 4. 站点与字段（实测 2026-12）

- **JavDB**
  - 搜索：`GET https://javdb.com/search?q=<番号>&f=all`，结果块 `a.box` 内 `<strong>` 为番号；
  - 详情：`GET /v/<id>`；标题 `strong.current-title`（中文）、`span.origin-title`（日文）、
    封面 `img.video-cover`、`div.panel-block` 内的番号/日期/时长/片商/系列/评分/類別/演員。
- **JAV321**
  - 搜索：`POST https://www.jav321.com/search`，表单 `sn=<番号>`，302 到 `/video/<dmmid>`；
  - 详情：`h3` 标题、`img` 的 DMM 封面（`ps.jpg` → `pl.jpg`）、`/star/<id>/1` 演员、
    `/genre/<id>/1` 类型、正文中的作品说明（长句段落）。
- **FANZA（DMM）**
  - 详情：`GET https://www.dmm.co.jp/digital/videoa/-/detail/=/cid=<cid>/`，`cid` 为「小写前缀 + 5 位数字」（`HMN-808` → `hmn00808`）；
  - DMM 已把详情页改成 `video.dmm.co.jp` 的 SPA，普通 UA 只拿到空壳；**用 Googlebot UA** 才会返回服务端渲染的整页，
    里面 `<script type="application/ld+json">` 有 `name`（日文标题）、`description`（完整作品简介）、`image`、`brand`、`aggregateRating`；
  - 需要 `Cookie: age_check_done=1` 跳过 R18 认证；
  - 简介质量最好、覆盖最全，作为简介的首选来源；FC2 等无 cid 的番号不支持。
- 抓取失败判定：各站都无结果或缺标题/封面 → 该部失败，文件留在待处理目录。

## 5. 翻译

- `needs_translation`：含假名或非中文才翻译，已中文的标题不重复翻译；
- Google：`translate.googleapis.com/translate_a/single`，按句切分到 1500 字以内；
- OpenAI 兼容：`chat/completions`，`Authorization: Bearer`，只要求模型返回译文；
- 失败保留原文并记日志，不影响归档。

## 6. 头像与裁剪

- 索引：`Filetree.json` 缓存 7 天；默认去掉 `AI-Fix-` 前缀，`prefer_ai=true` 时保留；
- 名字匹配：精确 → 去除 `（…）`/`(…)` 后再匹配；
- 来源：`Avatar/` → 缓存 → 仓库；下载后 2:3 裁剪再入缓存；
- 上传：`POST /Items/{personId}/Images/Primary`，body 为 base64 JPEG（与 Gfriends 相同接口）；
- 只处理媒体库 NFO 中出现的演员；Emby 中不存在时标为“Emby 无此人”。

## 7. 存量库汉化（localize）

需求：已整理进媒体库的影片，其 NFO 里的标题与简介仍是日文，需要批量汉化。

- 只处理“目录里同时有视频”的影片，跳过已删影片的残留 NFO；
- 读取 `<title>` / `<plot>`，仅当含假名或非中文时翻译；标题保留开头的番号（`ABC-123 `）；
- 写回前把原 NFO 备份到本次结果目录 `logs/javflow-<时间戳>/localize-backup-<时间戳>/`，按相对路径还原；
- 已中文的跳过，重复运行只补未翻译的；
- Google 接口按 `translate.interval`（默认 0.4s）限速、`translate.workers`（默认 3）并发；
- 之后可接 `refresh` 让 Emby 重新读取 NFO。

## 8. 存量库整理（tidy）

需求：媒体库里已有几百部影片，存在四类问题——番号带 `-C` 等字幕后缀、同一位演员因中文名/日文名被拆成多个分类、
部分 NFO 缺简介或缺演员、改名后残留了大量只有 NFO 没有视频的目录。

- **演员归一**：以 JAV321 详情页的 `/star/` 链接为准（只含女演员、日文原名），
  逐番号抓取后缓存到 `.cache/jav321/<番号>.json`（断点续跑）；命中时用抓取结果替换 NFO 演员，
  目录名随之重算，中/日文两个分类自然合并。未命中的影片保持原演员不动，不会被并错人。
- **番号归一**：`base_num` 去掉 `-C/-CH/-UC/-CC/-U/-LEAK/-HD/-4K` 等后缀（可重复、可带空格），
  目录名与 `<uniqueid>` 统一成基础番号。
- **信息补全**：标题含假名或为空时用 JAV321 日文标题翻译；简介为空时用 JAV321 作品说明翻译；
  已有中文标题/简介不覆盖。
- **写回 NFO 就地改**：只改 `<title>`/`<plot>`/`<actor>`/`<uniqueid>`/`<dateadded>`，
  其余（`country`、`tag`、`director`、`set`、`rating` 等）原样保留；原文件按相对路径备份到
  `logs/javflow-<时间戳>/tidy-nfo-<时间戳>/`。
- **保留添加顺序**：移动用 `os.rename`（同盘保留文件创建时间）；实测 Emby 4.10 的 `DateCreated` 取**视频文件创建时间**
  （不是 `premiered`），所以改名/移动本身就不改变排序；同时把同一时间写进 `<dateadded>`，
  使后续元数据刷新得到的值仍然一致，不会突然跳到别的日期。
- **去重与清残留**：同番号多份时保留视频最大的一份，其余移到 `<媒体库>_清理备份/<时间戳>/`；
  没有视频、只有 NFO/图片的残留目录一并移走，不直接删除，可随时搬回。
- **可预演**：`--steps tidy --dry-run` 只打印计划（待移动/待重写/重复/残留数量），不动任何文件；
  实际执行会写 `logs/javflow-<时间戳>/tidy-manifest.json` 记录每次移动的源与目标。

## 9. 简介与标题润色（polish）

需求：部分影片的“简介”其实是 JAV321 页头那一行（标题 + 演员 + `bittorrent 下载 dmm`），标题也偶有机翻错误。

- **抓错的原因**：旧实现按“文本行 ≥40 字且有标点”取第一行，页头恰好满足；真正的简介在播放器下方的
  `<div class="row"><div class="col-md-12">` 纯文本块里，没有简介的作品这个块是空的。
- **修复**：只取该结构的纯文本块，跳过含缩略图标签、`bittorrent/Download/dmm/出演者/品番` 的块；
  没有简介就返回空，不再拿页头凑数。
- **polish 阶段**：扫描全库，把“页头式”或缺失的简介重新抓一遍；抓到真简介就翻译写回，抓不到就清空
  （宁可为空也不放错内容）；同时按日文原标题修掉 `中出し → 一起高潮` 这类已知机翻错误。
- 原 NFO 备份到 `logs/javflow-<时间戳>/polish-<时间戳>/`。

## 10. 代理、限流与失败处理

- `network.proxy` 同时用于站点、封面、翻译、头像；
- 相邻请求最小间隔 `interval`（默认 1.2s）；429/5xx 指数退避（2/4/8…，上限 30s）；
- 单部影片失败：记录原因、保留文件、继续下一部；全部失败时阶段失败（退出码 1）；
- 单张头像失败：计数并继续；不影响其他演员。

## 11. 验证

- 单元测试：番号识别、两站解析（构造 HTML）、翻译、命名/NFO、2:3 裁剪、头像来源优先级、配置校验、扫描统计、盘点分类、进度输出。
- 端到端（真实网络 + 本地代理）：
  - `ABP-123` 1MB 测试文件 → 9 秒完成：中文标题、日文原名、翻译后的简介、`movie.nfo`、`poster.jpg`（2:3）、`fanart.jpg`，影片移动到 `演员/[ABP-123] 标题/`；
  - 真实媒体库 805 部 / 250 位演员盘点；删除 Emby 中 MINAMO 头像后，运行 `--steps avatars` 成功从仓库下载 1 枚、裁剪并上传，头像恢复。
- `tidy` 实测（2026-12，802 部存量库，JAV321 命中 781/799 个番号）：
  - 移动/改名 666 个目录，演员目录 251 → 255（中/日文同名合并，未知影片归位到演员目录），重复番号 0；
  - 缺简介 228 → 9，缺演员 21（其中 18 部是合辑/FC2，抓不到演员），缺 NFO 2（无法识别番号的中文片）；
  - 657 个只有 NFO/图片的残留目录、1 部重复影片移到 `小电影_清理备份/`，原 NFO 备份 799 份；
  - Emby 侧 807 个影片条目全部重建，`安位薫`/`安位カヲル`、`七澤美亞`/`七沢みあ`、`黑川堇`/`黒川すみれ` 等分类已合一，
    `DateCreated` 保持为视频文件创建时间（整理前后排序不变）；随后 `--steps avatars` 补了 19 位演员头像。

## 12. 迁移说明

0.1.x 的 `runner.py` / `javsp.py` / `gfriends.py`（子进程编排、exe 发现、上游配置兼容）已删除；
`config.toml` 换成新格式（见 `config.example.toml`），不再读取上游 `config.yml` / `config.ini`。
