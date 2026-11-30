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


def rank_line(p):
    if not RANK:
        return ""
    b = lookup(p)
    if not b:
        return "  🏆 SAKETIME 랭킹 없음"
    return (f"  🏆 {b['brand']}({b['brewery']}) 전국 {b['national_rank']}위 · "
            f"{b['pref']} {b['pref_rank']}위/{b['pref_total']} · {b['score']:.2f}점")


def main():
    req = urllib.request.Request("https://osakeda.com/products.json?limit=50", headers=UA)
    products = json.load(urllib.request.urlopen(req, timeout=30))["products"]

    first_run = not os.path.exists("seen.txt")
    seen = set() if first_run else set(open("seen.txt").read().split())
    new = [p for p in products if str(p["id"]) not in seen]
    with open("seen.txt", "w") as f:
        f.write("\n".join(seen | {str(p["id"]) for p in products}))

    test = bool(os.environ.get("TEST_MODE"))
    if test:
        new = sorted(products, key=lambda p: p["published_at"] or "", reverse=True)[:3]
        print("테스트 모드: 최근 게시 상품 3건 전송")
    elif first_run:
        print(f"첫 실행: {len(products)}개 기록만 하고 알림 없음")
        return
    elif not new:
        print("신상품 없음")
        return

    rows = []
    for p in new:
        vs = p["variants"]
        price = float(vs[0]["price"])
        cmp = float(vs[0]["compare_at_price"] or 0)
        disc = round((1 - price / cmp) * 100) if cmp > price else 0
        rows.append((p, price, disc, any(x["available"] for x in vs)))
    rows.sort(key=lambda r: (not r[3], -r[2]))

    lines = []
    for p, price, disc, avail in rows:
        s = f"{p['title']} - ¥{price:,.0f}"
        if disc:
            s += f" ({disc}%↓)"
        if not avail:
            s += " [품절]"
        lines.append(s)
        rl = rank_line(p)
        if rl:
            lines.append(rl)

    body = json.dumps({
        "topic": os.environ["NTFY_TOPIC"],
        "title": f"🍶 오사케다 신상품 {len(rows)}건" + (" (테스트)" if test else ""),
        "message": "\n".join(lines),
        "click": "https://osakeda.com/products/" + urllib.parse.quote(rows[0][0]["handle"]),
        "priority": 5,
    }).encode()
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=body, method="POST"), timeout=30)
    print("알림 전송:", *lines, sep="\n")


if __name__ == "__main__":
    main()
