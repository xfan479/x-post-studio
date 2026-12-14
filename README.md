# X 发帖工作室（x-post-studio）

为 X（Twitter）中文 AI / Crypto 蓝标池生产「过审才交付」的单条帖子。

## 组成
| 组件 | 作用 |
| :--- | :--- |
| `skills/x-post-studio/SKILL.md` | SOP 1.1 全链路：指挥灯 → 热点 → 小号 Outlier 筛选与共识聚类 → 单变量选题 → 门禁 1 → 正文 → 审计 → 门禁 2 → 交付与 EAAR 复盘 |
| `agents/x-post-editor.md` | 独立毒舌盲审子代理：门禁 1（30 分，≥24）/ 门禁 2（100 分，≥85，四维深层去 AI 味、防二次 AI 味与合规一票否决） |
| `scripts/audit_x_post.py` | 零依赖量化审计：诱饵清零、外链标签、合规词、负面密度、折叠线、钩子、四维深层 AI 味与二次 AI 味拦截、术语字幕、DPP 查重 |
| `scripts/fetch_ai_hot.mjs` | ego-browser 抓 X 中英文 AI 热帖（自动剔除推广帖，输出赞曝比与互动率） |
| `scripts/find_outliers.mjs` | ego-browser 中小号（≤2 万粉）Outlier 筛选器：按自身中位浏览筛 `≥5x/10x` 异常爆款，样本不足绝不瞎猜 |
| `scripts/eaar_review.py` | EAAR 单变量实验记账（`log`）与基于 `monitor.db` 的自身赢家配方复盘（`review`） |
| `rules/AGENTS.md` | 交付门禁、小号对标、EAAR 记账、防二次 AI 味、发帖节奏与合规红线 |

## 依赖
- Python 3.10+（仅标准库）
- 可选：`x-algo-monitor`（`C:\Users\Administrator\.gemini\antigravity\scratch\x-algo-monitor`）提供指挥灯与 DPP 历史帖
- 可选：ego-browser（已登录 X）用于热点雷达

## 快速使用
```powershell
python "C:\Users\Administrator\.gemini\config\plugins\x-post-studio\skills\x-post-studio\scripts\audit_x_post.py" draft.md
```
