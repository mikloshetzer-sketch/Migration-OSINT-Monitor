"""Bounded AI interpretation of pre-existing aggregate narrative groups.

No source database, raw text, links, authors, geography, or operational detail
is submitted. Outputs are controlled labels, not factual summaries.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import urllib.request

METHOD = "aggregate_narrative_ai_v1"
MODEL = "gpt-4.1-mini"
MIN_COUNT = 5
BATCH = 8
MAX_CALLS = 6

# Fixed broad public-discourse cues. Multiple aliases are not additive: counts
# are overlapping keyword totals, so use max rather than sum.
# ID: (compatible themes, Hungarian label, English label, recognised aliases)
CUES = {
    "asylum": (("migration_policy", "humanitarian_situation"), "Menekültügyi szabályozás", "Asylum policy", ("asylum system","asylum seekers","asylbewerber","demandeurs d asile","solicitantes de asilo","menedékjog")),
    "return_policy": (("migration_policy",), "Deportálás és visszaküldés", "Deportation and return policy", ("deportation","deportations","deportación","deportaciones","abschiebung","депортация","kiutasítás")),
    "regulation": (("migration_policy",), "Migrációs jog és szabályozás", "Migration law and regulation", ("immigration law","immigration reform","migration pact","migration policy","migrationspolitik","politique migratoire","política migratoria")),
    "border_policy": (("border_security","migration_policy"), "Határvédelem és ellenőrzés közpolitikája", "Border control policy", ("border security","border controls","border protection","border checks","grenzschutz","border enforcement","مراقبة الحدود")),
    "humanitarian_crisis": (("humanitarian_situation",), "Humanitárius válság", "Humanitarian crisis", ("humanitarian crisis","crise humanitaire","crisis humanitaria","بحران انسانی","أزمة إنسانية")),
    "refugee_aid": (("humanitarian_situation",), "Menekültek ellátása", "Refugee assistance", ("refugee camp","refugee camps","humanitarian aid","aide humanitaire","ayuda humanitaria")),
    "maritime_safety": (("humanitarian_situation",), "Tengeri humanitárius kockázatok", "Maritime humanitarian risks", ("naufragio","shipwreck","shipwrecks","search and rescue","rescue operation")),
    "trafficking": (("human_trafficking",), "Emberkereskedelem közéleti témája", "Human trafficking discourse", ("human trafficking","trafficking victims","trata de personas","traite des êtres humains")),
    "exploitation": (("human_trafficking",), "Kizsákmányolás és kényszermunka", "Exploitation and forced labour", ("forced labor","forced labour","sexual exploitation","travail forcé","trabajo forzoso")),
    "smuggling_discourse": (("human_smuggling",), "Embercsempészet közéleti témája", "Migrant smuggling discourse", ("migrant smuggling","people smuggling","human smuggling","migrant smugglers","people smuggler","people smugglers","human smugglers","göçmen kaçakçılığı")),
    "verification": (("verification_related",), "Információellenőrzés és dezinformációs közbeszéd", "Verification and disinformation discourse", ("fake news","disinformation","misinformation","desinformación","désinformation","fact check","fact checking")),
    "immigration_debate": (("anti_migration_messaging","pro_migration_messaging","migration_policy"), "Migrációs közéleti vita", "Public migration debate", ("anti immigration","pro immigration","anti-immigration","pro-immigration","immigration debate")),
}
STATUSES = ("supported", "review", "insufficient")
TOPICS = frozenset({"migration_policy","humanitarian_situation","border_security",
                    "human_trafficking","human_smuggling","verification_related",
                    "anti_migration_messaging","pro_migration_messaging",
                    "migration_routes","security_related"})
# No operational routes/security groups submitted.
SKIP = {"migration_routes","security_related"}

def evidence(row):
    label = row.get("label", {})
    topic, posts = label.get("topic"), row.get("posts")
    if topic not in TOPICS or topic in SKIP or type(posts) is not int or posts < MIN_COUNT:
        return None
    counts = label.get("counts", {})
    words = counts.get("keywords", {})
    if not isinstance(words, dict):
        return None
    threshold = max(MIN_COUNT, math.ceil(posts / 4))
    cues = {}
    for focus, (_, _, _, aliases) in CUES.items():
        vals = [words.get(a, 0) for a in aliases]
        n = max((v for v in vals if type(v) is int and 0 <= v <= posts), default=0)
        if n >= threshold:
            cues[focus] = n
    votes = counts.get("topics", {}).get(topic, 0)
    if type(votes) is not int or not 0 <= votes <= posts:
        votes = 0
    return {"topic": topic, "posts": posts, "topic_votes": votes, "cue_counts": cues}

def fingerprint(e):
    return hashlib.sha256(json.dumps([METHOD,MODEL,e],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def validate(e, status, focus):
    if not isinstance(status,str) or not isinstance(focus,str) or status not in STATUSES:
        return False
    if status == "supported":
        return focus in e["cue_counts"] and e["topic"] in CUES[focus][0]
    return focus == "none"

def record(e, status, focus):
    out = {"method":METHOD,"model":MODEL,"fingerprint":fingerprint(e),
           "assessment":status,"focus":focus,"source":"aggregate_controlled_cues",
           "validated_accuracy":False}
    if status == "supported":
        out.update(title_hu=CUES[focus][1], title_en=CUES[focus][2],
                   cue_records=e["cue_counts"][focus])
    return out

def model_batch(batch):
    props = {"index":{"type":"integer"},"assessment":{"type":"string","enum":list(STATUSES)},
             "focus":{"type":"string","enum":["none",*CUES]}}
    schema = {"type":"object","properties":{"results":{"type":"array","items":{
        "type":"object","properties":props,"required":list(props),"additionalProperties":False}}},
        "required":["results"],"additionalProperties":False}
    # IDs local to one batch; no group identifiers.
    payload = [{"index":i,**e} for i,e in enumerate(batch)]
    mapping = {k:{"compatible_topics":v[0],"meaning":v[2]} for k,v in CUES.items()}
    prompt = ("Interpret aggregate public-discourse keyword counts, never infer a specific claim, "
              "event, person, behaviour, causation, migration route, or actual repost. "
              "Counts overlap. For every index, choose supported only when one compatible cue "
              "clearly describes the broad topic; choose review for conflicting cues; choose "
              "insufficient when evidence does not establish a clear thematic focus. "
              "For review or insufficient return focus none. Do not equate topic labels with verified facts. "
              "No free-form text. Vocabulary: "+json.dumps(mapping,ensure_ascii=False))
    body = {"model":MODEL,"store":False,"instructions":prompt,
            "input":json.dumps(payload,ensure_ascii=False),"max_output_tokens":900,
            "text":{"format":{"type":"json_schema","name":"narrative_context_v1","strict":True,"schema":schema}}}
    req = urllib.request.Request("https://api.openai.com/v1/responses",data=json.dumps(body).encode(),
        headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=45) as reply:
        raw = json.load(reply)
    if raw.get("status") != "completed":
        raise RuntimeError("AI response incomplete")
    parts = [p["text"] for item in raw.get("output",[]) if item.get("type")=="message"
             for p in item.get("content",[]) if p.get("type")=="output_text"]
    return json.loads("".join(parts))["results"]

def enrich(data, previous, call=None, max_calls=MAX_CALLS):
    prior = {r.get("narrative_id"):r.get("ai_context") for r in previous.get("timelines",[])}
    rows = data["timelines"]
    pending = []
    summary = {"method":METHOD,"model":MODEL,"groups":len(rows),"eligible":0,
               "no_public_cue":0,"outside_scope":0,"reused":0,"calls":0,"errors":0,
               "supported":0,"review":0,"insufficient":0,"pending":0,
               "max_calls":max_calls,"api_available":call is not None,"classification_validated":False,
               "scope":"aggregate_only_no_raw_text_no_individual_data"}
    for r in rows:
        r.pop("ai_context",None)
        e = evidence(r)
        if e is None:
            summary["outside_scope"] += 1
            continue
        if not e["cue_counts"]:
            summary["no_public_cue"] += 1
            continue
        summary["eligible"] += 1
        old = prior.get(r.get("narrative_id"))
        if isinstance(old,dict) and old.get("fingerprint")==fingerprint(e) and validate(e,old.get("assessment"),old.get("focus")):
            r["ai_context"] = record(e,old["assessment"],old["focus"])
            summary["reused"] += 1
        else:
            pending.append((r,e))
    # Prioritise cross-platform groups, then size. Cache avoids repeating unchanged groups.
    pending.sort(key=lambda pair:(pair[0].get("first_cross_platform_seconds") is None,-pair[1]["posts"],str(pair[0].get("narrative_id"))))
    if call:
        for i in range(0,min(len(pending),BATCH*max_calls),BATCH):
            items = pending[i:i+BATCH]
            summary["calls"] += 1
            try:
                result = call([e for _,e in items])
                if not isinstance(result,list) or len(result)!=len(items):
                    raise ValueError("Invalid response size")
                by_index = {}
                for x in result:
                    idx = x["index"]
                    if type(idx) is not int or not 0 <= idx < len(items) or idx in by_index:
                        raise ValueError("Invalid response index")
                    if not validate(items[idx][1],x["assessment"],x["focus"]):
                        raise ValueError("Unsupported focus")
                    by_index[idx] = x
                for idx,(r,e) in enumerate(items):
                    x=by_index[idx]
                    r["ai_context"]=record(e,x["assessment"],x["focus"])
            except Exception:
                # Do not log request content, credentials, or model output.
                summary["errors"] += 1
                break
    for r in rows:
        if r.get("ai_context"):
            summary[r["ai_context"]["assessment"]] += 1
    summary["pending"] = summary["eligible"]-sum(summary[s] for s in STATUSES)
    data["ai_context_summary"] = summary
    return summary

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeline",type=Path,required=True)
    parser.add_argument("--previous",type=Path,required=True)
    args=parser.parse_args()
    data=json.loads(args.timeline.read_text(encoding="utf-8"))
    previous=json.loads(args.previous.read_text(encoding="utf-8")) if args.previous.exists() else {}
    summary=enrich(data,previous,model_batch if os.getenv("OPENAI_API_KEY") else None)
    # Atomic replacement; existing validated timeline remains if interrupted.
    fd,tmp=tempfile.mkstemp(dir=args.timeline.parent,prefix=".ai-context-")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,ensure_ascii=False,allow_nan=False)
        os.replace(tmp,args.timeline)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(json.dumps(summary,ensure_ascii=False))

if __name__=="__main__":
    main()
