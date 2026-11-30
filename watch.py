"""오사케다 신상품 감시 → ntfy 알림 (SAKETIME 전국/현 랭킹 포함)"""
import html, json, os, re, urllib.request, urllib.parse

UA = {"User-Agent": "Mozilla/5.0 (osakeda-watch)"}


def load_ranking():
    try:
        with open("saketime_ranking.json", encoding="utf-8") as f:
            return json.load(f)["brands"]
    except Exception as e:
        print("랭킹 파일 없음:", e)
        return []


RANK = load_ranking()
NAMES = sorted({b["brand"] for b in RANK if len(b["brand"]) >= 2}, key=len, reverse=True)


def norm(s):
    return re.sub(r"[\s・･\-－ー〜~]", "", s or "")


def lookup(p):
    """vendor 일본어명(괄호 앞) → 정확히 일치, 없으면 vendor/상품 설명의 일본어 표기에 포함된 가장 긴 銘柄명."""
    vendor_jp = re.split(r"\s*[（(]", p.get("vendor") or "")[0].strip()
    body = html.unescape(re.sub(r"<[^>]+>", " ", p.get("body_html") or ""))
    body_jp = body.strip().split("\n")[0][:80]
    cands = [b for b in RANK if norm(b["brand"]) == norm(vendor_jp)]
    if not cands:
        hay = norm(vendor_jp) + "|" + norm(body_jp)
        for name in NAMES:
            if norm(name) and norm(name) in hay:
                cands = [b for b in RANK if b["brand"] == name]
                break
    return max(cands, key=lambda b: b["reviews"]) if cands else None


# 티어별 ntfy 중요도(1~5)와 아이콘 태그
TIER_STYLE = {
    "S": (5, "1st_place_medal"),
    "X": (5, "chart_with_upwards_trend"),
    "A": (4, "2nd_place_medal"),
    "B": (3, "3rd_place_medal"),
    "C": (2, "sake"),
    "":  (1, "sake"),   # 100위 밖 / 랭킹 없음
}


def classify(p):
    """→ (티어 표시, ntfy 우선순위, 태그, 랭킹 설명줄)"""
    b = lookup(p) if RANK else None
    if not b:
        return "랭킹 없음", 1, "sake", "SAKETIME 랭킹 없음"
    tier = b.get("tier", "")
    label = f"Tier {tier}" if tier else "순위권 밖"
    if b.get("tier_x"):
        label = f"Tier X ↑{b['rise']}" if b.get("rise") else "Tier X 신규 진입"
        pri, tag = TIER_STYLE["X"]
    else:
        pri, tag = TIER_STYLE[tier]
    brewery = f" ({b['brewery_ko']})" if b.get("brewery_ko") else ""
    line = (f"{b['brand_ko']}{brewery} · 전국 {b['national_rank']}위"
            + (f" (지난달 {b['prev_rank']}위)" if b.get("tier_x") and b.get("prev_rank") else "")
            + f" · {b['pref_ko']} {b['pref_rank']}위/{b['pref_total']} · {b['score']:.2f}점")
    return label, pri, tag, line


def notify(title, message, click, priority, tag):
    body = json.dumps({
        "topic": os.environ["NTFY_TOPIC"], "title": title, "message": message,
        "click": click, "priority": priority, "tags": [tag],
    }).encode()
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=body, method="POST"), timeout=30)


def main():
    req = urllib.request.Request("https://osakeda.com/products.json?limit=50", headers=UA)
    products = json.load(urllib.request.urlopen(req, timeout=30))["products"]

    first_run = not os.path.exists("seen.txt")
    seen = set() if first_run else set(open("seen.txt").read().split())
    all_ids = {str(p["id"]) for p in products}
    new = [p for p in products if str(p["id"]) not in seen]
    test = bool(os.environ.get("TEST_MODE"))

    def save_seen(ids):
        with open("seen.txt", "w") as f:
            f.write("\n".join(sorted(ids)))

    if first_run:
        save_seen(all_ids)                 # 첫 실행: 현재 목록을 기준으로 기록만
        if not test:
            print(f"첫 실행: {len(products)}개 기록만 하고 알림 없음")
            return
    if test:
        if not first_run:
            save_seen(seen)                # 테스트는 기록을 건드리지 않음 (진짜 신상품을 삼키지 않도록)
        new = sorted(products, key=lambda p: p["published_at"] or "", reverse=True)[:3]
        print("테스트 모드: 최근 게시 상품 3건 전송")
    elif not new:
        save_seen(seen | all_ids)
        print("신상품 없음")
        return

    rows = []
    for p in new:
        vs = p["variants"]
        price = float(vs[0]["price"])
        cmp = float(vs[0]["compare_at_price"] or 0)
        disc = round((1 - price / cmp) * 100) if cmp > price else 0
        rows.append((p, price, disc, any(x["available"] for x in vs), *classify(p)))
    # 중요도 높은 것 → 구매 가능 → 할인율 순으로 발송
    rows.sort(key=lambda r: (-r[5], not r[3], -r[2]))

    sent = set()
    try:
        for p, price, disc, avail, label, pri, tag, line in rows:
            s = f"{p['title']}\n¥{price:,.0f}"
            if disc:
                s += f" ({disc}%↓)"
            if not avail:
                s += " · 품절"
            title = f"[{label}] 오사케다 신상품" + (" (테스트)" if test else "")
            notify(title, f"{s}\n🏆 {line}",
                   "https://osakeda.com/products/" + urllib.parse.quote(p["handle"]), pri, tag)
            sent.add(str(p["id"]))
            print(f"전송(p{pri}) {title} | {p['title']} | {line}")
    finally:
        if not test:
            # 전송 실패한 신상품은 기록하지 않음 → 다음 실행에서 다시 시도
            unsent = {str(p["id"]) for p in new} - sent
            save_seen((seen | all_ids) - unsent)


if __name__ == "__main__":
    main()
