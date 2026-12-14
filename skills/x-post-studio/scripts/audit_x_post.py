#!/usr/bin/env python3
"""audit_x_post.py — zero-dependency quantitative audit for a single X (Twitter) post draft.

Checks are mapped to xai-org/x-algorithm (b69f594, defaults 2026-12-09) + 4D deep de-AI-writing rules:
  * PROMOTES_REPLIES / SHARES / CLICKS bait   -> head weights zeroed          (FAIL)
  * external URL / hashtag clutter            -> has_url & spam-look          (FAIL/WARN)
  * compliance risk words (NSFW/gore/finance) -> visibility drops             (FAIL)
  * negative-sentiment density                -> NEGATIVE_SENTIMENT x0.30     (WARN/FAIL)
  * [Show more] fold position & length        -> click_dwell 0.385/s          (WARN)
  * opening hook strength / newswire / announcement opener                    (WARN)
  * 4D deep AI-smell (placeholder logic, strawman negation, vague eval,
    promise/mentor tone, overexerted verb, emotion leap, fence-sitting CS,
    translationese, fake precision) & secondary AI-smell                      (WARN/FAIL)
  * sentence rhythm (observe-only, anti-chop), paragraph length, detail density, ending shape
  * jargon density without plain-language anchor (analogy / everyday frame)  (WARN)
  * DPP cosine vs recent posts in x-algo-monitor/data/monitor.db              (FAIL/WARN)

Usage:
  python audit_x_post.py draft.md [--json] [--json-out audit.json] [--db PATH | --no-db]
Exit code: 0 = PASS/WARN, 1 = FAIL, 2 = input error.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

DEFAULT_DB = Path("C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/data/monitor.db")
FOLD_LIMIT = 280  # approximate weighted display budget before [Show more]
DPP_WARN = 0.45
DPP_BLOCK = 0.60

# ---------------------------------------------------------------------------
# Pattern tables
# ---------------------------------------------------------------------------
PROMOTES_REPLIES = [
    r"评论区.{0,6}(扣|打|留|写|发|报|告诉)",
    r"(扣个?|留言|评论|回复).{0,6}(1|666|领|拿|发你|私你|资料)",
    r"(同意|赞同|认同|觉得对)的.{0,6}(点赞|评论|留言|扣)",
    r"欢迎.{0,4}(评论|留言|讨论)",
    r"你(们)?怎么看[？?]?\s*$",
    r"大家(觉得|怎么看)(呢|吗)?[？?]?\s*$",
    r"(求|跪求).{0,2}(评论|点赞|转发|关注)",
]
PROMOTES_SHARES = [
    r"(转发|转推).{0,6}(抽奖|送|领|给你|收藏)",
    r"(快转|赶紧转|转给|分享给).{0,6}(朋友|闺蜜|兄弟|大家|身边)",
    r"互关|互粉|互赞|互评|关我必回|回关|必回关",
]
PROMOTES_CLICKS = [
    r"(点击|点开|戳).{0,4}(查看|展开|看全文|看详情|链接)",
    r"看完.{0,4}(惊呆|沉默|破防|傻眼|哭了)",
    r"你(绝对|永远)想不到",
    r"震惊[！!]|突发[！!]{2,}|重磅炸弹|速看|必看[！!]",
    r"(往下看|看到最后)",
]
COMPLIANCE_RISK = [
    # finance certainty / trading solicitation
    r"稳赚|保本|必涨|包赚|百倍币|千倍币|带单|跟单|喊单|内幕消息|无风险套利",
    # medical certainty
    r"包治|根治|神药|治愈率\s*100",
    # NSFW / soft porn
    r"约炮|裸聊|裸照|色情|成人视频|开房|福利姬|大尺度",
    # gore / self-harm / illegal how-to
    r"血腥|肢解|自杀方法|自残|制毒|炸药配方|翻墙教程|洗钱",
]
NEGATIVE_WORDS = [
    "傻逼", "傻b", "垃圾", "恶心", "去死", "滚蛋", "智障", "脑残", "狗东西",
    "废物", "贱人", "蠢货", "畜生", "人渣", "弱智", "nmsl", "操你",
]
AI_SLOP = [
    r"本质上", r"底层逻辑", r"归根结底", r"总而言之", r"综上所述", r"由此可见",
    r"值得深思", r"引人深思", r"发人深省", r"细思极恐", r"不禁让人", r"某种程度上",
    r"在这个.{1,12}的时代", r"一针见血", r"让我们拭目以待",
    r"你品[，, ]*你细品", r"赋能", r"抓手", r"闭环", r"颗粒度", r"这充分说明",
    r"值得一提的是", r"毋庸置疑", r"不可否认", r"深刻(地)?(揭示|反映)",
]
# Threshold-aware formulaic negation (checked by count & strawman context)
FORMULAIC_NEGATION_RE = re.compile(r"不是[^。！？\n]{1,22}[，,]?\s*而是")

# 4-Dimensional Deep Chinese AI-Smell Detectors (pseudo-human logic & secondary AI-smell)
PLACEHOLDER_LOGIC = [
    r"中间一环", r"最终落点", r"最后要交出去的东西", r"两头都不沾", r"连起来的那条线",
    r"在逻辑上却", r"表面看到的是.{1,18}真正起作用的是",
    r"少数是.{1,14}多数是.{1,14}(真正|决定)",
    r"同样是.{1,10}放到.{1,10}上是一层意思",
]
STRAWMAN_NEGATION = [
    r"没有[^，。！？\n]{1,14}[，, ]*不等于",
    r"别把顺序读反",
    r"不是[^，。！？\n]{1,12}[，, ]*也不是[^，。！？\n]{1,12}",
    r"看似[^，。！？\n]{1,14}实则",
]
ANNOUNCEMENT_OPENER = [
    r"(?:^|\n)(先说结论|就两点|一句话|先分清两层|核心在于|关键在于|总结一下|一步步拆开)[：:，,]",
    r"(?:^|\n)结论先不急着下",
]
VAGUE_EVAL_COMPARE = [
    r"比刚才[稳轻重沉平直]",
    r"比之前那版[稳轻重沉平直]",
    r"(写得|说得)很[平直稳沉]",
    r"这句太直",
]
PROMISE_MENTOR_TONE = [
    r"这账我认", r"我先接住", r"这话我收下了",
    r"睡吧[，, ]*我守着", r"你去[，, ]*我跟", r"我不拦你[，, ]*也不催你",
    r"这句话稳", r"接得漂亮", r"这话我不接",
    r"是别人告诉你的[，, ]*还是你自己想明白的",
]
OVEREXERTED_VERB = [
    r"死死锁住", r"掰开揉碎", r"一刀切开.{0,4}(表象|表面|真相)",
    r"戳人肺管子", r"狠狠砸在.{0,6}(心上|灵魂|认知)",
]
EMOTION_LEAP = [
    r"怕[，, ]*但更怕", r"难过[，, ]*但更多的是", r"累[，, ]*但值得",
    r"不是不[爱想怕恨懂][，, ]*是",
]
FENCE_SITTING_CS = [
    r"取决于你的具体需求", r"各有利弊[，, ]*关键(还是)?看",
    r"既要重视.{1,14}[，, ]*也不能忽视",
    r"你值得(拥有|更好|被)",
]
SECONDARY_AI_SMELL = [
    r"我认[。！!，, ]*(?:这)?不是.{1,16}[，, ]*(?:而)?是",
    r"不是.{1,10}[“\"「]?写[”\"」]?出来的.{0,6}是.{1,10}[“\"「]?长[”\"」]?出来的",
    r"(?:^|\n)(?:我认|我接|行)[。！!]\s*(?:这)?不是",
]
TRANSLATIONESE = [
    r"对于[^，。！？\n]{1,12}来说",
    r"当[^，。！？\n]{2,18}时[，, ]",
    r"(?:^|\n)(?:然而|因此)[，, ]",
    r"基于[^，。！？\n]{1,12}(?:进行|开展|实现)",
]
FAKE_PRECISION_RE = re.compile(r"(?<!\d)\d+\.[1-46-9]\s*秒")

PSYCH_DIRECT = [
    r"我意识到", r"我突然明白", r"我深深地?(感到|觉得)", r"内心五味杂陈", r"心中暗(想|道)",
    r"我不禁", r"让我陷入了沉思", r"我感慨万千",
]
NEWSWIRE_OPENING = r"^(今天|今日|近日|最近|刚刚|据报道|据悉|消息称)?.{0,12}(官宣|宣布|正式发布|发布了|推出了|上线了)"

# Comprehension-cost check: terms a non-technical reader cannot decode in 1.5 seconds.
# (label, regex). English terms use letter boundaries so "tokenize" / "apis" still match sanely.
JARGON_TERMS: List[Tuple[str, str]] = [
    ("Token", r"(?<![A-Za-z])tokens?(?![A-Za-z])"),
    ("API", r"(?<![A-Za-z])apis?(?![A-Za-z])"),
    ("Agent", r"(?<![A-Za-z])agents?(?![A-Za-z])|智能体"),
    ("LLM", r"(?<![A-Za-z])llms?(?![A-Za-z])"),
    ("Prompt", r"(?<![A-Za-z])prompts?(?![A-Za-z])|提示词"),
    ("RAG", r"(?<![A-Za-z])rag(?![A-Za-z])|检索增强"),
    ("MCP", r"(?<![A-Za-z])mcp(?![A-Za-z])"),
    ("SDK/CLI", r"(?<![A-Za-z])(sdk|cli)(?![A-Za-z])"),
    ("GPU/算力", r"(?<![A-Za-z])gpus?(?![A-Za-z])|算力"),
    ("上下文", r"上下文|(?<![A-Za-z])context(?![A-Za-z])"),
    ("微调", r"微调|(?<![A-Za-z])fine-?tun\w*"),
    ("蒸馏/量化", r"蒸馏|模型量化"),
    ("MoE", r"(?<![A-Za-z])moe(?![A-Za-z])|混合专家"),
    ("Embedding", r"(?<![A-Za-z])embeddings?(?![A-Za-z])|向量(库|数据库|检索)"),
    ("推理成本", r"推理(成本|速度|算力)|(?<![A-Za-z])inference(?![A-Za-z])"),
    ("多模态", r"多模态|(?<![A-Za-z])multimodal(?![A-Za-z])"),
    ("参数量", r"参数量|\d+\s*[bB](?![A-Za-z])\s*参数|千亿参数"),
    ("Benchmark", r"(?<![A-Za-z])(benchmark|sota)(?![A-Za-z])|基准测试"),
    ("编排/调度", r"编排|(?<![A-Za-z])orchestrat\w*"),
    ("工作流", r"工作流|(?<![A-Za-z])workflows?(?![A-Za-z])"),
    ("部署", r"本地部署|私有化部署|部署"),
    ("仓库/Star", r"(?<![A-Za-z])(repo|github)(?![A-Za-z])|开源仓库|涨星|\d+\s*(k|万)?\s*star"),
    ("Vibe coding", r"vibe\s*coding"),
    ("VPS/节点", r"(?<![A-Za-z])vps(?![A-Za-z])|服务器节点"),
    ("DeFi/TVL/MEV", r"(?<![A-Za-z])(defi|tvl|mev)(?![A-Za-z])"),
    ("Gas/跨链", r"(?<![A-Za-z])gas(?![A-Za-z])|跨链|预言机|二层网络|(?<![A-Za-z])l2(?![A-Za-z])"),
    ("质押/流动性", r"质押|流动性池|无常损失"),
]
# A "subtitle": analogy markers or everyday frames that translate jargon for a cold reader.
JARGON_ANCHOR_MARKERS = [
    r"相当于", r"就像", r"好比", r"打个比方", r"说白了", r"说人话", r"人话", r"翻译(一下|成|过来)",
    r"换句话说", r"简单说", r"类似于?", r"等于", r"跟.{1,12}(一样|一个样|差不多)",
    r"像.{1,14}(一样|似的|那样)",
]
JARGON_ANCHOR_FRAMES = (
    "账单", "话费", "流量费", "充值", "充会员", "房租", "水电", "工资", "外卖", "网吧", "包时",
    "员工", "实习生", "外包", "保姆", "老板", "开会", "早会", "汇报", "领导", "同事", "甲方",
    "草台班子", "祖宗", "食堂", "菜市场", "快递", "打工", "踢皮球", "火锅", "奶茶",
)
CN_NUM = "一二两三四五六七八九十百千万亿半几"

BOARD_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "ai_news_take": (
        "发布会", "官宣", "发布", "新模型", "开源", "跑分", "融资", "估值", "openai", "anthropic",
        "google", "xai", "grok", "deepmind", "英伟达", "nvidia", "gpt-", "claude", "gemini",
        "大模型", "宣布", "版本", "更新",
    ),
    "ai_absurd": (
        "老板", "同事", "领导", "周报", "加班", "甲方", "需求", "客服", "翻车", "胡说",
        "一本正经", "工位", "打工", "面试", "hr", "开会", "汇报", "实习生",
    ),
    "ai_side_hustle": (
        "生意", "客单价", "月入", "赚了", "下单", "接单", "副业", "订单", "卖家", "买家",
        "闲鱼", "服务费", "收费", "加急", "回头客",
    ),
    "ai_scam_decode": (
        "卖课", "割韭菜", "课程", "训练营", "学员", "体验课", "一键", "躺赚", "回本", "社群",
        "漏斗", "导师", "收割", "引流",
    ),
    "ai_life_hack": (
        "实测", "试了", "让ai", "用ai", "丢给ai", "提示词", "prompt", "合同", "爸妈", "投诉",
        "省了", "步骤", "复盘", "扔给",
    ),
    "crypto_human": (
        "币圈", "btc", "eth", "sol", "合约", "杠杆", "爆仓", "做多", "做空", "k线", "交易所",
        "牛市", "熊市", "山寨", "链上", "仓位", "止损", "加仓", "梭哈", "交易员", "盘面",
    ),
}
BOARD_LABELS = {
    "ai_news_take": "AI 热点人话翻译",
    "ai_absurd": "AI 翻车 / 职场荒诞",
    "ai_side_hustle": "AI 偏门生意 / 猎奇观察",
    "ai_scam_decode": "拆卖课 / 割韭菜套路",
    "ai_life_hack": "普通人土法用 AI 实测",
    "crypto_human": "币圈 / 交易人性",
}


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
def load_draft(path: Path) -> str:
    raw = path.read_text(encoding="utf-8-sig")
    fenced = re.search(r"```(?:text|markdown|md)?\s*\n([\s\S]*?)\n```", raw)
    if fenced:
        raw = fenced.group(1)
    # drop markdown front-matter style headings if the draft starts with "# "
    lines = raw.splitlines()
    while lines and re.match(r"^\s*#{1,6}\s", lines[0]):
        lines.pop(0)
    return "\n".join(lines).strip()


def is_cjk(ch: str) -> bool:
    return ord(ch) > 0x2E7F


def x_weighted_length(text: str) -> int:
    """X twitter-text weighting: CJK/full-width = 2, others = 1, URL = 23."""
    no_url = re.sub(r"https?://\S+", "x" * 23, text)
    return sum(2 if is_cjk(ch) else 1 for ch in no_url)


def display_weight(text: str) -> int:
    """Display fold heuristic (consistent with x-algo-monitor linter): newline costs 16."""
    total = 0
    for ch in text:
        if ch == "\n":
            total += 16
        else:
            total += 2 if is_cjk(ch) else 1
    return total


def fold_preview(text: str, limit: int = FOLD_LIMIT - 20) -> str:
    acc = 0
    out: List[str] = []
    for ch in text:
        step = 16 if ch == "\n" else (2 if is_cjk(ch) else 1)
        if acc + step > limit:
            break
        acc += step
        out.append(ch)
    return "".join(out).strip()


def hanzi_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def split_sentences(text: str) -> List[str]:
    parts = re.split(r"[。！？!?…\n]+", text)
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def paragraphs(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]


def concrete_markers(text: str) -> int:
    nums = re.findall(rf"\d+(?:\.\d+)?|[{CN_NUM}]+(?:块|元|万|分钟|小时|天|个|条|次|年|岁|页|字|秒|点|号|倍|人)", text)
    quotes = re.findall(r"[「“\"][^」”\"]{2,}[」”\"]", text)
    return len(nums) + len(quotes)


# ---------------------------------------------------------------------------
# DPP (TF-IDF n-gram cosine), mirrors x-algo-monitor/src/formulas/dpp_diversity.py
# ---------------------------------------------------------------------------
def _ngrams(text: str) -> Counter:
    norm = re.sub(r"https?://\S+", " ", text or "")
    norm = re.sub(r"[^\w\u4e00-\u9fff]+", "", norm.lower())
    grams: List[str] = []
    for n in (2, 3):
        if len(norm) >= n:
            grams.extend(norm[i : i + n] for i in range(len(norm) - n + 1))
    for word in re.findall(r"[a-z0-9]{2,}", (text or "").lower()):
        grams.append(f"w:{word}")
    return Counter(grams)


def tfidf_cosine(a: str, b: str, corpus: Iterable[str]) -> float:
    ca, cb = _ngrams(a), _ngrams(b)
    if not ca or not cb:
        return 0.0
    docs = [ca, cb] + [c for c in (_ngrams(d) for d in corpus) if c]
    df: Counter = Counter()
    for c in docs:
        df.update(c.keys())
    n = len(docs)

    def vec(c: Counter) -> Dict[str, float]:
        return {k: (1.0 + math.log(tf)) * (math.log((n + 1.0) / (df[k] + 1.0)) + 1.0) for k, tf in c.items()}

    va, vb = vec(ca), vec(cb)
    common = set(va) & set(vb)
    if not common:
        return 0.0
    dot = sum(va[k] * vb[k] for k in common)
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    return max(0.0, min(1.0, dot / (na * nb))) if na and nb else 0.0


def load_recent_posts(db_path: Path, limit: int = 10) -> List[Dict[str, str]]:
    if not db_path.exists():
        return []
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT post_id, text FROM posts WHERE is_original = 1 AND text IS NOT NULL "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            con.close()
        return [{"post_id": str(r[0]), "text": r[1] or ""} for r in rows]
    except sqlite3.Error:
        return []


def jargon_in(text: str) -> List[str]:
    """Distinct jargon labels found in text (case-insensitive)."""
    return [label for label, pat in JARGON_TERMS if re.search(pat, text, re.IGNORECASE)]


def has_plain_anchor(text: str) -> bool:
    """True if the text carries an analogy marker or an everyday frame word (the 'subtitle')."""
    if any(re.search(p, text) for p in JARGON_ANCHOR_MARKERS):
        return True
    return any(w in text for w in JARGON_ANCHOR_FRAMES)


def jargon_report(paras: List[str], preview: str, hz: int) -> Dict[str, Any]:
    """Comprehension-cost scan.

    A paragraph with >= 2 distinct jargon terms is 'anchored' when it, or the paragraph right
    before / after it, carries a plain-language subtitle (analogy marker or everyday frame).
    """
    per_para = [jargon_in(p) for p in paras]
    unanchored: List[Dict[str, Any]] = []
    for idx, terms in enumerate(per_para):
        if len(terms) < 2:
            continue
        window = "\n".join(paras[max(0, idx - 1) : idx + 2])
        if not has_plain_anchor(window):
            unanchored.append({"paragraph": idx + 1, "terms": terms, "snippet": paras[idx][:30]})
    all_terms = sorted({t for terms in per_para for t in terms})
    total_hits = sum(len(t) for t in per_para)
    preview_terms = jargon_in(preview)
    return {
        "terms": all_terms,
        "per_100_hanzi": round(total_hits * 100.0 / hz, 2) if hz else 0.0,
        "unanchored_paragraphs": unanchored,
        "preview_terms": preview_terms,
        "preview_anchored": has_plain_anchor(preview),
    }


def classify_board(text: str) -> str:
    low = text.lower().replace(" ", "")
    scores = {k: sum(1 for w in words if w in low) for k, words in BOARD_KEYWORDS.items()}
    best, score = max(scores.items(), key=lambda kv: kv[1])
    if score > 0:
        return best
    return "ai_absurd" if "ai" in low else "crypto_human"


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
class Auditor:
    def __init__(self) -> None:
        self.issues: List[Dict[str, Any]] = []
        self.score = 100

    def add(self, severity: str, rule: str, message: str, penalty: int) -> None:
        self.issues.append({"severity": severity, "rule": rule, "message": message, "penalty": penalty})
        self.score -= penalty


def audit(text: str, recent: List[Dict[str, str]]) -> Dict[str, Any]:
    a = Auditor()
    raw = text.strip()
    if not raw:
        return {"verdict": "FAIL", "score": 0, "issues": [{"severity": "FAIL", "rule": "EMPTY", "message": "草稿为空", "penalty": 100}]}

    paras = paragraphs(raw)
    sents = split_sentences(raw)
    first_line = paras[0] if paras else raw
    last_para = paras[-1] if paras else raw
    preview = fold_preview(raw)
    wlen = x_weighted_length(raw)
    dlen = display_weight(raw)
    hz = hanzi_count(raw)

    # 1. Bait labels (PROMOTES_*)
    for label, pats, pen in (
        ("PROMOTES_REPLIES", PROMOTES_REPLIES, 35),
        ("PROMOTES_SHARES", PROMOTES_SHARES, 35),
        ("PROMOTES_CLICKS", PROMOTES_CLICKS, 30),
    ):
        for pat in pats:
            m = re.search(pat, raw, re.IGNORECASE | re.MULTILINE)
            if m:
                a.add("FAIL", label, f"命中显式诱饵「{m.group(0)}」→ 触发 {label}，对应权重被清零。改成自然好奇或删掉。", pen)
                break

    # 2. URL / hashtag / mentions
    if re.search(r"https?://\S+|www\.\S+", raw, re.IGNORECASE):
        a.add("FAIL", "HAS_URL", "主帖含外链：外链移到第一条自回复。", 25)
    tags = re.findall(r"#[^\s#]+", raw)
    if len(tags) >= 3:
        a.add("FAIL", "HASHTAG_SPAM", f"{len(tags)} 个 #标签，营销号观感，最多 1 个。", 20)
    elif len(tags) == 2:
        a.add("WARN", "HASHTAG_CLUTTER", "2 个 #标签，建议 0–1 个。", 6)
    mentions = re.findall(r"@\w{2,}", raw)
    if len(mentions) > 2:
        a.add("WARN", "MENTION_CLUTTER", f"@ 了 {len(mentions)} 个账号，容易被当成骚扰式引流。", 6)

    # 3. Compliance risk
    for pat in COMPLIANCE_RISK:
        m = re.search(pat, raw, re.IGNORECASE)
        if m:
            a.add("FAIL", "COMPLIANCE_RISK", f"合规风险词「{m.group(0)}」：可能触发安全标签 / 投资医疗承诺风险，必须改写。", 40)

    # 4. Negative sentiment density
    low = raw.lower()
    neg_hits = [w for w in NEGATIVE_WORDS if w in low]
    if len(neg_hits) >= 4:
        a.add("FAIL", "NEGATIVE_SENTIMENT", f"辱骂/负面词过密（{', '.join(neg_hits[:5])}）：易打 NEGATIVE_SENTIMENT，起飞后 ×0.30。", 25)
    elif len(neg_hits) >= 2:
        a.add("WARN", "NEGATIVE_TONE", f"负面词 {len(neg_hits)} 个（{', '.join(neg_hits)}）：改成黑色幽默白描。", 10)

    # 5. Length & fold
    if hz < 40 and wlen < 120:
        a.add("WARN", "TOO_SHORT", f"篇幅过短（{hz} 个汉字），没有 [Show more]，吃不到点击后停留 0.385/秒。", 10)
    elif FOLD_LIMIT - 60 <= dlen < FOLD_LIMIT:
        a.add("WARN", "ALMOST_FOLD", f"显示权重 {dlen}，差一点触发 [Show more]：再补 1–2 行细节，把包袱压到折叠线后。", 5)
    if hz > 900:
        a.add("WARN", "TOO_LONG", f"{hz} 个汉字偏长：单条帖子建议 ≤ 600 字，超出部分考虑拆自回复。", 8)

    # 6. Opening hook
    if display_weight(first_line) > 150:
        a.add("WARN", "DENSE_OPENING", "首段过长：第 1–2 句后立刻空行，信息流里才扫得完。", 8)
    if re.search(NEWSWIRE_OPENING, first_line, re.IGNORECASE):
        a.add("WARN", "NEWSWIRE_OPENING", "首句像资讯通稿（官宣/发布了…）：换成反差切面、评论区反杀或具体数字开头。", 12)
    hook_signals = concrete_markers(preview) + len(re.findall(r"[？?]", preview))
    if hook_signals == 0:
        a.add("WARN", "WEAK_HOOK", "折叠线前没有数字、原话或问题：缺少急刹点，1.5 秒内难以让人停下。", 10)

    # 7. AI slop, 4D deep pseudo-human logic, secondary AI-smell & direct psychology
    slop_hits = []
    for pat in AI_SLOP:
        m = re.search(pat, raw)
        if m:
            slop_hits.append(m.group(0)[:16])
    if slop_hits:
        a.add("WARN", "AI_SLOP", f"AI 腔/说教词：{'、'.join(slop_hits[:6])}。改成大白话或具体动作。", min(24, 6 * len(slop_hits)))

    neg_formula_hits = [m.group(0)[:20] for m in FORMULAIC_NEGATION_RE.finditer(raw)]
    if len(neg_formula_hits) >= 2:
        a.add("FAIL", "FORMULAIC_NEGATION", f"短帖内高频「不是…而是…」（{len(neg_formula_hits)} 处：{'、'.join(neg_formula_hits[:3])}）：典型 AI 翻案腔，改为直接陈述事实。", 20)
    elif len(neg_formula_hits) == 1:
        a.add("WARN", "FORMULAIC_NEGATION", f"出现「{neg_formula_hits[0]}」：核查是否在和空气辩论（虚空立靶），若非针对真实误解建议直说。", 4)

    deep_ai_hits: Dict[str, List[str]] = {}
    for code, sev, pen, pats, tip in (
        ("SECONDARY_AI_SMELL", "FAIL", 25, SECONDARY_AI_SMELL, "命中二次 AI 味（短句表态+否定旧说法+抛新定义）：严禁把作文腔换成装酷短句模板，改回平实自然表达。"),
        ("PLACEHOLDER_LOGIC", "WARN", 10, PLACEHOLDER_LOGIC, "占位符逻辑句（抽象关系词空转）：拆掉概念骨架，换成具体事件、原话或可验证数字。"),
        ("STRAWMAN_NEGATION", "WARN", 8, STRAWMAN_NEGATION, "翻案腔/虚空立靶（反驳没人说过的观点）：删掉假靶子，直接说你的观察。"),
        ("ANNOUNCEMENT_OPENER", "WARN", 8, ANNOUNCEMENT_OPENER, "预告式开头（先报数/先喊口号）：删掉起手式，直接扔具体画面或事实。"),
        ("VAGUE_EVAL_COMPARE", "WARN", 6, VAGUE_EVAL_COMPARE, "单字质感评价/无参照比较：说清具体差在哪，不要端着评价。"),
        ("PROMISE_MENTOR_TONE", "WARN", 10, PROMISE_MENTOR_TONE, "承诺腔/陪伴腔/导师爹味（居高临下点评措辞）：平视读者，只对内容反应。"),
        ("OVEREXERTED_VERB", "WARN", 8, OVEREXERTED_VERB, "重动词配抽象宾语用力过猛：换回日常准确动词（如讲清楚/吸引/看穿）。"),
        ("EMOTION_LEAP", "WARN", 8, EMOTION_LEAP, "情绪跳步（刚承认情绪立刻自我解剖升华）：留出真实停顿、别扭或自嘲。"),
        ("FENCE_SITTING_CS", "WARN", 10, FENCE_SITTING_CS, "完美端水/客服话术：会彻底杀死 quote(5.0) 与 reply(5.0) 讨论空间，亮明清晰立场并留毛边。"),
    ):
        found = []
        for pat in pats:
            for m in re.finditer(pat, raw):
                found.append(m.group(0).strip()[:20])
        if found:
            uniq_found = list(dict.fromkeys(found))
            deep_ai_hits[code] = uniq_found
            a.add(sev, code, f"{code}（{'、'.join(uniq_found[:4])}）— {tip}", pen)

    trans_found = []
    for pat in TRANSLATIONESE:
        for m in re.finditer(pat, raw):
            trans_found.append(m.group(0).strip()[:18])
    if len(trans_found) >= 2:
        deep_ai_hits["TRANSLATIONESE"] = list(dict.fromkeys(trans_found))
        a.add("WARN", "TRANSLATIONESE", f"翻译腔/书面路标偏密（{'、'.join(deep_ai_hits['TRANSLATIONESE'][:4])}）：改回中文自然语序。", 6)

    fake_prec = [m.group(0) for m in FAKE_PRECISION_RE.finditer(raw)]
    if fake_prec:
        deep_ai_hits["FAKE_PRECISION"] = fake_prec
        a.add("WARN", "FAKE_PRECISION", f"疑似失真精度数字（{'、'.join(fake_prec[:3])}）：除非有真实计时来源，否则改为日常表述（两三秒/一两秒），切忌编造精确假细节。", 4)

    psych_hits = [re.search(p, raw).group(0) for p in PSYCH_DIRECT if re.search(p, raw)]
    if psych_hits:
        a.add("WARN", "PSYCH_DIRECT", f"心理直白：{'、'.join(psych_hits)}。用动作或原话代替。", min(12, 4 * len(psych_hits)))

    # 8. Paragraph length
    long_paras = [p for p in paras if hanzi_count(p) > 95]
    if long_paras:
        a.add("WARN", "LONG_PARAGRAPH", f"{len(long_paras)} 段超过 95 个汉字（手机上超过 4 行）：拆成短段。", min(12, 4 * len(long_paras)))

    # 9. Rhythm variety (observe-only: never instruct forced sentence chopping -> spawns secondary AI-smell)
    lens = [len(s) for s in sents]
    cv = None
    if len(lens) >= 6:
        mean = statistics.mean(lens)
        cv = statistics.pstdev(lens) / mean if mean else 0.0
        if cv < 0.28:
            a.add("WARN", "MONOTONE_RHYTHM_OBSERVE", f"句长偏均匀（变异系数 {cv:.2f}，仅作观察）：排查是否连续套用同一句式骨架；切忌为凑方差强行砍成装酷短句（易长出二次 AI 味）。", 2)

    # 10. Concrete detail density
    detail = concrete_markers(raw)
    if detail < 2:
        a.add("WARN", "LOW_DETAIL", "具体细节不足（数字/原话 < 2 处）：读者会觉得是编的或在空谈。", 8)

    # 11. Ending shape
    q_last = len(re.findall(r"[？?]", last_para))
    if q_last > 1:
        a.add("WARN", "MULTI_QUESTION_ENDING", "结尾连续多个问题：只留 1 个 3 秒能答的问题。", 5)
    if re.search(r"(总之|总的来说|最后想说|希望大家|共勉)", last_para):
        a.add("WARN", "PREACHY_ENDING", "结尾说教/总结腔：换成反转补刀、冷幽默定格或一句通透话。", 8)
    emojis = re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", raw)
    if len(emojis) > 3:
        a.add("WARN", "EMOJI_CLUTTER", f"{len(emojis)} 个 emoji：营销号观感，最多 1–2 个。", 5)
    if len(re.findall(r"[！!]", raw)) > 3:
        a.add("WARN", "EXCLAMATION_CLUTTER", "感叹号过多：情绪靠内容，不靠标点。", 4)

    # 12. Comprehension cost: jargon without a plain-language "subtitle"
    jr = jargon_report(paras, preview, hz)
    if len(jr["preview_terms"]) >= 2 and not jr["preview_anchored"]:
        a.add(
            "WARN",
            "JARGON_HOOK",
            f"折叠线前堆了 {len(jr['preview_terms'])} 个术语（{'、'.join(jr['preview_terms'])}）却没配人话："
            "1.5 秒内外行看不懂就不会点赞。前两段只留 1 个术语，或配一个生活类比。",
            8,
        )
    if jr["unanchored_paragraphs"]:
        hits = "；".join(
            f"第{u['paragraph']}段（{'、'.join(u['terms'])}）" for u in jr["unanchored_paragraphs"][:3]
        )
        a.add(
            "WARN",
            "JARGON_DENSE",
            f"术语扎堆但没有「字幕」：{hits}。给每个术语配一句类比或生活场景"
            "（Token→话费、API 额度→充值卡、Agent→外包员工），放在本段或相邻段。",
            min(12, 4 * len(jr["unanchored_paragraphs"])),
        )
    if jr["per_100_hanzi"] >= 4.0 and not jr["unanchored_paragraphs"] and hz >= 80:
        a.add(
            "WARN",
            "JARGON_HEAVY",
            f"全文术语密度 {jr['per_100_hanzi']}/百字偏高（{'、'.join(jr['terms'][:6])}）："
            "即使都配了类比，读者也会累，砍掉不影响笑点的术语。",
            5,
        )

    # 13. DPP collision
    dpp = {"max_cosine": 0.0, "closest_post_id": None, "closest_snippet": None, "diversity_factor": 1.0, "compared": len(recent)}
    corpus = [p["text"] for p in recent]
    for p in recent:
        cos = tfidf_cosine(raw, p["text"], corpus)
        if cos > dpp["max_cosine"]:
            dpp.update(max_cosine=round(cos, 4), closest_post_id=p["post_id"], closest_snippet=p["text"].replace("\n", " ")[:40])
    dpp["diversity_factor"] = round(1.0 - dpp["max_cosine"] ** 2, 4)
    if dpp["max_cosine"] >= DPP_BLOCK:
        a.add("FAIL", "DPP_COLLISION", f"与近期帖 {dpp['closest_post_id']} 高度相似（cos={dpp['max_cosine']:.2f}）：换切入角度。", 30)
    elif dpp["max_cosine"] >= DPP_WARN:
        a.add("WARN", "DPP_SIMILAR", f"与近期帖 {dpp['closest_post_id']} 较相似（cos={dpp['max_cosine']:.2f}）：换句式或结构。", 10)

    score = max(0, min(100, a.score))
    if any(i["severity"] == "FAIL" for i in a.issues):
        verdict = "FAIL"
    elif any(i["severity"] == "WARN" for i in a.issues):
        verdict = "WARN"
    else:
        verdict = "PASS"

    board = classify_board(raw)
    return {
        "verdict": verdict,
        "score": score,
        "board": board,
        "board_label": BOARD_LABELS[board],
        "metrics": {
            "hanzi": hz,
            "x_weighted_length": wlen,
            "display_weight": dlen,
            "likely_show_more": dlen >= FOLD_LIMIT,
            "paragraphs": len(paras),
            "sentences": len(sents),
            "sentence_len_cv": round(cv, 3) if cv is not None else None,
            "concrete_markers": detail,
            "negative_hits": neg_hits,
            "jargon_terms": jr["terms"],
            "jargon_per_100_hanzi": jr["per_100_hanzi"],
            "jargon_unanchored_paragraphs": [u["paragraph"] for u in jr["unanchored_paragraphs"]],
            "deep_ai_hits": deep_ai_hits,
        },
        "fold_preview": preview,
        "dpp": dpp,
        "issues": a.issues,
    }


def render(report: Dict[str, Any]) -> str:
    m = report.get("metrics", {})
    icon = {"PASS": "✅", "WARN": "🟡", "FAIL": "🔴"}.get(report["verdict"], "")
    out = [
        f"=== X 帖子量化审计: {icon} {report['verdict']} ({report['score']}/100) ===",
        f"板块: {report.get('board_label', '-')} | 汉字 {m.get('hanzi')} | X 加权 {m.get('x_weighted_length')} | "
        f"显示权重 {m.get('display_weight')} | 折叠: {'是' if m.get('likely_show_more') else '否'}",
        f"段落 {m.get('paragraphs')} | 句子 {m.get('sentences')} | 句长变异 {m.get('sentence_len_cv')} | 具体细节 {m.get('concrete_markers')}",
        f"理解成本: 术语 {len(m.get('jargon_terms') or [])} 个 "
        f"({'、'.join(m.get('jargon_terms') or []) or '无'}) | 密度 {m.get('jargon_per_100_hanzi')}/百字 | "
        f"无字幕段落 {m.get('jargon_unanchored_paragraphs') or '无'}",
    ]
    dpp = report.get("dpp") or {}
    out.append(
        f"DPP: 对比 {dpp.get('compared', 0)} 条近期帖, 最大 cos={dpp.get('max_cosine', 0):.4f} "
        f"(保留系数 {dpp.get('diversity_factor', 1):.4f})"
    )
    issues = report.get("issues", [])
    if issues:
        out.append("--- 问题清单 ---")
        for i in issues:
            out.append(f"  [{i['severity']}] {i['rule']} (-{i['penalty']}): {i['message']}")
    else:
        out.append("✅ 全部硬指标通过")
    out.append("--- 折叠线前预览 ---")
    out.append(report.get("fold_preview", ""))
    return "\n".join(out)


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Quantitative audit for a single X post draft.")
    ap.add_argument("draft", help="Path to draft.md / .txt (UTF-8)")
    ap.add_argument("--json", action="store_true", help="Print JSON instead of human report")
    ap.add_argument("--json-out", help="Also write JSON report to this path")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="x-algo-monitor SQLite DB for DPP comparison")
    ap.add_argument("--no-db", action="store_true", help="Skip DPP comparison")
    ap.add_argument("--recent", type=int, default=10, help="How many recent posts to compare (default 10)")
    args = ap.parse_args(argv)

    path = Path(args.draft)
    if not path.exists():
        print(f"ERROR: draft not found: {path}", file=sys.stderr)
        return 2
    text = load_draft(path)
    recent = [] if args.no_db else load_recent_posts(Path(args.db), args.recent)
    # never compare the draft against an identical already-published copy of itself
    recent = [p for p in recent if p["text"].strip() != text.strip()]
    report = audit(text, recent)
    report["draft_path"] = str(path)

    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))
    return 1 if report["verdict"] == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
