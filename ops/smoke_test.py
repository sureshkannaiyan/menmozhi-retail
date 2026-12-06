import os, sys, requests
BASE=os.getenv("BASE_URL","http://127.0.0.1:8000")
checks=[("/healthz",200),("/readyz",200),("/docs",200)]
failed=[]
for path, expected in checks:
    try:
        r=requests.get(BASE+path,timeout=8)
        ok=r.status_code==expected
        print(("PASS" if ok else "FAIL"),path,r.status_code, r.text[:180])
        if not ok: failed.append(path)
    except Exception as e:
        print("FAIL",path,str(e)); failed.append(path)
sys.exit(1 if failed else 0)
