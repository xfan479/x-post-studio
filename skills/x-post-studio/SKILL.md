---
name: x-post-studio
description: X（Twitter）中文 AI/Crypto 蓝标池单条发帖生产线（SOP 1.1）。集成「小号 Outlier 筛选 + 四维深层去 AI 味与防二次 AI 味 + EAAR 单变量复盘」：读取 x-algo-monitor 指挥灯 → fetch_ai_hot.mjs / find_outliers.mjs 抓热点并筛中小号 ≥5x/10x 异常爆款 → [Hook|Format|Angle] 共识聚类与单变量选题 → x-post-editor 门禁1（钩子 30 分）→ 写正文（个人风格锚定+严防二次AI味）→ audit_x_post.py 量化审计 → x-post-editor 门禁2（全文 100 分 ≥85）→ 落盘成品并记入 eaar_review.py 实验闭环。适用 80–600 字单条帖子。
---

# X 发帖工作室（单条发帖 SOP 1.1）

> **核心理念**：倒置内容方程——先从**中小号异常爆款（Outlier）**与**自己跑出的高分帖**里找可重复配方，再在 **≤200 次 Home 曝光内靠点赞率赢下冷启动**，最后靠「复制链接 20 / 回复 5–20 / 引用 5 / 关注 4」扛住非关注 ×0.75 折扣被推给陌生人。
> 1. **学小号黑马，不学大号基本盘**：粉丝 20 万的大号发什么都有赞；≤2 万粉小号跑出 **≥5x / 10x 自身中位浏览** 的帖，概念与钩子才真过硬。
> 2. **前 2 行 = 全部流量入口**：读者只给 1.5 秒；`[Show more]` 前约 125 个汉字决定展开率；**点赞欲 > 好奇心**。
> 3. **深层去 AI 味 + 严防二次 AI 味**：不止删黑名单词，要拆「占位符逻辑句 / 虚空立靶 / 预告式开头 / 情绪跳步 / 完美端水」，同时杜绝改写成装酷短句模板（`我认。这不是…是…`）。
> 4. **EAAR 单变量闭环**：每条只测试 1 个变量，用 `eaar_review.py` 定期并排对照自己的赢家帖，把撞大运变成可复制配方。
> 5. **双闸门**：`audit_x_post.py` 量化硬指标 + `x-post-editor` 独立盲审，过了再交付。

首次使用、或需要核对依据与模板时，读取配套参考：
- [x-algorithm-rules.md](./references/x-algorithm-rules.md)：x-algorithm 2026-12-09 硬参数、权重表、9 大公式速查
- [ai-content-matrix.md](./references/ai-content-matrix.md)：非技术背景 AI 6 大板块定位、结构模板与选题来源
- [hook-and-ending-formulas.md](./references/hook-and-ending-formulas.md)：折叠线前钩子 8 式、零尴尬点赞收口 6 式、禁用词表
- [ops-playbook.md](./references/ops-playbook.md)：切帖 / 等待 / 熔断 / 互动回复节奏总表

---

## 📁 落盘目录标准

默认根目录 `C:\Users\Administrator\.gemini\antigravity\scratch\x-algo-monitor\posts\`（不存在则创建），**严禁只在聊天框输出**：

```text
posts/
├── _hot/                         ← Step 1：fetch_ai_hot.mjs 热点 JSON + find_outliers.mjs 小号 Outlier JSON
├── _eaar/                        ← Step 7：experiments.jsonl 单变量实验账本 + EAAR 复盘报告
└── YYYYMMDD-HHMM-<关键词>/
    ├── topic.md                  ← Step 2：3 个选题 + 终选理由 + 素材来源
    ├── review_gate1.md           ← Step 3：x-post-editor 门禁 1 报告
    ├── draft.md                  ← Step 4：正文（只放帖子正文，不放说明）
    ├── audit.json                ← Step 5：audit_x_post.py --json 输出
    ├── review_gate2.md           ← Step 6：x-post-editor 门禁 2 报告（可多轮）
    └── final.txt                 ← Step 7：可直接复制的终稿 + 自回复（如有）
```

---

## Step 0：读指挥灯（决定「现在能不能发」）

```powershell
python C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/run.py status
```
- 需要最新数据时改用 `run.py check --force`（约 1 分钟，走 ego-browser 抓取）。
- 记录：指挥灯、上一条帖子状态、今日条数 / 上限、推荐题材槽位、推荐发布时间。
- `HOLD_BOOSTING` → 本次只产出 **Quote 复投稿** 或 **评论区回复素材**；`CIRCUIT_BREAKER` / `DAILY_CAP_REACHED` → 正常写，但终稿标注排期时间。

## Step 1：抓 AI 圈热点（可选，热点类板块必做）

```powershell
ego-browser nodejs -e "await import('file:///C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/fetch_ai_hot.mjs')"
```
- 默认抓取 X 搜索「热门」页的中英文 AI 关键词热帖（近 24h，按赞数排序），输出到 `posts/_hot/ai_hot_YYYYMMDD-HHMM.json`，并打印 Top 15 摘要。
- 自定义关键词：先写 `posts/_hot/hot_job.json`：`{"queries": ["OpenAI", "Claude", "AI 副业"], "max_per_query": 12}`。
- 遇到登录墙脚本会 `handOff()`，请用户在 ego-browser 中登录后重跑；**不绕过登录或验证**。
- 用户直接给了素材 / 链接 / 截图时，可跳过本步。
- **热点只取事实骨架**（谁、做了什么、关键数字、网友最集中的吐槽点），并在 `topic.md` 记录来源链接；不复制原帖句子。

### Step 1.5：小号 Outlier 筛选与三元组聚类（倒置内容方程）

```powershell
ego-browser nodejs -e "await import('file:///C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/find_outliers.mjs')"
```
- 自动读取最新 `ai_hot_*.json`（或 `posts/_hot/outlier_job.json` 指定的 `handles`），跳过推广帖（Ad/Promoted）和大号（默认 `> 20,000` 粉），巡检中小号主页最近 8–15 条原创帖计算**精确中位浏览量**。
- **严禁瞎猜数字**：可见原创帖 `< 5` 条的账号标为 `insufficient_baseline` 并排除；仅保留跑出 **≥5x（破圈）/ ≥10x（强 Outlier）** 自身中位数的帖子，同时统计该号 `≥3x` 重复破圈次数（排除单次纯运气）。
- 将跑出的 Outlier 与 `eaar_review.py review` 查出的自己历史赢家帖一起，用**一行三元组**拆解聚类：
  - `Hook（钩子式） | Format（折叠长帖/短帖/对话白描） | Angle（情绪切角） | Trend Stage（fresh / rising / peaking / fading）`
- 优先挑 **≥2 条 Outlier 共用同一 Hook 或 Format** 的共识配方来出选题。

## Step 2：选题（出 3 个，选 1 个 + 单变量测试卡）

按 [ai-content-matrix.md](./references/ai-content-matrix.md) 的 6 大板块出 **3 个不同板块**的选题，优先 monitor 推荐的槽位或 Step 1.5 聚类出的共识配方。每个选题写：
- **一句话梗**：`[具体场景/数字] + [反常识或荒诞点] + [普通人视角的落点]`
- **板块** + **三元组配方**：`Hook | Format | Angle` + **来源依据**（对应哪条小号 Outlier / 自己哪条历史高分帖）
- **单变量测试项（`test_variable`）**：这条帖只刻意变动 **1 个变量**（例如「固定 ai_absurd 板块与折叠长帖，仅测试原话开场钩子」），便于 EAAR 归因
- **目标情绪**（好笑 / 扎心 / 解气 / 长见识）+ **预想的复制链接对象**（「会转给谁」）
- **折叠线前草稿**（前 1–3 段，按 [hook-and-ending-formulas.md](./references/hook-and-ending-formulas.md) 钩子 8 式）

终选 1 个写入 `topic.md`，理由必须包含「为什么熟人可见也愿意点赞」。

## Step 3：门禁 1（x-post-editor 钩子专审）

调用子代理 `x-post-editor`（模式一），传入：一句话梗、板块、折叠线前文本、计划收口、近 7 天已发帖摘要（来自 `run.py status` 列表）。
- `≥ 24 / 30` → 进入 Step 4；
- `< 24` → 按 P0 改写钩子后重审；连续 2 次不过 → 换选题。
- 报告原文写入 `review_gate1.md`。

## Step 4：写正文

硬性要求：
1. **长度**：常规 180–450 个汉字；要吃停留红利时必须过 `[Show more]`（加权 ≥ 280）。
2. **段落**：手机竖屏短段，单段 ≤ 60 字，段间空行；每 2–3 段一个新信息或小转折。
3. **折叠线后第 1 句立刻兑现钩子**，不再铺背景。
4. **活人细节与克制边界**：至少 2 个具体可拍的细节（价格、时间、原话、动作、平台名）；**绝不编造虚假的精确数字（如 `1.7 秒`）或假经历凑数**——缺真人经历的位置留出 `[待作者补真实经历/细节]` 提示，允许保留观点立场与合理毛边（不要写成滴水不漏的端水答案，留一点可被 Quote 补充或反驳的口子）。
4.5 **术语配字幕**：先给画面让人信，再一句人话点破让人懂；每个术语配一个生活类比（Token→话费、API 额度→充值卡、Agent→外包员工、多 Agent→大厂开会）。折叠线前最多 1 个术语。
5. **结尾**：按收口 6 式给情绪出口；可选一个 3 秒能接嘴的自然提问（禁止「评论区告诉我 / 你怎么看」）。
6. **禁区与防二次 AI 味**：禁外链、≥2 个 `#tag`、显式求赞求评求转、纯骂街、编造可查证真人负面；**深层去 AI 味**禁用占位符逻辑句（中间一环/最终落点）、虚空立靶（没有A不等于B）、预告式开头（先说结论/就两点/一句话）、承诺腔/导师爹味（这账我认/这句话稳）、重动词配抽象宾语（死死锁住注意力/掰开揉碎）、情绪跳步（怕，但更怕）、完美端水（各有利弊/既要又要）；**严防二次 AI 味**——不要为了去 AI 味而硬砍成装酷短句或「我认。这不是…是…」模板！

正文只写进 `draft.md`（不要夹带说明文字）。

## Step 5：量化审计（必须无 FAIL）

```powershell
python C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/audit_x_post.py "<posts/.../draft.md>" --json-out "<posts/.../audit.json>"
```
- 自动读取 `x-algo-monitor/data/monitor.db` 近 10 条原创做 DPP 撞车检测（`--db` 可改路径，`--no-db` 跳过）。
- 检查项：加权字数与折叠线、首句急刹力、显式诱饵（PROMOTES_*）、外链与标签、负面/合规风险词、AI 腔与**四维深层 AI 味**（占位符逻辑句、虚空立靶、预告式开头、单字评价/无参照比较、承诺/导师腔、重动词抽象宾语、情绪跳步、端水客服腔、翻译腔、失真精度、**二次 AI 味 FAIL**）、心理直白词、句长节奏（**仅作观察、严禁硬砍短句**）、段长、具体细节密度、结尾形态、**理解成本（术语密度 + 是否配了人话字幕）**、DPP 余弦。
- **理解成本规则**：一段出现 ≥ 2 个术语（Token / API / Agent / 上下文 / 工作流 / MCP …），本段或相邻段必须有「字幕」——类比（相当于 / 说白了 / 就像…一样）或生活场景词（账单 / 话费 / 员工 / 开会 / 草台班子…），否则 `JARGON_DENSE`；折叠线前 ≥ 2 个术语且无字幕 → `JARGON_HOOK`；全文 ≥ 4 个/百字 → `JARGON_HEAVY`。
- 存在 `FAIL` → 当场定点返修后重跑；`WARN` 需在门禁 2 时一并提交说明。

## Step 6：门禁 2（x-post-editor 全文盲审）

调用子代理 `x-post-editor`（模式二），传入：`draft.md` 全文 + `audit.json` 摘要（verdict / score / issues）+ 指挥灯 + 近 7 天已发帖摘要。
- `≥ 85` 且无一票否决 → Step 7；
- `75–84` → 按 P0 返修 → 重跑 Step 5 → 复审（最多 2 轮）；
- `< 75` 或一票否决 → 回 Step 2。
- 每轮报告追加写入 `review_gate2.md`（标注轮次）。

## Step 7：交付与 EAAR 实验记账

写 `final.txt`：终稿正文 + （可选）首条自回复（放来源链接或补充信息，不求互动）。

同步记入 EAAR 单变量实验账本（零摩擦惯性动作）：
```powershell
python C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/eaar_review.py log --post-dir "<posts/...>" --board "<板块>" --hook "<钩子式>" --format "<折叠长帖/短帖>" --angle "<切角>" --test-var "<本次唯一测试变量>" --ending "<收口式>"
```
每积累 **10–15 条帖子（或每 2 周）** 运行一次自身赢家复盘，抽出 `≥3x` 自身中位数的爆款共性配方并复投：
```powershell
python C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/eaar_review.py review --markdown --output "C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/posts/_eaar/eaar_report.md"
```

回复用户时给出：
1. 可直接复制的终稿（代码块）；
2. 审计分数、门禁 1 / 门禁 2 分数；
3. 发布建议：按指挥灯给出「现在发 / 几点发（非整点）/ 排期到明早」、发后 30 分钟内的回复纪律（见 [ops-playbook.md](./references/ops-playbook.md)）及本次 EAAR 测试变量；
4. 落盘目录链接。

> 只交付文本，**不代替用户点击发布、不删帖、不操作互动**。
