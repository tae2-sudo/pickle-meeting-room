package main

import (
	"errors"
	"strings"
	"testing"
	"time"
)

func TestCoupangSignatureVector(t *testing.T) {
	c := &CoupangClient{access: "access-key", secret: "secret-key"}
	at := time.Date(2026, 12, 2, 3, 4, 5, 0, time.UTC)
	got := c.Sign("GET", "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search", "keyword=%ED%82%A4%EB%B3%B4%EB%93%9C&limit=10", at)
	want := "CEA algorithm=HmacSHA256, access-key=access-key, signed-date=261202T030405Z, signature=3c447cb2b4ace5fb033d28e3d7c4a3f89c55b63f7596f73734779efca44e3dac"
	if got != want {
		t.Fatalf("서명 불일치\n got=%s\nwant=%s", got, want)
	}
}

func TestParseAPIProducts(t *testing.T) {
	body := []byte(`{
	  "rCode": 0,
	  "rMessage": "OK",
	  "data": {
	    "productData": [
	      {"productId": 7950388322, "productName": "테스트 청소기", "productPrice": "12900",
	       "productBasePrice": 29900, "productImage": "https://img/1.jpg",
	       "productUrl": "https://www.coupang.com/vp/products/7950388322", "isRocket": true},
	      {"productId": "11112222", "productName": "두번째", "productPrice": 5000, "originPrice": 8000}
	    ]
	  }
	}`)
	ps, err := parseAPIProducts(body)
	if err != nil {
		t.Fatal(err)
	}
	if len(ps) != 2 {
		t.Fatalf("%d개", len(ps))
	}
	if ps[0].ProductID != "7950388322" || ps[0].Price != 12900 || ps[0].BasePrice != 29900 || !ps[0].IsRocket {
		t.Fatalf("%+v", ps[0])
	}
	if ps[1].BasePrice != 8000 {
		t.Fatalf("originPrice 대체 실패 %+v", ps[1])
	}
}

func TestParseAPIError(t *testing.T) {
	_, err := parseAPIProducts([]byte(`{"rCode":"400","rMessage":"url convert failed","data":{}}`))
	if err == nil || !strings.Contains(err.Error(), "400") {
		t.Fatalf("에러 아님: %v", err)
	}
}

func TestExtractProductID(t *testing.T) {
	cases := map[string]string{
		"https://www.coupang.com/vp/products/7950388322":                "7950388322",
		"https://www.coupang.com/vp/products/7950388322?itemId=123&x=1": "7950388322",
		"https://m.coupang.com/vp/products/7950388322/reviews":          "7950388322",
		"https://www.coupang.com/np/search?q=x&productId=1234567890":    "1234567890",
		"https://link.coupang.com/a/abcdEF":                             "",
	}
	for in, want := range cases {
		if got := extractProductID(in); got != want {
			t.Fatalf("%s → %q want %q", in, got, want)
		}
	}
}

func TestParseCoupangHTMLJSONLD(t *testing.T) {
	body := []byte(`<html><head>
	  <meta property="og:title" content="오늘의 특가 청소기">
	  <script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"JSON-LD 청소기","image":"https://img/x.jpg","offers":{"@type":"Offer","price":"12900","priceCurrency":"KRW"}}</script>
	</head><body>"salePrice":9900</body></html>`)
	sc, err := parseCoupangHTML(body, "https://www.coupang.com/vp/products/7950388322")
	if err != nil {
		t.Fatal(err)
	}
	if sc.Price != 12900 {
		t.Fatalf("JSON-LD 가 우선이어야 함: %d", sc.Price)
	}
	if sc.Name != "JSON-LD 청소기" {
		t.Fatalf("이름 %q", sc.Name)
	}
	if sc.ProductID != "7950388322" {
		t.Fatalf("ID %q", sc.ProductID)
	}
}

func TestParseCoupangHTMLSalePrice(t *testing.T) {
	body := []byte(`<html><head><title>무선 청소기 - 쿠팡</title></head>
	<body><script>window.__STATE__={"salePrice":29900,"originPrice":59000,"price":59000};</script>
	<strong class="price-value">29,900</strong></body></html>`)
	sc, err := parseCoupangHTML(body, "https://www.coupang.com/vp/products/111")
	if err != nil {
		t.Fatal(err)
	}
	if sc.Price != 29900 {
		t.Fatalf("가격 %d", sc.Price)
	}
	if sc.BasePrice != 59000 {
		t.Fatalf("정가 %d", sc.BasePrice)
	}
	if sc.Name != "무선 청소기" {
		t.Fatalf("이름 %q", sc.Name)
	}
}

func TestParseCoupangHTMLClassAndMeta(t *testing.T) {
	body := []byte(`<html><body>
	<meta property="product:price:amount" content="15,500">
	<div class="total-price"><strong>15,500</strong>원</div>
	</body></html>`)
	sc, err := parseCoupangHTML(body, "https://www.coupang.com/vp/products/222")
	if err != nil {
		t.Fatal(err)
	}
	if sc.Price != 15500 {
		t.Fatalf("가격 %d", sc.Price)
	}
	if len(sc.Candidates) == 0 || sc.Candidates[0].Pattern != "meta" {
		t.Fatalf("후보 %+v", sc.Candidates)
	}
}

func TestParseCoupangHTMLMostCommonWon(t *testing.T) {
	body := []byte(`<html><body>
	<p>배송비 3,000원</p><p>상품 18,900원</p><p>적립 189원</p><p>18,900원</p>
	</body></html>`)
	sc, err := parseCoupangHTML(body, "https://www.coupang.com/vp/products/333")
	if err != nil {
		t.Fatal(err)
	}
	if sc.Price != 18900 {
		t.Fatalf("최빈값 %d", sc.Price)
	}
}

func TestParseCoupangHTMLBlocked(t *testing.T) {
	body := []byte(`<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD><BODY>Access Denied</BODY></HTML>`)
	sc, err := parseCoupangHTML(body, "https://www.coupang.com/vp/products/444")
	if !errors.Is(err, errBlocked) {
		t.Fatalf("차단 감지 실패: %v", err)
	}
	if !sc.Blocked {
		t.Fatal("Blocked 플래그 없음")
	}
}

func TestParseCoupangHTMLNoPrice(t *testing.T) {
	_, err := parseCoupangHTML([]byte(`<html><body>가격 정보 없음</body></html>`), "https://www.coupang.com/vp/products/555")
	if err == nil {
		t.Fatal("가격 없는 페이지인데 성공")
	}
}

func TestExtractProductIDsDedup(t *testing.T) {
	body := `<a href="/vp/products/11111">a</a><a href="/vp/products/22222">b</a><a href="/vp/products/11111">c</a>`
	ids := extractProductIDs(body, 10)
	if len(ids) != 2 || ids[0] != "11111" || ids[1] != "22222" {
		t.Fatalf("%v", ids)
	}
}

func TestPctHelp(t *testing.T) {
	if got := pct(10000, 8000); got != 20 {
		t.Fatalf("pct %v", got)
	}
	if got := pct(8000, 10000); got != 0 {
		t.Fatalf("음수 할인 %v", got)
	}
	if got := pctF(10000, 10000); got != 0 {
		t.Fatalf("변동 없음 %v", got)
	}
}

func TestParseAPIGatewayError(t *testing.T) {
	_, err := parseAPIProducts([]byte(`{"code":"400","message":"bad request","transactionId":"x"}`))
	if err == nil || !strings.Contains(err.Error(), "400") {
		t.Fatalf("게이트웨이 오류 감지 실패: %v", err)
	}
}

func TestParseEmptyProductData(t *testing.T) {
	ps, err := parseAPIProducts([]byte(`{"rCode":"0","data":{"productData":null}}`))
	if err != nil || len(ps) != 0 {
		t.Fatalf("빈 결과 %v %v", ps, err)
	}
}
