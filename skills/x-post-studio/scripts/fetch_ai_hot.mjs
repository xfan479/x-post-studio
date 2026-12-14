// fetch_ai_hot.mjs — AI 圈热点雷达（ego-browser v2.x）
// 用法：ego-browser nodejs -e "await import('file:///C:/Users/Administrator/.gemini/config/plugins/x-post-studio/skills/x-post-studio/scripts/fetch_ai_hot.mjs')"
// 可选任务文件：posts/_hot/hot_job.json  {"queries": ["OpenAI", "AI 副业"], "max_per_query": 12, "min_faves": 50, "scrolls": 2}
// 输出：posts/_hot/ai_hot_YYYYMMDD-HHMM.json（只保存事实骨架与公开计数，用于选题；写作时不得复制原帖句子）

const fs = await import("node:fs/promises");

const HOT_DIR = "C:/Users/Administrator/.gemini/antigravity/scratch/x-algo-monitor/posts/_hot";
const JOB_PATH = `${HOT_DIR}/hot_job.json`;

const DEFAULT_QUERIES = [
  "AI lang:zh",
  "大模型 lang:zh",
  "OpenAI lang:zh",
  "(Claude OR Gemini OR Grok) lang:zh",
  "(AI 副业 OR AI 赚钱 OR AI 卖课) lang:zh",
  "(AI agent OR vibe coding) lang:en",
];

await fs.mkdir(HOT_DIR, { recursive: true });

let job = {};
try {
  job = JSON.parse(await fs.readFile(JOB_PATH, "utf8"));
} catch (_e) {
  job = {};
}
const queries = Array.isArray(job.queries) && job.queries.length ? job.queries : DEFAULT_QUERIES;
const maxPerQuery = Number(job.max_per_query || 12);
const minFaves = Number(job.min_faves ?? 50);
const scrolls = Number(job.scrolls ?? 2);

const parseCount = (s) => {
  if (!s) return 0;
  const m = String(s).replace(/,/g, "").match(/([\d.]+)\s*(万|千|K|M|k|m)?/);
  if (!m) return 0;
  let n = parseFloat(m[1]);
  const unit = m[2] || "";
  if (unit === "万") n *= 10000;
  else if (unit === "千" || unit === "K" || unit === "k") n *= 1000;
  else if (unit === "M" || unit === "m") n *= 1000000;
  return Math.round(n);
};

const task = await taskSpace("x-post-studio-hot-radar");
const page = task.page("p1");

const sinceDate = new Date(Date.now() - 36 * 3600 * 1000).toISOString().slice(0, 10);

const result = {
  status: "OK",
  fetched_at: new Date().toISOString(),
  since: sinceDate,
  queries,
  min_faves: minFaves,
  items: [],
  errors: [],
};
let handedOff = false;

try {
  for (const q of queries) {
    const fullQuery = `${q} min_faves:${minFaves} -filter:replies since:${sinceDate}`;
    const url = `https://x.com/search?q=${encodeURIComponent(fullQuery)}&src=typed_query&f=top`;
    try {
      await page.goto(url, { timeout: 30_000 });
      await page.waitForTimeout(2500);
      const cur = await page.url();
      if (cur.includes("/i/flow/login") || cur.includes("/login") || cur.includes("/account/access")) {
        result.status = "LOGIN_REQUIRED";
        result.errors.push(`Redirected to ${cur}; please log in to X in ego-browser, then rerun.`);
        handedOff = true;
        await task.handOff();
        break;
      }
      try {
        await page.waitForSelector('article[data-testid="tweet"]', { timeout: 12_000 });
      } catch (_e) {
        result.errors.push(`No results for: ${q}`);
        continue;
      }
      const seen = new Map();
      for (let i = 0; i <= scrolls; i++) {
        const batch = await page.evaluate(() => {
          return [...document.querySelectorAll('article[data-testid="tweet"]')].map((art) => {
            // Skip promoted / ad tweets (never count boosted posts as organic outliers)
            const spans = [...art.querySelectorAll("span")].map((s) => s.textContent?.trim() || "");
            const isAd = spans.some((txt) => txt === "Ad" || txt === "Promoted" || txt === "推广" || txt === "广告");
            if (isAd) return null;
            const stat = (id) => {
              const el = art.querySelector(`[data-testid="${id}"]`);
              return el?.getAttribute("aria-label") || el?.textContent?.trim() || "";
            };
            const timeEl = art.querySelector("time");
            const link = timeEl?.closest("a")?.getAttribute("href") || "";
            const handleMatch = link.match(/^\/([^/]+)\/status\//);
            const views = art.querySelector('a[href*="/analytics"]');
            return {
              url: link ? `https://x.com${link}` : "",
              author_handle: handleMatch ? handleMatch[1] : "",
              author: art.querySelector('[data-testid="User-Name"]')?.innerText?.replace(/\n+/g, " ").trim() || "",
              datetime: timeEl?.getAttribute("datetime") || "",
              text: art.querySelector('[data-testid="tweetText"]')?.innerText?.trim() || "",
              has_media: !!art.querySelector('[data-testid="tweetPhoto"], [data-testid="videoPlayer"], video'),
              like_raw: stat("like"),
              reply_raw: stat("reply"),
              retweet_raw: stat("retweet"),
              views_raw: views?.getAttribute("aria-label") || views?.textContent?.trim() || "",
            };
          }).filter(Boolean);
        });
        for (const t of batch) {
          if (t.url && !seen.has(t.url)) seen.set(t.url, t);
        }
        if (seen.size >= maxPerQuery) break;
        await page.evaluate(() => window.scrollBy(0, window.innerHeight * 1.6));
        await page.waitForTimeout(1600);
      }
      for (const t of [...seen.values()].slice(0, maxPerQuery)) {
        const likes = parseCount(t.like_raw);
        const replies = parseCount(t.reply_raw);
        const reposts = parseCount(t.retweet_raw);
        const views = parseCount(t.views_raw);
        const likeRate = views > 0 ? +(likes / views).toFixed(4) : null;
        const engageRate = views > 0 ? +((likes + replies * 3 + reposts * 2) / views).toFixed(4) : null;
        result.items.push({
          query: q,
          url: t.url,
          author_handle: t.author_handle,
          author: t.author,
          datetime: t.datetime,
          text: t.text.slice(0, 600),
          has_media: t.has_media,
          likes,
          replies,
          reposts,
          views,
          like_rate: likeRate,
          engage_rate: engageRate,
        });
      }
    } catch (err) {
      result.errors.push(`${q}: ${String(err)}`);
    }
  }
} catch (err) {
  result.status = "ERROR";
  result.errors.push(String(err));
}

// de-duplicate across queries and rank by likes
const uniq = new Map();
for (const it of result.items) {
  if (!uniq.has(it.url) || uniq.get(it.url).likes < it.likes) uniq.set(it.url, it);
}
result.items = [...uniq.values()].sort((a, b) => b.likes - a.likes);

const d = new Date(Date.now() + 8 * 3600 * 1000); // Asia/Shanghai stamp
const stamp = d.toISOString().slice(0, 16).replace(/[-:]/g, "").replace("T", "-");
const outPath = `${HOT_DIR}/ai_hot_${stamp}.json`;
await fs.writeFile(outPath, JSON.stringify(result, null, 2), "utf8");

console.log(JSON.stringify({ status: result.status, items: result.items.length, out: outPath, errors: result.errors.length }));
console.log("--- Top 15 by Likes (run find_outliers.mjs next to filter small accounts >=5x/10x median) ---");
for (const [i, it] of result.items.slice(0, 15).entries()) {
  const snippet = it.text.replace(/\s+/g, " ").slice(0, 66);
  const lr = it.like_rate !== null ? ` ${(it.like_rate * 100).toFixed(1)}%` : "";
  console.log(`${String(i + 1).padStart(2)}. ❤${it.likes} 💬${it.replies} 🔁${it.reposts} 👁${it.views}${lr} | @${it.author_handle || it.author.split(" ")[0]} | ${snippet}`);
}

if (!handedOff) {
  await task.finish({ keep: [] });
}
