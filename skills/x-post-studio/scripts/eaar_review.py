#!/usr/bin/env python3
"""eaar_review.py — EAAR (Experiment -> Assess -> Adapt -> Repeat) tracker & own-winner recipe extractor.

Combines:
  1. Actual post performance from x-algo-monitor/data/monitor.db (posts + latest snapshots)
  2. Structured single-variable experiment logs in posts/_eaar/experiments.jsonl

Core principles:
  * Never guess baselines: if < 3 aged posts exist, explicitly flag insufficient_baseline.
  * Measure every post against YOUR OWN account's median (views / likes / like_rate) to spot own outliers.
  * Cluster winners side-by-side by board / show_more / hook / format / angle / test_variable so winning recipes can be repeated deliberately.

Usage:
  python eaar_review.py review [--db PATH] [--log PATH] [--min-age-hours 2] [--markdown] [--output FILE] [--json]
  python eaar_review.py log --board ai_absurd --hook 荒诞白描 --format 竖屏短段 --angle 职场反差 --test-var "结尾改冷幽默定格" [--post-dir PATH] [--post-id ID] [--ending 冷幽默定格] [--outlier-ref URL] [--notes "..."]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB = Path("C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/data/monitor.db")
DEFAULT_LOG = Path("C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/posts/_eaar/experiments.jsonl")

BOARD_LABELS = {
    "ai_news_take": "AI 热点人话翻译",
    "ai_absurd": "AI 翻车 / 职场荒诞",
    "ai_side_hustle": "AI 偏门生意 / 猎奇观察",
    "ai_scam_decode": "拆卖课 / 割韭菜套路",
    "ai_life_hack": "普通人土法用 AI 实测",
    "crypto_human": "币圈 / 交易人性",
}

CN_NUM = "一二两三四五六七八九十百千万亿半几"


def emit_utf8(text: str) -> None:
    if os.name == "nt":
        sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
    else:
        print(text)


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def hanzi_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text or ""))


def concrete_count(text: str) -> int:
    t = text or ""
    nums = re.findall(rf"\d+(?:\.\d+)?|[{CN_NUM}]+(?:块|元|万|分钟|小时|天|个|条|次|年|岁|页|字|秒|点|号|倍|人)", t)
    quotes = re.findall(r"[「“\"][^」”\"]{2,}[」”\"]", t)
    return len(nums) + len(quotes)


def has_question_ending(text: str) -> bool:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return bool(lines and ("？" in lines[-1] or "?" in lines[-1]))


def load_experiments(log_path: Path) -> List[Dict[str, Any]]:
    if not log_path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def load_db_posts(db_path: Path, limit: int = 100) -> List[Dict[str, Any]]:
    if not db_path.exists():
        return []
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            """
            SELECT p.post_id, p.url, p.created_at, p.text, p.topic, p.has_show_more, p.has_url, p.last_state,
                   s.captured_at, s.views, s.likes, s.replies, s.reposts, s.quotes, s.bookmarks,
                   s.cold_start_mu, s.popular_quality, s.value_index
            FROM posts p
            LEFT JOIN snapshots s ON s.id = (
                SELECT s2.id FROM snapshots s2
                WHERE s2.post_id = p.post_id
                ORDER BY s2.captured_at DESC, s2.id DESC
                LIMIT 1
            )
            WHERE p.is_original = 1
            ORDER BY p.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        con.close()
    return [dict(r) for r in rows]


def build_review(db_path: Path, log_path: Path, min_age_hours: float = 2.0, limit: int = 100) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    posts = load_db_posts(db_path, limit=limit)
    exps = load_experiments(log_path)

    exp_by_id = {str(e["post_id"]): e for e in exps if e.get("post_id")}
    aged_posts: List[Dict[str, Any]] = []
    skipped_too_young = 0

    for p in posts:
        created = parse_iso(p.get("created_at"))
        age_h = (now - created).total_seconds() / 3600.0 if created else 999.0
        if age_h < min_age_hours:
            skipped_too_young += 1
            continue
        views = int(p.get("views") or 0)
        likes = int(p.get("likes") or 0)
        replies = int(p.get("replies") or 0)
        reposts = int(p.get("reposts") or 0)
        quotes = int(p.get("quotes") or 0)
        like_rate = round(likes / views, 4) if views > 0 else 0.0
        exp = exp_by_id.get(str(p["post_id"]), {})
        txt = p.get("text") or ""
        aged_posts.append({
            "post_id": str(p["post_id"]),
            "created_at": p.get("created_at", ""),
            "age_hours": round(age_h, 1),
            "board": exp.get("board") or p.get("topic") or "unknown",
            "has_show_more": bool(p.get("has_show_more")),
            "hanzi": hanzi_count(txt),
            "concrete_markers": concrete_count(txt),
            "question_ending": has_question_ending(txt),
            "hook": exp.get("hook") or "",
            "format": exp.get("format") or "",
            "angle": exp.get("angle") or "",
            "test_variable": exp.get("test_variable") or "",
            "ending": exp.get("ending") or "",
            "views": views,
            "likes": likes,
            "replies": replies,
            "reposts": reposts,
            "quotes": quotes,
            "like_rate": like_rate,
            "value_index": round(float(p["value_index"]), 3) if p.get("value_index") is not None else None,
            "state": p.get("last_state") or "",
            "snippet": txt.replace("\n", " ").strip()[:56],
        })

    if len(aged_posts) < 3:
        return {
            "status": "INSUFFICIENT_BASELINE",
            "message": f"满 {min_age_hours}h 的原创帖仅 {len(aged_posts)} 条（至少需要 3 条才计算自身中位数，绝不瞎猜）。",
            "aged_count": len(aged_posts),
            "skipped_too_young": skipped_too_young,
            "logged_experiments": len(exps),
        }

    med_views = statistics.median([p["views"] for p in aged_posts])
    med_likes = statistics.median([p["likes"] for p in aged_posts])
    med_lr = statistics.median([p["like_rate"] for p in aged_posts])

    for p in aged_posts:
        p["views_x_med"] = round(p["views"] / med_views, 2) if med_views > 0 else None
        p["likes_x_med"] = round(p["likes"] / med_likes, 2) if med_likes > 0 else None
        is_outlier = (p["views_x_med"] is not None and p["views_x_med"] >= 3.0) or (
            p["likes_x_med"] is not None and p["likes_x_med"] >= 3.0
        )
        p["tier"] = (
            "MEGA_10X"
            if (p["views_x_med"] or 0) >= 10.0 or (p["likes_x_med"] or 0) >= 10.0
            else "STRONG_5X"
            if (p["views_x_med"] or 0) >= 5.0 or (p["likes_x_med"] or 0) >= 5.0
            else "WINNER_3X"
            if is_outlier
            else "BASELINE"
        )

    winners = sorted(
        aged_posts,
        key=lambda x: ((x["views_x_med"] or 0.0) + (x["likes_x_med"] or 0.0), x["likes"], x["views"]),
        reverse=True,
    )

    def group_stats(key_fn) -> List[Dict[str, Any]]:
        buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for p in aged_posts:
            k = key_fn(p)
            if k:
                buckets[k].append(p)
        out = []
        for k, items in buckets.items():
            out.append({
                "key": k,
                "count": len(items),
                "median_views": round(statistics.median([i["views"] for i in items]), 1),
                "median_likes": round(statistics.median([i["likes"] for i in items]), 1),
                "median_like_rate": round(statistics.median([i["like_rate"] for i in items]), 4),
                "winners_3x": sum(1 for i in items if i["tier"] != "BASELINE"),
            })
        return sorted(out, key=lambda r: (r["median_likes"], r["median_views"]), reverse=True)

    by_board = group_stats(lambda p: BOARD_LABELS.get(p["board"], p["board"]))
    by_show_more = group_stats(lambda p: "有[Show more]折叠" if p["has_show_more"] else "短帖无折叠")
    by_question = group_stats(lambda p: "问句收尾" if p["question_ending"] else "陈述/反转收尾")
    by_detail = group_stats(lambda p: "细节≥2处" if p["concrete_markers"] >= 2 else "细节<2处")
    by_hook = group_stats(lambda p: p["hook"])
    by_angle = group_stats(lambda p: p["angle"])
    by_test_var = group_stats(lambda p: p["test_variable"])

    own_outliers = [p for p in winners if p["tier"] != "BASELINE"]
    top_slice = own_outliers[:5] if own_outliers else winners[:5]

    return {
        "status": "OK",
        "generated_at": now.isoformat(),
        "aged_count": len(aged_posts),
        "skipped_too_young": skipped_too_young,
        "logged_experiments": len(exps),
        "matched_experiments": sum(1 for p in aged_posts if p["hook"] or p["test_variable"]),
        "baseline": {
            "median_views": round(med_views, 1),
            "median_likes": round(med_likes, 1),
            "median_like_rate": round(med_lr, 4),
        },
        "own_outliers_count": len(own_outliers),
        "top_winners": top_slice,
        "comparisons": {
            "by_board": by_board,
            "by_show_more": by_show_more,
            "by_question_ending": by_question,
            "by_concrete_detail": by_detail,
            "by_hook": by_hook,
            "by_angle": by_angle,
            "by_test_variable": by_test_var,
        },
        "unlinked_experiments": [e for e in exps if not e.get("post_id")][-10:],
    }


def render_markdown(rep: Dict[str, Any]) -> str:
    if rep["status"] != "OK":
        return f"# X 发帖 EAAR 复盘报告\n\n- 状态：`{rep['status']}`\n- 说明：{rep.get('message', '')}\n"

    b = rep["baseline"]
    lines = [
        "# X 发帖 EAAR 科学复盘报告（Own-Winner Recipe）",
        "",
        f"- **统计样本**：{rep['aged_count']} 条已满观察期原创帖（跳过未满观察期 {rep['skipped_too_young']} 条；已关联实验日志 {rep['matched_experiments']}/{rep['logged_experiments']} 条）",
        f"- **自身基线中位数**：浏览 `{b['median_views']}` ｜ 点赞 `{b['median_likes']}` ｜ 点赞率 `{b['median_like_rate']:.2%}`",
        f"- **自身黑马帖（≥3x 中位数）**：`{rep['own_outliers_count']}` 条",
        "",
        "## 一、你的高分帖并排对照（找共同配方）",
        "| 层级 | 浏览 (倍) | 赞 (倍) | 赞率 | 折叠 | 板块 | 钩子/实验变量 | 文本摘要 |",
        "| :--- | :---: | :---: | :---: | :---: | :--- | :--- | :--- |",
    ]
    for p in rep["top_winners"]:
        vx = f"{p['views']}({p['views_x_med']}x)" if p["views_x_med"] is not None else str(p["views"])
        lx = f"{p['likes']}({p['likes_x_med']}x)" if p["likes_x_med"] is not None else str(p["likes"])
        hook_var = " / ".join(x for x in (p["hook"], p["test_variable"]) if x) or "-"
        lines.append(
            f"| {p['tier']} | {vx} | {lx} | {p['like_rate']:.1%} | {'是' if p['has_show_more'] else '否'} | "
            f"{BOARD_LABELS.get(p['board'], p['board'])} | {hook_var} | {p['snippet']} |"
        )

    def add_group(title: str, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            return
        lines.extend(["", f"## {title}", "| 分组 | 篇数 | 中位浏览 | 中位点赞 | 中位赞率 | ≥3x黑马数 |", "| :--- | :---: | :---: | :---: | :---: | :---: |"])
        for r in rows:
            lines.append(
                f"| {r['key']} | {r['count']} | {r['median_views']} | {r['median_likes']} | {r['median_like_rate']:.2%} | {r['winners_3x']} |"
            )

    comp = rep["comparisons"]
    add_group("二、按内容板块对照", comp["by_board"])
    add_group("三、折叠长帖 vs 短帖对照", comp["by_show_more"])
    add_group("四、具体细节密度对照", comp["by_concrete_detail"])
    add_group("五、收尾形态对照", comp["by_question_ending"])
    add_group("六、单变量实验与钩子对照（来自 experiments.jsonl）", comp["by_hook"] + comp["by_test_variable"])

    if rep["unlinked_experiments"]:
        lines.extend(["", "## 待绑定 post_id 的实验记录（发帖后补填 post_id 即可自动归因）"])
        for e in rep["unlinked_experiments"]:
            lines.append(f"- `{e.get('date', '')}` | `{e.get('board', '')}` | 钩子:`{e.get('hook', '')}` | 测试变量:`{e.get('test_variable', '')}` | 目录:`{e.get('post_dir', '')}`")

    lines.extend([
        "",
        "## 下一步 EAAR 执行动作",
        "1. **Repeat（复制赢家配方）**：挑出上方 `≥3x` 黑马帖共有的 `[板块 + 折叠形态 + 钩子式]`，下周至少安排 2 条同配方、不同具体事件的新帖验证可重复性。",
        "2. **Experiment（单变量测试）**：每次新帖只动 **1 个变量**（例如固定板块和折叠长度，只换结尾形态或只换钩子式），发完用 `eaar_review.py log` 记账。",
    ])
    return "\n".join(lines)


def cmd_log(args: argparse.Namespace) -> int:
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "date": datetime.now(timezone.utc).isoformat(),
        "post_id": args.post_id or "",
        "post_dir": args.post_dir or "",
        "board": args.board,
        "hook": args.hook,
        "format": args.format,
        "angle": args.angle,
        "test_variable": args.test_var,
        "ending": args.ending or "",
        "outlier_ref": args.outlier_ref or "",
        "notes": args.notes or "",
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    emit_utf8(json.dumps({"ok": True, "logged_to": str(log_path), "entry": entry}, ensure_ascii=False, indent=2))
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    rep = build_review(Path(args.db), Path(args.log), min_age_hours=args.min_age_hours, limit=args.limit)
    out = json.dumps(rep, ensure_ascii=False, indent=2) if args.json else render_markdown(rep)
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(out + "\n", encoding="utf-8")
    emit_utf8(out)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="EAAR scientific testing logger and own-winner recipe analyzer for X.")
    sub = ap.add_subparsers(dest="cmd")

    p_rev = sub.add_parser("review", help="Analyze monitor.db + experiments.jsonl to extract own winning recipes")
    p_rev.add_argument("--db", default=str(DEFAULT_DB))
    p_rev.add_argument("--log", default=str(DEFAULT_LOG))
    p_rev.add_argument("--min-age-hours", type=float, default=2.0)
    p_rev.add_argument("--limit", type=int, default=100)
    p_rev.add_argument("--markdown", action="store_true", help="Output Markdown (default unless --json)")
    p_rev.add_argument("--json", action="store_true", help="Output JSON")
    p_rev.add_argument("--output", help="Optional output file path")

    p_log = sub.add_parser("log", help="Append one single-variable experiment record")
    p_log.add_argument("--log", default=str(DEFAULT_LOG))
    p_log.add_argument("--post-id", default="", help="Published X post_id (optional before posting)")
    p_log.add_argument("--post-dir", default="", help="Draft folder path")
    p_log.add_argument("--board", required=True, help="Content board code (e.g. ai_absurd)")
    p_log.add_argument("--hook", required=True, help="Hook formula (one short label)")
    p_log.add_argument("--format", required=True, help="Format (e.g. 折叠长帖/短帖/Quote复投)")
    p_log.add_argument("--angle", required=True, help="Angle (one short label)")
    p_log.add_argument("--test-var", required=True, help="The SINGLE variable tested in this post")
    p_log.add_argument("--ending", default="", help="Ending formula")
    p_log.add_argument("--outlier-ref", default="", help="Optional reference outlier URL")
    p_log.add_argument("--notes", default="")

    args = ap.parse_args(argv)
    if args.cmd == "log":
        return cmd_log(args)
    if args.cmd is None:
        args = p_rev.parse_args([])
    return cmd_review(args)


if __name__ == "__main__":
    raise SystemExit(main())
