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
for n,f in(("nav",nav),("adm",adm),("basic",mk),("q3",q3),("i3",i3)):T(n,f)
