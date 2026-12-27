import json,os,urllib.request,urllib.parse,re,collections,sys
K=os.environ["DART_API_KEY"].strip()
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36","Referer":"https://m.stock.naver.com/"}
def get(u,p=None,t=30):
    if p:u+="?"+urllib.parse.urlencode(p)
    return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=t).read()
def T(name,f):
    print("=====",name)
    try:f()
    except Exception as e:print("ERR",type(e).__name__,str(e).replace(K,"***")[:300])
def nav():
    st=collections.Counter();ex=[]
    for p in range(1,20):
        d=json.loads(get("https://m.stock.naver.com/api/stocks/marketValue/KOSDAQ",{"page":p,"pageSize":100}))
        for s in d["stocks"]:
            k=(s["tradeStopType"]["name"],s["tradableStatusCode"],s["tradableStatus"]);st[k]+=1
            if k[0]!="TRADING" or k[1]!="ok": ex.append((s["itemCode"],s["stockName"],k,s["localTradedAt"][:10]))
        if len(d["stocks"])<100:break
    print(p,d.get("totalCount"),st);print(ex[:12])
def adm():
    for u in("https://finance.naver.com/sise/management.naver","https://finance.naver.com/sise/trading_halt.naver"):
        h=get(u).decode("euc-kr","replace");r=re.findall(r'code=(\w{6})"[^>]*>([^<]+)</a>',h);print(u,len(h),len(r),r[:5])
        i=h.find(r[0][0]) if r else 0;print(re.sub(r"\s+"," ",h[i-200:i+900]))
def mk():
    for api in("https://m.stock.naver.com/api/stock/%s/basic","https://m.stock.naver.com/api/stock/%s/integration"):
        d=json.loads(get(api%"096040"));print(json.dumps(d,ensure_ascii=False)[:1500])
def i3():
    c=collections.Counter();keep=[]
    for b,e in(("20261001","20261227"),("20260701","20260930")):
        p=1
        while 1:
            d=json.loads(get("https://opendart.fss.or.kr/api/list.json",{"crtfc_key":K,"bgn_de":b,"end_de":e,"pblntf_detail_ty":"I003","page_no":p,"page_count":100}))
            if d["status"]!="000":print(d["status"],d.get("message"));break
            for r in d["list"]:
                t=re.sub(r"\s+"," ",r["report_nm"]).strip();c[t]+=1
                if re.search("관리종목|시가총액|상장폐지|투자유의|우려",t):keep.append((r["rcept_dt"],r["stock_code"],r["corp_name"],t,r["flr_nm"],r["rcept_no"]))
            if p>=d["total_page"]:break
            p+=1
        print(b,d.get("total_count"),d.get("total_page"))
    for t,n in c.most_common(70):print(n,t)
    print("--- keep",len(keep))
    for k in keep[:60]:print(k)
    for k in keep:
        if k[1] in("080470","225590","115570","023150"):print("**",k)
def q3():
    # corp codes
    import zipfile,io,xml.etree.ElementTree as ET
    z=zipfile.ZipFile(io.BytesIO(get("https://opendart.fss.or.kr/api/corpCode.xml",{"crtfc_key":K},90)))
    m={}
    for e in ET.fromstring(z.read(z.namelist()[0])).iter("list"):
        s=e.findtext("stock_code","").strip()
        if s:m[s]=e.findtext("corp_code")
    print(len(m))
    for rc in("11014","11013"):
        d=json.loads(get("https://opendart.fss.or.kr/api/fnlttMultiAcnt.json",{"crtfc_key":K,"corp_code":",".join(m[c] for c in("066360","046940") if c in m),"bsns_year":"2026","reprt_code":rc}))
        for r in d.get("list",[]):
            if r["account_nm"] in("영업이익","자본총계","매출액") :print(rc,{k:r.get(k) for k in("stock_code","fs_div","account_nm","thstrm_dt","thstrm_amount","thstrm_add_amount","frmtrm_dt","frmtrm_amount","frmtrm_add_amount","ord")})

def adm2():
    h=get("https://finance.naver.com/sise/management.naver").decode("euc-kr","replace")
    print(h[:300]); import re as R
    print(set(R.findall(r'(?:href|src)="([^"]*(?:manage|code|stock)[^"]*)"',h)).__repr__()[:1500])
    i=h.find("관리종목");print(R.sub(r"\s+"," ",h[i-300:i+1500]))
def kind():
    b=urllib.parse.urlencode({"method":"searchAdminIssueSub","currentPageSize":"3000","pageIndex":"1","orderMode":"1","orderStat":"D","searchMode":"","searchCodeType":"","searchCorpName":"","repIsuSrtCd":"","forward":"adminissue_down","marketType":""}).encode()
    for f in(b,b.replace(b"adminissue_down",b"adminissue_sub")):
        q=urllib.request.Request("https://kind.krx.co.kr/investwarn/adminissue.do",data=f,headers={"User-Agent":UA["User-Agent"],"Referer":"https://kind.krx.co.kr/investwarn/adminissue.do?method=searchAdminIssueMain"})
        r=urllib.request.urlopen(q,timeout=40);h=r.read();print(r.headers.get("Content-Type"),len(h))
        for e in("utf-8","euc-kr"):
            try:t=h.decode(e);print(e);break
            except Exception:pass
        print(re.sub(r"\s+"," ",re.sub(r"<[^>]+>","|",t))[:2500]); print(t[:600])
def basic():
    for c in("066410","344860","115570"):
        for a in("https://m.stock.naver.com/api/stock/%s/basic","https://m.stock.naver.com/api/stock/%s/integration"):
            t=get(a%c).decode();print(c,a[-12:],len(t),[t[max(0,m.start()-120):m.start()+60] for m in re.finditer("관리|투자주의|ADMIN|manag|warn",t)][:4]); 
            if a.endswith("basic"):print(t[:1800])
    for u in("https://stock.naver.com/api/domestic/market/stock/default?marketType=ALL&orderType=management&startIdx=0&pageSize=5","https://m.stock.naver.com/api/stocks/management/KOSDAQ?page=1&pageSize=5","https://m.stock.naver.com/api/stocks/management?page=1&pageSize=5"):
        try:print(u,get(u)[:500].decode())
        except Exception as e:print(u,e)
def mh():
    d=json.loads(get("https://opendart.fss.or.kr/api/list.json",{"crtfc_key":K,"bgn_de":"20261201","end_de":"20261205","pblntf_ty":"I","page_no":1,"page_count":100}))
    print(d["total_page"])
    for p in range(1,d["total_page"]+1):
        for r in json.loads(get("https://opendart.fss.or.kr/api/list.json",{"crtfc_key":K,"bgn_de":"20261201","end_de":"20261205","pblntf_ty":"I","page_no":p,"page_count":100}))["list"]:
            if r["stock_code"]=="023150" or "유가증권시장본부"==r["flr_nm"] and re.search("안내|지정",r["report_nm"]):print(r["rcept_dt"],r["stock_code"],r["corp_name"],r["report_nm"],r["flr_nm"],r["rcept_no"])
for n,f in(("adm2",adm2),("kind",kind),("basic",basic),("mh",mh)):T(n,f)
