#!/usr/bin/env python3
"""사이트 하나를 검색 로봇이 보는 순서대로 읽고 색인을 막는 빈틈을 찾는다.

    python3 check_site.py https://www.example.com --sample 12 --out report.json

표준 라이브러리만 쓴다. 로그인 없이 열리는 공개 페이지만 읽고, 요청 사이에 쉬며, 요청 수에 상한을 둔다.
검색엔진에 실제로 색인됐는지는 이 스크립트로 알 수 없다(관리 도구에서만 보인다).
"""
import argparse, gzip, json, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from datetime import date
from html.parser import HTMLParser

UA = "Mozilla/5.0 (compatible; seo-index-check/1.0)"
TIMEOUT = 15
PAUSE = 0.3
MAX_REQUESTS = 80
SEARCH_BOTS = ["Googlebot", "Bingbot", "Yeti"]
AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Google-Extended",
           "PerplexityBot", "CCBot", "Bytespider", "Applebot-Extended", "meta-externalagent"]
requests_made = 0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def fetch(url, max_bytes=3_000_000):
    """한 번 요청한다. 리다이렉트는 따라가지 않는다."""
    global requests_made
    if requests_made >= MAX_REQUESTS:
        return dict(url=url, status=None, error="요청 상한에 닿아 건너뜀", headers={}, body="")
    requests_made += 1
    time.sleep(PAUSE)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "*/*"})
    try:
        res = OPENER.open(req, timeout=TIMEOUT)
        status, headers, raw = res.status, dict(res.headers.items()), res.read(max_bytes)
    except urllib.error.HTTPError as e:
        status, headers, raw = e.code, dict(e.headers.items()), (e.read(max_bytes) if e.code < 300 or e.code >= 400 else b"")
    except Exception as e:  # DNS, TLS, 시간 초과
        return dict(url=url, status=None, error=f"{type(e).__name__}: {e}", headers={}, body="")
    headers = {k.lower(): v for k, v in headers.items()}
    if headers.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except Exception:
            pass
    charset = re.search(r"charset=([\w-]+)", headers.get("content-type", ""), re.I)
    body = raw.decode(charset.group(1) if charset else "utf-8", errors="replace")
    return dict(url=url, status=status, error=None, headers=headers, body=body)


def follow(url, limit=6):
    """리다이렉트를 한 걸음씩 따라가며 거친 주소와 상태 코드를 적는다."""
    chain, res = [], None
    for _ in range(limit):
        res = fetch(url)
        chain.append(dict(url=url, status=res["status"]))
        loc = res["headers"].get("location")
        if res["status"] in (301, 302, 303, 307, 308) and loc:
            url = urllib.parse.urljoin(url, loc)
            continue
        break
    return chain, res


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None; self.title = ""; self.desc = None; self.robots = None; self.canonical = None
        self.h1 = []; self.hreflang = []; self.jsonld = []; self.links = []
        self._in = None; self._buf = ""

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html" and a.get("lang"): self.lang = a["lang"]
        elif tag == "title" and not self.title: self._in, self._buf = "title", ""
        elif tag == "h1": self._in, self._buf = "h1", ""
        elif tag == "meta":
            name = a.get("name", "").lower()
            if name == "description" and self.desc is None: self.desc = a.get("content", "").strip()
            elif name in ("robots", "googlebot"): self.robots = ((self.robots or "") + " " + a.get("content", "")).strip().lower()
        elif tag == "link":
            rel = a.get("rel", "").lower()
            if "canonical" in rel and self.canonical is None: self.canonical = a.get("href", "").strip()
            elif "alternate" in rel and a.get("hreflang"): self.hreflang.append((a["hreflang"], a.get("href", "")))
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json": self._in, self._buf = "jsonld", ""
        elif tag == "a" and a.get("href"): self.links.append(a["href"])

    def handle_data(self, data):
        if self._in: self._buf += data

    def handle_endtag(self, tag):
        if self._in == "title" and tag == "title": self.title = " ".join(self._buf.split()); self._in = None
        elif self._in == "h1" and tag == "h1": self.h1.append(" ".join(self._buf.split())); self._in = None
        elif self._in == "jsonld" and tag == "script": self.jsonld.append(self._buf); self._in = None


def jsonld_types(blocks):
    types = []
    def walk(node):
        if isinstance(node, dict):
            t = node.get("@type")
            if isinstance(t, str): types.append(t)
            elif isinstance(t, list): types.extend(x for x in t if isinstance(x, str))
            for v in node.values(): walk(v)
        elif isinstance(node, list):
            for v in node: walk(v)
    for b in blocks:
        try: walk(json.loads(b))
        except Exception: types.append("(읽지 못한 JSON-LD)")
    return sorted(set(types))


def norm(url):
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc.lower()}{p.path.rstrip('/') or ''}{'?' + p.query if p.query else ''}"


def check_hosts(final_url):
    """http와 https, www 유무 네 주소가 한 곳으로 모이는지 본다."""
    p = urllib.parse.urlsplit(final_url)
    bare = p.netloc[4:] if p.netloc.startswith("www.") else p.netloc
    rows = []
    for scheme in ("http", "https"):
        for host in (bare, "www." + bare):
            start = f"{scheme}://{host}/"
            if norm(start) == norm(f"{p.scheme}://{p.netloc}/"):
                continue
            chain, res = follow(start)
            if chain[0]["status"] is None:  # 그 주소 자체가 없다(하위 도메인의 www 등). 빈틈이 아니다
                continue
            rows.append(dict(start=start, hops=[(c["url"], c["status"]) for c in chain],
                             ends_at=chain[-1]["url"], first_status=chain[0]["status"],
                             same_as_main=norm(chain[-1]["url"]) == norm(f"{p.scheme}://{p.netloc}/") and res["status"] == 200))
    return rows


def check_robots(origin):
    res = fetch(origin + "/robots.txt")
    out = dict(url=origin + "/robots.txt", status=res["status"], sitemaps=[], groups={}, blocks_all=False,
               search_bots_named=[], ai_bots_named=[])
    if res["status"] != 200:
        return out
    agents, groups, fresh = [], {}, True
    for line in res["body"].splitlines():
        line = line.split("#")[0].strip()
        if ":" not in line: continue
        key, val = (x.strip() for x in line.split(":", 1)); key = key.lower()
        if key == "sitemap": out["sitemaps"].append(val)
        elif key == "user-agent":
            if not fresh: agents = []
            agents.append(val); fresh = True; groups.setdefault(val, [])
        elif key in ("allow", "disallow"):
            fresh = False
            for a in agents: groups.setdefault(a, []).append((key, val))
    out["groups"] = {k: v[:12] for k, v in groups.items()}
    star = groups.get("*", [])
    out["blocks_all"] = ("disallow", "/") in star and not any(k == "allow" for k, _ in star)
    lower = {k.lower() for k in groups}
    out["search_bots_named"] = [b for b in SEARCH_BOTS if b.lower() in lower]
    out["ai_bots_named"] = [b for b in AI_BOTS if b.lower() in lower]
    return out


def check_sitemaps(origin, declared, host):
    todo = list(dict.fromkeys(declared or [origin + "/sitemap.xml"]))
    files, urls, lastmods, seen = [], [], [], set()
    while todo and len(files) < 8:
        sm = todo.pop(0)
        if sm in seen: continue
        seen.add(sm)
        chain, res = follow(sm)
        entry = dict(url=sm, status=res["status"], kind=None, count=0)
        if res["status"] == 200:
            body = res["body"]
            locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)
            if "<sitemapindex" in body:
                entry["kind"] = "index"; entry["count"] = len(locs); todo.extend(locs)
            else:
                entry["kind"] = "urlset"; entry["count"] = len(locs); urls.extend(locs)
                lastmods.extend(m[:10] for m in re.findall(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", body))
        files.append(entry)
    today = date.today().isoformat()
    hosts = Counter(urllib.parse.urlsplit(u).netloc.lower() for u in urls)
    return dict(files=files, url_count=len(urls), urls=urls,
                lastmod_count=len(lastmods), lastmod_distinct=len(set(lastmods)),
                lastmod_all_today=bool(lastmods) and set(lastmods) == {today},
                hosts=dict(hosts), host_mismatch=[h for h in hosts if h != host.lower()])


def pick_sample(urls, n):
    """경로 첫 마디별로 고르게 뽑는다. 한 유형만 보지 않으려는 것."""
    buckets = {}
    for u in urls:
        seg = urllib.parse.urlsplit(u).path.strip("/").split("/")[0]
        buckets.setdefault(seg, []).append(u)
    picked, i = [], 0
    while len(picked) < n and any(buckets.values()):
        for seg in list(buckets):
            if buckets[seg] and len(picked) < n:
                lst = buckets[seg]; picked.append(lst.pop(len(lst) // 2 if i == 0 else 0))
        i += 1
    return picked


def check_page(url):
    chain, res = follow(url)
    row = dict(url=url, status=res["status"], redirected=len(chain) > 1, final_url=chain[-1]["url"], error=res.get("error"))
    if res["status"] != 200 or "html" not in res["headers"].get("content-type", "html"):
        return row
    p = PageParser()
    try: p.feed(res["body"])
    except Exception as e: row["error"] = f"HTML을 끝까지 읽지 못함: {e}"
    canonical = urllib.parse.urljoin(chain[-1]["url"], p.canonical) if p.canonical else None
    xrobots = res["headers"].get("x-robots-tag", "").lower()
    row.update(lang=p.lang, title=p.title, title_len=len(p.title), description=p.desc, description_len=len(p.desc or ""),
               h1=p.h1[:3], h1_count=len(p.h1), canonical=canonical,
               canonical_self=bool(canonical) and norm(canonical) == norm(chain[-1]["url"]),
               noindex="noindex" in (p.robots or "") or "noindex" in xrobots,
               hreflang=[h for h, _ in p.hreflang], hreflang_self=any(norm(urllib.parse.urljoin(url, h)) == norm(chain[-1]["url"]) for _, h in p.hreflang),
               jsonld_types=jsonld_types(p.jsonld), text_len=len(re.sub(r"<[^>]+>|\s+", "", res["body"])))
    return row


def findings(base, hosts, robots, sm, pages):
    out = []
    def add(level, where, what, who, chapter):
        out.append(dict(level=level, where=where, what=what, who=who, chapter=chapter))
    for h in hosts:
        if not h["same_as_main"]:
            add("높음", h["start"], f"대표 주소로 모이지 않는다(끝난 곳: {h['ends_at']})", "개발자", "4장")
        elif h["first_status"] in (302, 303, 307):
            add("중간", h["start"], f"임시 리다이렉트({h['first_status']})로 옮긴다. 영구(301 또는 308)여야 한다", "개발자", "4장")
        elif len(h["hops"]) > 2:
            add("낮음", h["start"], f"리다이렉트를 {len(h['hops']) - 1}번 거친다. 한 번에 가게 한다", "개발자", "4장")
    if robots["status"] == 404:
        add("중간", robots["url"], "robots.txt가 없다. 막힌 것은 없지만 사이트맵 주소를 로봇에게 알릴 곳이 없다", "개발자", "4장")
    elif robots["status"] != 200:
        add("높음", robots["url"], f"robots.txt가 열리지 않는다(상태 {robots['status']})", "개발자", "4장")
    else:
        if robots["blocks_all"]: add("높음", robots["url"], "모든 로봇에게 사이트 전체를 막아 두었다", "개발자", "4장")
        if not robots["sitemaps"]: add("중간", robots["url"], "사이트맵 주소가 적혀 있지 않다", "개발자", "4장")
        if "Yeti" not in robots["search_bots_named"]:
            add("참고", robots["url"], "네이버 검색 로봇(Yeti) 규칙이 따로 없다. 공통 규칙으로 충분한지 확인한다", "직접", "4장")
        if not robots["ai_bots_named"]:
            add("참고", robots["url"], "AI 크롤러 규칙이 따로 없다. 검색 허용과 학습용 수집 허용을 나눌지 정한다", "직접", "8장")
    if not sm["url_count"]:
        add("높음", "사이트맵", "사이트맵에서 주소를 하나도 읽지 못했다", "개발자", "4장")
    else:
        if sm["host_mismatch"]: add("높음", "사이트맵", f"사이트맵 주소의 도메인이 대표 주소와 다르다: {', '.join(sm['host_mismatch'])}", "개발자", "4장")
        if sm["lastmod_all_today"]: add("중간", "사이트맵", "수정일이 전부 오늘 날짜다. 실제 수정일만 적고 모르면 비운다", "개발자", "8장")
        elif sm["lastmod_count"] > 20 and sm["lastmod_distinct"] == 1: add("낮음", "사이트맵", "수정일이 모두 같은 날이다. 배포일을 찍고 있는지 확인한다", "개발자", "8장")
    ok = [p for p in pages if p.get("status") == 200 and "title" in p]
    for p in pages:
        if p.get("status") != 200:
            add("높음", p["url"], f"사이트맵에 있는데 열리지 않는다(상태 {p.get('status')}, {p.get('error') or ''})", "개발자", "8장")
        elif p.get("redirected"):
            add("중간", p["url"], f"사이트맵 주소가 다른 주소로 넘어간다({p['final_url']}). 최종 주소를 적는다", "개발자", "4장")
    for p in ok:
        if p["noindex"]: add("높음", p["url"], "noindex가 걸려 있다. 검색 결과에 나오지 않는다", "개발자", "8장")
        if not p["canonical"]: add("중간", p["url"], "표준 주소(canonical)가 없다", "개발자", "8장")
        elif not p["canonical_self"]: add("중간", p["url"], f"표준 주소가 자기 주소와 다르다({p['canonical']}). 일부러 그런 것인지 확인한다", "개발자", "8장")
        if not p["lang"]: add("낮음", p["url"], "html의 lang 표시가 없다", "개발자", "8장")
        if p["h1_count"] == 0: add("중간", p["url"], "큰 제목(H1)이 없다", "개발자", "8장")
        elif p["h1_count"] > 1: add("낮음", p["url"], f"큰 제목(H1)이 {p['h1_count']}개다", "개발자", "8장")
        if not p["title"]: add("높음", p["url"], "제목(title)이 없다", "개발자", "3장")
        if not p["description"]: add("중간", p["url"], "메타 설명이 없다", "직접", "3장")
        if p["hreflang"] and not p["hreflang_self"]: add("낮음", p["url"], "언어 상호 참조에 자기 주소가 없다", "개발자", "7장")
        if not p["jsonld_types"]: add("참고", p["url"], "구조화 데이터가 없다", "개발자", "3장")
    for field, label in (("title", "제목"), ("description", "메타 설명")):
        dup = [(v, c) for v, c in Counter(p[field] for p in ok if p.get(field)).items() if c > 1]
        for v, c in dup:
            add("높음" if field == "title" else "중간", "여러 페이지", f"{label}이 {c}개 페이지에서 같다: “{v[:50]}”", "개발자", "3장")
    order = {"높음": 0, "중간": 1, "낮음": 2, "참고": 3}
    return sorted(out, key=lambda f: order[f["level"]])


def main():
    ap = argparse.ArgumentParser(description="공개 사이트의 색인 빈틈을 점검한다")
    ap.add_argument("url"); ap.add_argument("--sample", type=int, default=12); ap.add_argument("--out")
    args = ap.parse_args()
    start = args.url if "://" in args.url else "https://" + args.url
    chain, home = follow(start)
    if home["status"] != 200:
        print(json.dumps(dict(error=f"첫 화면이 열리지 않는다: 상태 {home['status']} {home.get('error') or ''}", chain=chain), ensure_ascii=False, indent=1)); sys.exit(2)
    final = chain[-1]["url"]; p = urllib.parse.urlsplit(final); origin = f"{p.scheme}://{p.netloc}"
    hosts = check_hosts(final)
    robots = check_robots(origin)
    sm = check_sitemaps(origin, robots["sitemaps"], p.netloc)
    sample = [final] + [u for u in pick_sample(sm["urls"], args.sample) if norm(u) != norm(final)]
    pages = [check_page(u) for u in sample]
    report = dict(checked_at=date.today().isoformat(), input=start, main_url=final, entry_chain=chain, host_variants=hosts,
                  robots=robots, sitemap={k: v for k, v in sm.items() if k != "urls"}, sampled=len(pages), pages=pages,
                  findings=findings(final, hosts, robots, sm, pages), requests=requests_made,
                  not_checked=["검색엔진에 실제로 색인됐는지", "Search Console·서치어드바이저·Bing 등록 여부", "로그인 뒤 화면", "자바스크립트가 그린 뒤에만 나타나는 내용"])
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(text)
    levels = Counter(f["level"] for f in report["findings"])
    print(f"대표 주소 {final} | 사이트맵 주소 {sm['url_count']}개 | 본 페이지 {len(pages)}개 | 요청 {requests_made}회")
    print("찾은 것:", ", ".join(f"{k} {levels[k]}" for k in ("높음", "중간", "낮음", "참고") if levels[k]) or "없음")
    for f in report["findings"][:25]:
        print(f" [{f['level']}] {f['what']} ({f['where']}) → {f['who']}, {f['chapter']}")
    if not args.out:
        print("\n전체 결과를 파일로 남기려면 --out report.json 을 붙인다.")


if __name__ == "__main__":
    main()
