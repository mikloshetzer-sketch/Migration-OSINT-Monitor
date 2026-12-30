"""One-time, local, read-only Inoreader metadata-coverage check."""
from datetime import datetime, timezone
from collections import Counter
from pathlib import Path
from inoreader_sample_lexicon import lexical
import getpass
import os
import hmac
import json
import secrets
import sys
import time
import webbrowser
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

BASE = "https://www.inoreader.com"
REDIRECT = "http://localhost:3000/api/inoreader/callback"
FOLDER = "INOREADER_API_TEST"
LIMIT = 10
FEED_LIMIT = 6

class ProbeError(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

SAFE_ERROR_CODES = {"invalid_request","invalid_client","invalid_grant",
                    "unauthorized_client","unsupported_grant_type","invalid_scope",
                    "access_denied","server_error","temporarily_unavailable",
                    "invalid_token","insufficient_scope"}
def safe_error_code(raw):
    try:
        body = json.loads(raw)
        value = body.get("error") if isinstance(body,dict) else None
        if isinstance(value,str) and value in SAFE_ERROR_CODES:
            return value
    except (ValueError,TypeError):
        pass
    # Match only known, non-sensitive categories, never print the response itself.
    body = raw.decode("utf-8",errors="replace").lower()
    for phrase, label in (
        ("mandatory parameter", "mandatory_parameter_missing"),
        ("invalid grant", "invalid_grant"),
        ("invalid client", "invalid_client"),
        ("invalid scope", "invalid_scope"),
        ("invalid stream", "invalid_stream"),
        ("stream not found", "stream_not_found"),
        ("not supported", "unsupported_operation"),
        ("not authorized", "not_authorized"),
        ("permission denied", "permission_denied"),
    ):
        if phrase in body:
            return label
    return "UNKNOWN_ERROR"

def request_json(path, token=None, form=None, stage="API"):

    if not path.startswith("/") or path.startswith("//"):
        raise ProbeError("Érvénytelen API-útvonal.")
    headers = {"Accept":"application/json","User-Agent":"Inoreader-ReadOnly-Sample/1.0"}
    body = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode()
    try:
        with build_opener(NoRedirect()).open(Request(BASE+path, data=body, headers=headers), timeout=30) as r:
            raw = r.read(8_000_001)
            if len(raw) > 8_000_000:
                raise ProbeError("Az API-válasz túl nagy.")
            data = json.loads(raw)
    except HTTPError as e:
        try:
            code=safe_error_code(e.read(8192))
        except Exception:
            code="UNKNOWN_ERROR"
        raise ProbeError(stage+": HTTP "+str(e.code)+"; error_code="+code) from None
    except (URLError, TimeoutError, ValueError):
        raise ProbeError(stage+": hálózati vagy válaszformátum-hiba.") from None
    if not isinstance(data, dict):
        raise ProbeError("Érvénytelen API-válasz.")
    return data

def authenticate(client_id, client_secret, *, return_tokens=False):
    expected = secrets.token_urlsafe(32)
    result = {}
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            p = urlsplit(self.path)
            q = parse_qs(p.query)
            if p.path != "/api/inoreader/callback":
                self.send_error(404)
                return
            state = q.get("state", [""])[0]
            if not hmac.compare_digest(state, expected):
                self.send_error(400, "Invalid state")
                return
            if q.get("error"):
                result["error"] = True
            elif q.get("code", [""])[0]:
                result["code"] = q["code"][0]
            else:
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type","text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write("Visszatérhetsz a tesztprogram ablakába. Zárd be ezt a lapot.".encode())
    try:
        server = HTTPServer(("127.0.0.1",3000), Callback)
    except OSError:
        raise ProbeError("A 3000-es helyi port foglalt; ne állíts le ismeretlen programot.") from None
    with server:
        server.timeout = 1
        query = urlencode({"client_id":client_id,"redirect_uri":REDIRECT,
                           "response_type":"code","scope":"read","state":expected})
        if not webbrowser.open(BASE+"/oauth2/auth?"+query):
            raise ProbeError("Nem sikerült megnyitni a böngészőt.")
        print("A böngészőben hagyd jóvá a csak olvasási jogosultságot (3 perc).")
        deadline = time.monotonic()+180
        while not result and time.monotonic()<deadline:
            server.handle_request()
    if not result.get("code"):
        raise ProbeError("A jóváhagyás elmaradt vagy lejárt.")
    print("1/3 OAuth tokenváltás...")
    token = request_json("/oauth2/token",stage="OAUTH_TOKEN",form={
        "code":result["code"],"redirect_uri":REDIRECT,"client_id":client_id,
        "client_secret":client_secret,"scope":"read","grant_type":"authorization_code"})
    access = token.get("access_token")
    if not isinstance(access,str) or not access or token.get("scope") != "read":
        raise ProbeError("Nem igazolt az olvasási jogosultság.")
    print("1/3 OAuth tokenváltás: OK (csak olvasás).")
    return token if return_tokens else access

def choose_feeds(data):
    subscriptions = data.get("subscriptions")
    if not isinstance(subscriptions,list):
        raise ProbeError("Nincs érvényes feliratkozáslista.")
    selected = [
        f for f in subscriptions if isinstance(f,dict) and
        isinstance(f.get("categories"),list) and
        any(isinstance(c,dict) and c.get("label")==FOLDER for c in f["categories"])
    ]
    if len(selected)!=FEED_LIMIT:
        raise ProbeError("A tesztmappában pontosan hat jóváhagyott forrás legyen. Találatok száma: "+str(len(selected)))
    ids = []
    for f in selected:
        if f.get("feedType")!="facebook":
            raise ProbeError("Legalább egy forrást az API nem Facebook-típusúnak jelöl.")
        if not isinstance(f.get("id"),str) or not f["id"].startswith("feed/"):
            raise ProbeError("A Facebook feed-azonosító formátuma nem ismert.")
        ids.append(f["id"])
    if len(set(ids))!=FEED_LIMIT:
        raise ProbeError("A hat forrásnak különbözőnek kell lennie.")
    return ids

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in {"script","style"}:
            self.hidden += 1
    def handle_endtag(self, tag):
        if tag in {"script","style"}:
            self.hidden = max(0,self.hidden-1)
    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def body_text(item):
    summary = item.get("summary")
    html = summary.get("content") if isinstance(summary,dict) else None
    if not isinstance(html,str):
        return ""
    parser = VisibleText()
    parser.feed(html)
    return " ".join(" ".join(parser.parts).split())

def positive_number(v):
    if isinstance(v,str) and v.isascii() and v.isdigit() and len(v)<=18:
        v=int(v)
    return type(v) in (int,float) and 0<v<10**18

def ingestion_valid(item):
    # The documented values may be digit strings; verify scale and range.
    for field,scale in (("crawlTimeMsec",1000),("timestampUsec",1000000)):
        v=item.get(field)
        if positive_number(v):
            seconds=float(v)/scale
            if 946684800 <= seconds <= time.time()+300:
                return True
    return False

def topic_sample(texts):
    # Only unique normalized text within this sample, no persistent fingerprint.
    unique = set(" ".join(t.casefold().split())[:2500] for t in texts if len(t.strip())>=30)
    labels = Counter(lexical(t) for t in unique)
    keys=("policy_legal","humanitarian_services","public_discourse","other_policy","uncertain")
    # Suppress the whole breakdown if complementary counts could reveal small cells.
    counts={k:labels[k] for k in keys}
    publish=len(unique)>=10 and all(n==0 or n>=5 for n in counts.values())
    return {"method":"publisher_public_policy_lexical_sample_v1",
            "unique_usable_texts":len(unique),
            "topic_counts":counts if publish else None,
            "minimum_cell_texts":5,
            "classification_validated":False,
            "representative":False,
            "time_basis":"sample_utc_not_publication",
            "matched_individual_posts":False}

def http_link(v):
    if not isinstance(v,str):
        return False
    try:
        p = urlsplit(v)
        return p.scheme in ("https","http") and bool(p.hostname)
    except ValueError:
        return False

def summarize(response):
    items = response.get("items")
    if not isinstance(items,list) or len(items)>LIMIT:
        raise ProbeError("Érvénytelen vagy túl nagy tétellista.")
    out = {"status":"OK" if items else "EMPTY_SAMPLE", "sample_limit":LIMIT,
           "items_returned":len(items),"invalid_items":0,"nonempty_summary_text":0,
           "summary_at_least_100_chars":0,"nonempty_title":0,
           "published_field_present":0,"ingestion_timestamp_present":0,
           "canonical_http_link_present":0}
    for item in items:
        if not isinstance(item,dict):
            out["invalid_items"]+=1
            continue
        t = body_text(item)
        out["nonempty_summary_text"]+=bool(t)
        out["summary_at_least_100_chars"]+=len(t)>=100
        out["nonempty_title"]+=isinstance(item.get("title"),str) and bool(item["title"].strip())
        out["published_field_present"]+=positive_number(item.get("published"))
        out["ingestion_timestamp_present"]+=ingestion_valid(item)
        canonical=item.get("canonical")
        out["canonical_http_link_present"]+=isinstance(canonical,list) and any(isinstance(c,dict) and http_link(c.get("href")) for c in canonical)
    out["content_saved"]=False
    out["credentials_saved"]=False
    return out

def collect(access):
    print("Feliratkozások ellenőrzése...")
    feeds=choose_feeds(request_json("/reader/api/0/subscription/list", token=access,stage="SUBSCRIPTIONS"))
    reports=[]
    texts=[]
    for number,feed in enumerate(feeds,1):
        print(f"Minta lekérése: {number}/{len(feeds)}")
        response=request_json("/reader/api/0/stream/contents/"+quote(feed,safe="")+"?n="+str(LIMIT),token=access,stage="STREAM_"+str(number))
        reports.append(summarize(response))
        texts.extend(body_text(x) for x in response["items"] if isinstance(x,dict))
        del response
    if not all(r["status"]=="OK" and r["nonempty_summary_text"]>0 for r in reports):
        raise ProbeError("Legalább egy forrás üres vagy nem adott szöveget; a korábbi JSON változatlan.")
    total={"status":"OK","sources_tested":len(reports),"sample_limit_per_source":LIMIT,
           "sample_limit_total":len(reports)*LIMIT,
           "sources_with_records":len(reports),"sources_with_text":len(reports)}
    for key in ("items_returned","invalid_items","nonempty_summary_text",
                "summary_at_least_100_chars","nonempty_title",
                "published_field_present","ingestion_timestamp_present","canonical_http_link_present"):
        total[key]=sum(r[key] for r in reports)
    total.update(source_field_coverage=[{"sample_number":i,**r} for i,r in enumerate(reports,1)],
                 content_saved=False,credentials_saved=False,provider="inoreader",platform="facebook",
                 schema_version=2,sampled_at=datetime.now(timezone.utc).isoformat(),
                 public_policy_topic_sample=topic_sample(texts))
    return total

def write_summary(total, target):
    tmp=target.with_suffix(".tmp")
    tmp.write_text(json.dumps(total,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    tmp.replace(target)

def main():
    access=os.environ.pop("INOREADER_ONESHOT_ACCESS_TOKEN","").strip()
    if not access:
        raise ProbeError("Hiányzik az INOREADER_ONESHOT_ACCESS_TOKEN GitHub secret.")
    target=Path(__file__).resolve().parents[1]/"inoreader-public-topic-sample.json"
    total=collect(access)
    del access
    write_summary(total,target)
    print("INOREADER_SAMPLE_OK")
    print("Források:",total["sources_tested"],"Rekordok:",total["items_returned"],
          "Szövegek:",total["nonempty_summary_text"],"Mintavétel UTC:",total["sampled_at"])
    return 0

if __name__=="__main__":
    try:
        sys.exit(main())
    except ProbeError as e:
        print("TESZT MEGÁLLT:",e)
        sys.exit(1)
    except (KeyboardInterrupt,EOFError):
        print("Megszakítva.")
        sys.exit(1)
    except Exception:
        print("TESZT MEGÁLLT: váratlan hiba; nyers válasz vagy hitelesítő adat nem jelenik meg.")
        sys.exit(1)


