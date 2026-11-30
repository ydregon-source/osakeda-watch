"""SAKETIME 전국 랭킹 크롤러 → saketime_ranking.json / saketime_ranking.csv

- /ranking/page:N 을 끝까지 순회 (robots.txt 허용 경로, 요청 간 1.5초 대기)
- 전국 순위: 점수 기준 공동순위 (사이트와 동일: 5위, 5위, 7위)
- 현 순위: 같은 현 안에서 동일 방식으로 계산 (사이트 현별 랭킹과 순서 동일)
"""
import csv, json, re, sys, time, urllib.request
from bs4 import BeautifulSoup
from kana_ko import to_hangul, pref_ko, kanji_to_hangul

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


def tier_of(rank):
    if rank <= 20: return "S"
    if rank <= 40: return "A"
    if rank <= 60: return "B"
    if rank <= 100: return "C"
    return ""


def is_rising(b, prev_rank):
    """급상승 판정: 리뷰 20건 이상 + 현재 300위 이내이면서
    - 이전 대비 max(15계단, 이전 순위의 30%) 이상 상승, 또는
    - 이전 목록에 없다가 바로 100위 안에 진입"""
    r = b["national_rank"]
    if b["reviews"] < 20 or r > 300:
        return False
    if prev_rank is None:
        return r <= 100
    return prev_rank - r >= max(15, 0.3 * prev_rank)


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

    # 이전 수집분과 비교 (Tier X: 급상승)
    try:
        with open("saketime_ranking.json", encoding="utf-8") as f:
            old = json.load(f)
        if old["meta"]["updated"][:7] == time.strftime("%Y-%m", time.gmtime()):
            # 같은 달에 다시 돌린 경우: 지난달 기준을 그대로 유지 (수동 재실행으로 비교 기준이 덮이지 않게)
            prev = {(b["brand"], b["brewery"]): b.get("prev_rank") for b in old["brands"] if b.get("prev_rank")}
            prev_date = old["meta"].get("prev_updated")
        else:
            prev = {(b["brand"], b["brewery"]): b["national_rank"] for b in old["brands"]}
            prev_date = old["meta"]["updated"]
    except Exception:
        prev, prev_date = {}, None

    # 한자 銘柄명 → 사이트 공식 읽기 (주조장명 읽기에 재사용)
    yomi_dict = {b["brand"]: b["yomi"] for b in brands
                 if b["yomi"] and len(b["brand"]) >= 2 and re.search(r"[\u4e00-\u9fff]", b["brand"])}

    for b in brands:
        b["tier"] = tier_of(b["national_rank"])
        p = prev.get((b["brand"], b["brewery"]))
        b["prev_rank"] = p
        b["rise"] = (p - b["national_rank"]) if p else None
        b["tier_x"] = bool(prev) and is_rising(b, p)
        b["brand_ko"] = to_hangul(b["yomi"]) or kanji_to_hangul(b["brand"], yomi_dict) or b["brand"]
        b["pref_ko"] = pref_ko(b["pref"])
        b["brewery_ko"] = kanji_to_hangul(b["brewery"], yomi_dict)

    meta = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
            "prev_updated": prev_date, "total": len(brands)}
    with open("saketime_ranking.json", "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "brands": brands}, f, ensure_ascii=False, indent=0)

    def tier_label(b):
        return "X" + (f"/{b['tier']}" if b["tier"] else "") if b["tier_x"] else b["tier"]

    rows = [{
        "티어": tier_label(b), "전국순위": b["national_rank"],
        "순위변동": ("신규" if prev and b["prev_rank"] is None else (f"{b['rise']:+d}" if b["rise"] else "")),
        "현": b["pref_ko"], "현순위": f"{b['pref_rank']}/{b['pref_total']}",
        "술이름": b["brand_ko"], "주조장": b["brewery_ko"],
        "점수": b["score"], "리뷰수": b["reviews"], "링크": b["url"],
    } for b in brands]
    with open("saketime_ranking.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    xs = [b for b in brands if b["tier_x"]]
    print(f"완료: {len(brands)}개 銘柄, {len(by_pref)}개 현, Tier X {len(xs)}개")
    for b in xs[:30]:
        print(f"  X {b['brand_ko']} {b['prev_rank']}→{b['national_rank']}")


if __name__ == "__main__":
    main()
