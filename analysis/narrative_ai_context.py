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
from collections import Counter

METHOD = "aggregate_narrative_ai_v2"
MODEL = "gpt-4.1-mini"
MIN_COUNT = 5
BATCH = 24
MAX_CALLS = 6
BACKFILL_CALLS = 16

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
STATUSES = ("supported", "consistent", "review", "insufficient")
TOPICS = frozenset({"migration_policy","humanitarian_situation","border_security",
                    "human_trafficking","human_smuggling","verification_related",
                    "anti_migration_messaging","pro_migration_messaging",
                    "migration_routes","security_related"})
# No operational keyword data submitted, even for these groups.
PROTECTED_TOPICS = {"migration_routes","security_related"}

def semantic_profile(total, votes):
    """General theme consensus from existing in-memory hybrid evidence.
    Require at least two eligible semantic votes and >= 50% of group members.
    Never export member votes, counts, embeddings, or operational content.
    """
    strong = Counter(v for v,b in votes
                     if v in TOPICS and b in {"semantic_only","corroborated"})
    ranked = strong.most_common()
    if not ranked:
        return {"state":"unavailable","topic":"none"}
    best,n = ranked[0]
    if n >= 2 and n * 2 >= total and (len(ranked) == 1 or ranked[1][1] < n):
        return {"state":"consensus","topic":best}
    return {"state":"mixed" if len(ranked)>1 and sum(strong.values())>=2 else "weak","topic":"none"}

def evidence(row, semantic=None):
    """Every valid group enters the review queue; no raw or small keyword cells."""
    label = row.get("label", {})
    topic, posts = label.get("topic"), row.get("posts")
    if type(posts) is not int or posts < 2:
        raise ValueError("Invalid timeline group size")
    if topic not in TOPICS:
        topic = "uncategorized"
    counts = label.get("counts", {})
    words = counts.get("keywords", {})
    if not isinstance(words, dict):
        words = {}
    threshold = max(MIN_COUNT, math.ceil(posts / 4))
    cues = {}
    if topic not in PROTECTED_TOPICS:
        for focus, (_, _, _, aliases) in CUES.items():
            vals = [words.get(a, 0) for a in aliases]
            n = max((v for v in vals if type(v) is int and 0 <= v <= posts), default=0)
            if n >= threshold:
                cues[focus] = n
    topic_counts = counts.get("topics", {})
    if not isinstance(topic_counts, dict):
        topic_counts = {}
    votes = {k:v for k,v in topic_counts.items()
             if k in TOPICS and type(v) is int and MIN_COUNT <= v <= posts}
    signal = semantic if isinstance(semantic,dict) else {}
    state, candidate = signal.get("state"), signal.get("topic")
    if state == "consensus" and candidate in TOPICS:
        pass
    elif state in {"mixed","weak","unavailable"}:
        candidate = "none"
    else:
        state,candidate = "unavailable","none"
    return {"topic":topic,"size":posts if posts>=MIN_COUNT else "2-4",
            "topic_votes":votes,"cue_counts":cues,
            "semantic_state":state,"semantic_topic":candidate}

def fingerprint(e):
    return hashlib.sha256(json.dumps([METHOD,MODEL,e],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def validate(e, status, focus):
    if not isinstance(status,str) or not isinstance(focus,str) or status not in STATUSES:
        return False
    if status == "supported":
        return (focus in e["cue_counts"] and e["topic"] in CUES[focus][0] and
                e["semantic_state"]!="mixed" and
                not (e["semantic_state"]=="consensus" and e["semantic_topic"]!=e["topic"]))
    if focus != "none":
        return False
    if status == "consistent":
        return e["semantic_state"]=="consensus" and e["semantic_topic"]==e["topic"] and e["topic"] in TOPICS
    if status == "review":
        return (bool(e["cue_counts"]) or len(e["topic_votes"]) > 1 or
                e["semantic_state"]=="mixed" or
                (e["semantic_state"]=="consensus" and e["semantic_topic"]!=e["topic"]))
    return True

def record(e, status, focus):
    out = {"method":METHOD,"model":MODEL,"fingerprint":fingerprint(e),
           "assessment":status,"focus":focus,"source":"aggregate_profile_review",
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
              "Counts overlap. Small group size 2-4 has suppressed keyword and vote cells. "
              "Every index must receive one result. A pre-existing topic label is not independently verified. "
              "Choose supported only when a compatible cue clearly describes the broad topic AND the semantic state is not mixed and does not disagree. "
              "The semantic_state and semantic_topic are coarse summaries of existing local multilingual vector votes, not raw text. "
              "If there is no suitable finer cue but semantic consensus matches the existing topic, choose consistent with focus none. "
              "Choose review when semantic consensus disagrees with the existing topic (including uncategorized), "
              "when semantic_state is mixed, for conflicting cues, an unclassified group with a cue, or mixed topic votes. "
              "Otherwise choose insufficient with focus none; do not infer missing content. "
              "For consistent, review or insufficient return focus none. Do not equate topic labels with verified facts. "
              "No free-form text. Vocabulary: "+json.dumps(mapping,ensure_ascii=False))
    body = {"model":MODEL,"store":False,"instructions":prompt,
            "input":json.dumps(payload,ensure_ascii=False),"max_output_tokens":2400,
            "text":{"format":{"type":"json_schema","name":"narrative_context_v2","strict":True,"schema":schema}}}
    req = urllib.request.Request("https://api.openai.com/v1/responses",data=json.dumps(body).encode(),
        headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=45) as reply:
        raw = json.load(reply)
    if raw.get("status") != "completed":
        raise RuntimeError("AI response incomplete")
    parts = [p["text"] for item in raw.get("output",[]) if item.get("type")=="message"
             for p in item.get("content",[]) if p.get("type")=="output_text"]
    return json.loads("".join(parts))["results"]

def enrich(data, previous, call=None, max_calls=MAX_CALLS, semantic_profiles=None):
    """Review all groups, sharing a result only when the exact allowed evidence matches."""
    if type(max_calls) is not int or not 0 <= max_calls <= BACKFILL_CALLS:
        raise ValueError("Invalid AI call budget")
    rows = data["timelines"]
    cache = {}
    semantic_profiles = semantic_profiles or {}
    # Revalidate cached results against current exact evidence, including semantic profile.
    for r in previous.get("timelines",[]):
        old = r.get("ai_context")
        if not isinstance(old,dict) or old.get("method") != METHOD:
            continue
        fp = old.get("fingerprint")
        if isinstance(fp,str) and len(fp)==64:
            cache[fp] = (old.get("assessment"),old.get("focus"))
    profiles = {}
    summary = {"method":METHOD,"model":MODEL,"groups":len(rows),"eligible":len(rows),
               "no_public_cue":0,"outside_scope":0,"reused":0,"calls":0,"errors":0,
               "supported":0,"consistent":0,"review":0,"insufficient":0,"pending":0,
               "semantic_consensus_groups":0,
               "max_calls":max_calls,"api_available":call is not None,"classification_validated":False,
               "scope":"all_narrative_groups_aggregate_profiles_no_raw_text_no_individual_data",
               "profiles_total":0,"profiles_reviewed":0,"profiles_new":0,
               "reviewed_groups":0,"reviewed_group_member_records":0,
               "group_member_records":sum(r["posts"] for r in rows),
               "processed_corpus_records":data.get("corpus_topic_summary",{}).get("compatible_vector_posts"),
               "group_results_shared_by_identical_profile":True}
    for r in rows:
        r.pop("ai_context",None)
        e = evidence(r,semantic_profiles.get(r.get("narrative_id")))
        fp = fingerprint(e)
        if e["semantic_state"]=="consensus":
            summary["semantic_consensus_groups"] += 1
        if not e["cue_counts"]:
            summary["no_public_cue"] += 1
        entry = profiles.setdefault(fp,{"e":e,"rows":[]})
        entry["rows"].append(r)
    summary["profiles_total"] = len(profiles)
    def apply(entry, status, focus, origin):
        for r in entry["rows"]:
            r["ai_context"] = {**record(entry["e"],status,focus),"result_origin":origin}
    queue = []
    for fp,entry in profiles.items():
        if fp in cache and validate(entry["e"],*cache[fp]):
            apply(entry,*cache[fp],"cached_profile")
            summary["reused"] += len(entry["rows"])
        else:
            queue.append(entry)
    # First cover largest numbers of waiting groups, then prefer informative profiles.
    queue.sort(key=lambda e:(-len(e["rows"]),not bool(e["e"]["cue_counts"]),fingerprint(e["e"])))
    if call:
        for i in range(0,min(len(queue),BATCH*max_calls),BATCH):
            items = queue[i:i+BATCH]
            summary["calls"] += 1
            try:
                result = call([x["e"] for x in items])
                if not isinstance(result,list) or len(result)!=len(items):
                    raise ValueError("Invalid response size")
                by_index = {}
                for x in result:
                    idx = x["index"]
                    if type(idx) is not int or not 0 <= idx < len(items) or idx in by_index:
                        raise ValueError("Invalid response index")
                    by_index[idx] = x
                # Preserve valid results even if one model result is inconsistent.
                bad = False
                for idx,entry in enumerate(items):
                    x=by_index[idx]
                    if not validate(entry["e"],x.get("assessment"),x.get("focus")):
                        bad = True
                        continue
                    apply(entry,x["assessment"],x["focus"],"new_profile")
                    summary["profiles_new"] += 1
                if bad:
                    summary["errors"] += 1
            except Exception:
                # Do not log request content, credentials, or model output.
                summary["errors"] += 1
                break
    for r in rows:
        if r.get("ai_context"):
            summary[r["ai_context"]["assessment"]] += 1
            summary["reviewed_group_member_records"] += r["posts"]
    summary["reviewed_groups"] = sum(summary[s] for s in STATUSES)
    summary["pending"] = summary["eligible"]-summary["reviewed_groups"]
    summary["profiles_reviewed"] = sum(all("ai_context" in r for r in e["rows"]) for e in profiles.values())
    data["ai_context_summary"] = summary
    return summary

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeline",type=Path,required=True)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--max-calls",type=int,default=MAX_CALLS)
    parser.add_argument("--semantic-profiles",type=Path)
    args=parser.parse_args()
    data=json.loads(args.timeline.read_text(encoding="utf-8"))
    previous=json.loads(args.previous.read_text(encoding="utf-8")) if args.previous.exists() else {}
    semantic = json.loads(args.semantic_profiles.read_text(encoding="utf-8")) if args.semantic_profiles else {}
    if args.semantic_profiles and set(semantic) != {r["narrative_id"] for r in data["timelines"]}:
        raise ValueError("Semantic profiles do not match current timeline")
    summary=enrich(data,previous,model_batch if os.getenv("OPENAI_API_KEY") else None,args.max_calls,semantic)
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


