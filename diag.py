import os,time,json,urllib.request,urllib.parse,sys,gzip
sys.path.insert(0,'.')
import industry
K=os.environ["DART_API_KEY"].strip()
c=industry._corps(K); ids=sorted(set(c.values())); print(len(ids),flush=True)
def t(n,off,y,rc,gz=False):
    s=time.time();u="https://opendart.fss.or.kr/api/fnlttMultiAcnt.json?"+urllib.parse.urlencode({"crtfc_key":K,"corp_code":",".join(ids[off:off+n]),"bsns_year":y,"reprt_code":rc})
    h={"User-Agent":"Mozilla/5.0"}
    if gz:h["Accept-Encoding"]="gzip"
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=h),timeout=20);t1=time.time()-s;b=b""
        while time.time()-s<45:
            x=r.read(65536)
            if not x:break
            b+=x
        z=b
        if r.headers.get("Content-Encoding")=="gzip":z=gzip.decompress(b)
        try:st=json.loads(z)["status"]
        except Exception as e:st=repr(z[:120])
        print(n,off,y,rc,gz,"first %.1f total %.1f bytes %d/%d"%(t1,time.time()-s,len(b),len(z)),st,flush=True)
    except Exception as e:print(n,off,y,rc,gz,type(e).__name__,"%.1f"%(time.time()-s),flush=True)
t(100,2000,2026,"11011");t(100,2000,2025,"11011");t(100,2000,2025,"11011",True);t(30,2000,2025,"11011");t(100,3000,2025,"11011");t(100,0,2025,"11011");t(100,2000,2026,"11014")
