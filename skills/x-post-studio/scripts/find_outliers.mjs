// find_outliers.mjs — 小号 Outlier 筛选器（ego-browser v2.x）
// 核心法则：不学大号靠粉丝基本盘出的热帖，专找中小号（默认 ≤ 20,000 粉）跑出 ≥ 5x / 10x 自身中位浏览量的异常爆款（Outlier），
// 并严格执行「样本不足（<5 条可见原创浏览）绝不瞎猜、剔除推广帖、统计多次跑出次数排运气」。
//
// 用法（Windows PowerShell）：
//   ego-browser nodejs -e "await import('file:///C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/find_outliers.mjs')"
//
// 可选配置 posts/_hot/outlier_job.json：
//   {
//     "source_json": "C:/.../ai_hot_20261214-1100.json", // 默认自动选 posts/_hot/ 下最新的 ai_hot_*.json
//     "handles": ["some_small_acct"],                    // 可选：直接指定待测作者 handle
//     "max_followers": 20000,                            // 小号上限（默认 20000；设为 0 不限）
//     "max_authors": 10,                                 // 单次最多巡检作者数（防过慢/限频）
//     "min_posts_for_median": 5,                         // 计算中位数最低有效原创帖数（不足则跳过绝不瞎猜）
//     "breakout_multiplier": 5.0,                        // 破圈线（默认 5x）
//     "strong_multiplier": 10.0,                         // 强 Outlier 线（默认 10x）
//     "scrolls_per_profile": 3
//   }

const fs = await import("node:fs/promises");
const path = await import("node:path");

const HOT_DIR = "C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/posts/_hot";
const JOB_PATH = `${HOT_DIR}/outlier_job.json`;

await fs.mkdir(HOT_DIR, { recursive: true });

let job = {};
try {
  job = JSON.parse(await fs.readFile(JOB_PATH, "utf8"));
} catch {
  job = {};
}

const maxFollowers = Number(job.max_followers ?? 20000);
const maxAuthors = Number(job.max_authors ?? 10);
const minPostsForMedian = Number(job.min_posts_for_median ?? 5);
const breakoutMult = Number(job.breakout_multiplier ?? 5.0);
const strongMult = Number(job.strong_multiplier ?? 10.0);
const scrollsPerProfile = Number(job.scrolls_per_profile ?? 3);

const parseCount = (s) => {
  if (!s) return null;
  const cleaned = String(s).replace(/,/g, "").trim();
  const m = cleaned.match(/([\d.]+)\s*(万|千|亿|K|M|B|k|m|b)?/);
  if (!m) return null;
  let n = parseFloat(m[1]);
  if (Number.isNaN(n)) return null;
  const unit = m[2] || "";
  if (unit === "亿") n *= 100000000;
  else if (unit === "万") n *= 10000;
  else if (unit === "千" || unit === "K" || unit === "k") n *= 1000;
  else if (unit === "M" || unit === "m") n *= 1000000;
  else if (unit === "B" || unit === "b") n *= 1000000000;
  return Math.round(n);
};

const median = (nums) => {
  const arr = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(arr.length / 2);
  return arr.length % 2 ? arr[mid] : (arr[mid - 1] + arr[mid]) / 2;
};

async function findLatestHotJson() {
  const entries = await fs.readdir(HOT_DIR);
  const files = entries.filter((f) => /^ai_hot_.*\.json$/.test(f)).sort().reverse();
  return files.length ? path.join(HOT_DIR, files[0]) : null;
}

// 1. Resolve candidate authors
const candidates = new Map(); // handle -> { handle, seed_urls: [] }
if (Array.isArray(job.handles) && job.handles.length) {
  for (const h of job.handles) {
    const clean = String(h).replace(/^@/, "").trim();
    if (clean) candidates.set(clean.toLowerCase(), { handle: clean, seed_urls: [] });
  }
}

let sourceJsonPath = job.source_json || (candidates.size === 0 ? await findLatestHotJson() : null);
if (sourceJsonPath) {
  try {
    const raw = JSON.parse(await fs.readFile(sourceJsonPath, "utf8"));
    const items = Array.isArray(raw.items) ? raw.items : [];
    // Prioritize items with higher like_rate / views efficiency first instead of only mega-KOL raw likes
    const ranked = [...items].sort((a, b) => {
      const ea = a.engage_rate ?? (a.views > 0 ? a.likes / a.views : 0);
      const eb = b.engage_rate ?? (b.views > 0 ? b.likes / b.views : 0);
      return eb - ea || (b.likes || 0) - (a.likes || 0);
    });
    for (const it of ranked) {
      let handle = it.author_handle || "";
      if (!handle && it.url) {
        const m = it.url.match(/x\.com\/([^/]+)\/status\//i);
        if (m) handle = m[1];
      }
      if (!handle) continue;
      const key = handle.toLowerCase();
      if (!candidates.has(key)) {
        candidates.set(key, { handle, seed_urls: [] });
      }
      if (it.url) candidates.get(key).seed_urls.push(it.url);
    }
  } catch (err) {
    console.log(JSON.stringify({ status: "ERROR", error: `Failed to read ${sourceJsonPath}: ${err}` }));
  }
}

const targetList = [...candidates.values()].slice(0, maxAuthors);
if (!targetList.length) {
  console.log(JSON.stringify({ status: "NO_CANDIDATES", hint: "先跑 fetch_ai_hot.mjs 或在 posts/_hot/outlier_job.json 填 handles" }));
} else {
  const task = await taskSpace("x-post-studio-outlier-finder");
  const page = task.page("p1");
  let handedOff = false;

  const report = {
    status: "OK",
    fetched_at: new Date().toISOString(),
    source_json: sourceJsonPath,
    config: { maxFollowers, minPostsForMedian, breakoutMult, strongMult, maxAuthors },
    authors_checked: 0,
    skipped_large_accounts: [],
    insufficient_baseline: [],
    outliers: [],
    author_summaries: [],
    errors: [],
  };

  try {
    for (const cand of targetList) {
      const profileUrl = `https://x.com/${cand.handle}`;
      try {
        await page.goto(profileUrl, { timeout: 30_000 });
        await page.waitForTimeout(2600);
        const cur = await page.url();
        if (cur.includes("/i/flow/login") || cur.includes("/login") || cur.includes("/account/access")) {
          report.status = "LOGIN_REQUIRED";
          report.errors.push(`Redirected to ${cur}; please log in to X in ego-browser, then rerun.`);
          handedOff = true;
          await task.handOff();
          break;
        }

        // Read follower count from profile header
        const meta = await page.evaluate(() => {
          const flwLink = document.querySelector('a[href$="/verified_followers"], a[href$="/followers"]');
          const flwText = flwLink?.innerText?.trim() || "";
          const nameEl = document.querySelector('[data-testid="UserName"]');
          return {
            followers_raw: flwText,
            display_name: nameEl?.innerText?.replace(/\n+/g, " ").trim() || "",
          };
        });

        const followers = parseCount(meta.followers_raw);
        report.authors_checked += 1;

        if (maxFollowers > 0 && followers !== null && followers > maxFollowers) {
          report.skipped_large_accounts.push({ handle: cand.handle, followers, reason: `>${maxFollowers}` });
          continue;
        }

        // Collect recent original tweets (exclude reposts and ads)
        const seen = new Map();
        const lowerHandle = cand.handle.toLowerCase();
        for (let s = 0; s <= scrollsPerProfile; s++) {
          const batch = await page.evaluate((targetLower) => {
            return [...document.querySelectorAll('article[data-testid="tweet"]')].map((art) => {
              const spans = [...art.querySelectorAll("span")].map((el) => el.textContent?.trim() || "");
              if (spans.some((t) => t === "Ad" || t === "Promoted" || t === "推广" || t === "广告")) return null;
              const socialCtx = art.querySelector('[data-testid="socialContext"]')?.innerText || "";
              if (/reposted|已转帖|转推了/i.test(socialCtx)) return null;
              const timeEl = art.querySelector("time");
              const link = timeEl?.closest("a")?.getAttribute("href") || "";
              const hm = link.match(/^\/([^/]+)\/status\//);
              if (!hm || hm[1].toLowerCase() !== targetLower) return null;
              const stat = (id) => {
                const el = art.querySelector(`[data-testid="${id}"]`);
                return el?.getAttribute("aria-label") || el?.textContent?.trim() || "";
              };
              const viewsEl = art.querySelector('a[href*="/analytics"]');
              return {
                url: `https://x.com${link}`,
                datetime: timeEl?.getAttribute("datetime") || "",
                text: art.querySelector('[data-testid="tweetText"]')?.innerText?.trim() || "",
                like_raw: stat("like"),
                reply_raw: stat("reply"),
                retweet_raw: stat("retweet"),
                views_raw: viewsEl?.getAttribute("aria-label") || viewsEl?.textContent?.trim() || "",
              };
            }).filter(Boolean);
          }, lowerHandle);

          for (const t of batch) {
            if (!seen.has(t.url)) seen.set(t.url, t);
          }
          if (seen.size >= 15) break;
          await page.evaluate(() => window.scrollBy(0, window.innerHeight * 1.6));
          await page.waitForTimeout(1400);
        }

        const posts = [...seen.values()]
          .map((t) => ({
            url: t.url,
            datetime: t.datetime,
            text: t.text.slice(0, 400),
            views: parseCount(t.views_raw),
            likes: parseCount(t.like_raw) ?? 0,
            replies: parseCount(t.reply_raw) ?? 0,
            reposts: parseCount(t.retweet_raw) ?? 0,
          }))
          .filter((p) => p.views !== null && p.views > 0);

        // Strict no-guess rule: if insufficient visible baseline posts, skip without guessing
        if (posts.length < minPostsForMedian) {
          report.insufficient_baseline.push({
            handle: cand.handle,
            followers,
            visible_original_posts: posts.length,
            required: minPostsForMedian,
          });
          continue;
        }

        const medViews = median(posts.map((p) => p.views));
        const repeatBreakouts = posts.filter((p) => p.views / medViews >= 3.0).length;

        report.author_summaries.push({
          handle: cand.handle,
          followers,
          sample_size: posts.length,
          median_views: Math.round(medViews),
          repeat_breakouts_3x: repeatBreakouts,
        });

        for (const p of posts) {
          const ratio = +(p.views / medViews).toFixed(2);
          if (ratio >= breakoutMult) {
            report.outliers.push({
              handle: cand.handle,
              followers,
              tier: ratio >= strongMult ? "STRONG_10X" : "BREAKOUT_5X",
              outlier_ratio: ratio,
              views: p.views,
              author_median_views: Math.round(medViews),
              sample_size: posts.length,
              repeat_breakouts_3x: repeatBreakouts,
              likes: p.likes,
              replies: p.replies,
              reposts: p.reposts,
              like_rate: +(p.likes / p.views).toFixed(4),
              url: p.url,
              datetime: p.datetime,
              text: p.text,
            });
          }
        }
      } catch (err) {
        report.errors.push(`@${cand.handle}: ${String(err)}`);
      }
    }
  } finally {
    if (!handedOff) {
      await task.finish({ keep: [] });
    }
  }

  report.outliers.sort((a, b) => b.outlier_ratio - a.outlier_ratio || b.repeat_breakouts_3x - a.repeat_breakouts_3x);

  const d = new Date(Date.now() + 8 * 3600 * 1000);
  const stamp = d.toISOString().slice(0, 16).replace(/[-:]/g, "").replace("T", "-");
  const outPath = `${HOT_DIR}/outliers_${stamp}.json`;
  await fs.writeFile(outPath, JSON.stringify(report, null, 2), "utf8");

  console.log(
    JSON.stringify({
      status: report.status,
      authors_checked: report.authors_checked,
      skipped_large: report.skipped_large_accounts.length,
      insufficient_baseline: report.insufficient_baseline.length,
      outliers_found: report.outliers.length,
      out: outPath,
    }),
  );
  for (const [i, o] of report.outliers.slice(0, 15).entries()) {
    const snip = o.text.replace(/\s+/g, " ").slice(0, 62);
    console.log(
      `${String(i + 1).padStart(2)}. [${o.tier}] ${o.outlier_ratio}x (👁${o.views} / med ${o.author_median_views}) | @${o.handle}(粉${o.followers ?? "?"}|3x次数:${o.repeat_breakouts_3x}) | ${snip}`,
    );
  }
}
