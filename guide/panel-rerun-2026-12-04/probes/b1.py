import concurrent.futures as cf, urllib.request, urllib.error, collections
urls = [f"http://127.0.0.1:8000/api/projects/alpha-l3/{p}" for p in ("flags", "map", "actions")]
def get(u):
    try: return urllib.request.urlopen(u, timeout=30).status
    except urllib.error.HTTPError as e: return e.code
for run in range(3):
    with cf.ThreadPoolExecutor(8) as ex: print(collections.Counter(ex.map(get, urls * 67)))
