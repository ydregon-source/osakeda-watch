"""SAKETIME 전국 랭킹 크롤러 → saketime_ranking.json / saketime_ranking.csv

- /ranking/page:N 을 끝까지 순회 (robots.txt 허용 경로, 요청 간 1.5초 대기)
- 전국 순위: 점수 기준 공동순위 (사이트와 동일: 5위, 5위, 7위)
- 현 순위: 같은 현 안에서 동일 방식으로 계산 (사이트 현별 랭킹과 순서 동일)
"""
import csv, json, re, sys, time, urllib.request
from bs4 import BeautifulSoup

BASE = "https://www.saketime.jp"
UA = {"User-Agent": "Mozilla/5.0 (osakeda-watch; personal ranking lookup)"}
DELAY = 1.5
MAX_PAGES = 400


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.geturl(), r.read().decode("utf-8", "replace")


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for li in soup.select("li.ranking"):
        h2 = li.select_one("h2")
        name_el = h2.select_one("span") if h2 else None
        info = li.select_one(".brand_info")
        point = li.select_one(".brand_point .point")
        score_txt = re.sub(r"[^\d.]", "", point.get_text()) if point else ""
        if not (name_el and info and score_txt):
            continue  # 평가 없는 銘柄(-점)은 랭킹 대상 아님
        a = h2.select_one("a")
        href = a.get("href", "") if a else ""
        h2_text = h2.get_text(" ", strip=True)
        yomi = re.search(r"[（(]\s*([^）)]+?)\s*[）)]", h2_text)
        pref, _, brewery = info.get_text(strip=True).partition("|")
        cnt = re.search(r"([\d,]+)\s*件", li.select_one(".brand_point").get_text())
        out.append({
            "brand": name_el.get_text(strip=True),
            "yomi": yomi.group(1) if yomi else "",
            "pref": pref.strip(),
            "brewery": brewery.strip(),
            "score": float(score_txt),
            "reviews": int(cnt.group(1).replace(",", "")) if cnt else 0,
            "url": BASE + href.split("?")[0] if href.startswith("/") else href.split("?")[0],
        })
    return out


def competition_rank(items, key):
    rank, prev = 0, None
    for i, it in enumerate(items, 1):
        if it["score"] != prev:
            rank, prev = i, it["score"]
        it[key] = rank


def main():
    brands, seen, first_brand = [], set(), None
    for page in range(1, MAX_PAGES + 1):
        url = f"{BASE}/ranking/" if page == 1 else f"{BASE}/ranking/page:{page}/"
        final, html = get(url)
        items = parse(html)
        # 범위 밖 페이지는 1페이지로 돌아가거나 비어 있음
        if not items or (page > 1 and (items[0]["brand"] == first_brand or not re.search(rf"page:{page}\b", final))):
            print(f"page {page}: 끝")
            break
        if page == 1:
            first_brand = items[0]["brand"]
        for it in items:
            k = (it["brand"], it["brewery"])
            if k not in seen:
                seen.add(k)
                brands.append(it)
        print(f"page {page}: {len(items)}개 (누적 {len(brands)})")
        time.sleep(DELAY)

    if len(brands) < 100:
        sys.exit(f"수집 결과가 너무 적음({len(brands)}) - 기존 파일 유지")

    brands.sort(key=lambda b: (-b["score"], -b["reviews"]))
    competition_rank(brands, "national_rank")
    by_pref = {}
    for b in brands:
        by_pref.setdefault(b["pref"], []).append(b)
    for pref, lst in by_pref.items():
        competition_rank(lst, "pref_rank")
        for b in lst:
            b["pref_total"] = len(lst)

    meta = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "total": len(brands)}
    with open("saketime_ranking.json", "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "brands": brands}, f, ensure_ascii=False, indent=0)

    cols = ["national_rank", "pref", "pref_rank", "pref_total", "brand", "yomi", "brewery", "score", "reviews", "url"]
    with open("saketime_ranking.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(brands)
    print(f"완료: {len(brands)}개 銘柄, {len(by_pref)}개 현")


if __name__ == "__main__":
    main()
