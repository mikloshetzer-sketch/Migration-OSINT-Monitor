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

METHOD = "aggregate_narrative_ai_v3"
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
# Additional broad thematic focuses, not routes, locations or operational instructions.
CUES.update({
    "flow_statistics": (("migration_routes",), "Migrációs trendek és statisztikák", "Migration trends and statistics", ()),
    "public_security": (("security_related",), "Közbiztonsági és migrációs közpolitikai vita", "Public security and migration policy debate", ()),
})
STATUSES = ("supported", "candidate", "consistent", "review", "insufficient")
# Original general-public-discourse reference sentences, not observed claims.
# Third column is a separate synthetic test sentence; not used for fitting.
FOCUS_EXAMPLES = {
    "asylum": ("Changes to asylum applications, eligibility for refugee status and the asylum procedure.",
               "Public debate about legal access to international protection and refugee status determination.",
               "Se debate la reforma de los procedimientos para los solicitantes de protección internacional."),
    "return_policy": ("Government policy on deportation, removal orders and the return of migrants.",
                      "Legal disputes over deportation and the right to appeal an expulsion decision.",
                      "Суд рассматривает соответствие правил депортации законодательству о правах человека."),
    "regulation": ("Parliament debates a new immigration law and a reform of the migration policy framework.",
                   "Legislation sets immigration rules and the conditions for legal residence.",
                   "Le Parlement examine une réforme de la législation sur l’immigration et les titres de séjour."),
    "border_policy": ("A public policy debate about border controls, border management and the legal framework for border checks.",
                      "Institutional oversight and public governance of border protection policy.",
                      "A parlament a határellenőrzés közpolitikáját vizsgálja."),
    "humanitarian_crisis": ("Humanitarian crisis involving displaced populations and urgent shortages of food, shelter and healthcare.",
                            "Humanitarian organisations warn of severe hardship and inadequate relief for displaced people.",
                            "تبلغ منظمات الإغاثة عن احتياجات إنسانية عاجلة للنازحين بسبب الأزمة الإنسانية."),
    "refugee_aid": ("Public reporting about refugee accommodation, assistance services and humanitarian support programmes.",
                    "Aid programmes provide healthcare, education and temporary shelter for refugees.",
                    "Un programme d’aide aux réfugiés offre un hébergement et un accès aux services essentiels."),
    "maritime_safety": ("Public reporting on maritime tragedies, deaths at sea and humanitarian rescue policy.",
                        "A news report discusses a migrant shipwreck and the humanitarian response to loss of life at sea.",
                        "Un naufragio ha provocado un debate sobre la búsqueda y el rescate humanitario."),
    "trafficking": ("Public debate about human trafficking, victim protection and anti-trafficking policy.",
                    "Institutional reports on trafficking in persons and support for trafficking victims.",
                    "В новом обзоре государственной политики рассматривается защита жертв торговли людьми."),
    "exploitation": ("Reports about labour exploitation, forced labour and measures to protect vulnerable workers.",
                     "Public discussion of labour rights and protections against coercive or exploitative employment.",
                     "Une enquête examine le travail forcé et les violations des droits des travailleurs."),
    "smuggling_discourse": ("Public reporting about migrant smuggling as a criminal justice and policy issue.",
                            "A public policy discussion examines enforcement against organised migrant smuggling and related criminal justice measures.",
                            "Los legisladores debaten la respuesta de la justicia penal al tráfico ilícito de migrantes."),
    "verification": ("Fact-checking of misleading public claims and discussion of disinformation in news coverage.",
                     "A media literacy report evaluates false information in public debate about migration.",
                     "يتحقق الصحفيون من صحة المعلومات المضللة والادعاءات العامة حول الهجرة."),
    "immigration_debate": ("Public debate over immigration and contrasting attitudes to migration policy.",
                           "Political discussion of migration, social integration and the public response to immigration.",
                           "A közéleti vitában eltérő vélemények jelennek meg a bevándorlásról és az integrációról."),
    "flow_statistics": ("Official aggregate statistics show changes in migration arrivals and departures over a reporting period.",
                        "Research compares long-term aggregate immigration trends and migration statistics.",
                        "Un informe estadístico anual describe los cambios en los flujos migratorios totales."),
    "public_security": ("Public debate about evidence, community safety and the relationship between migration and security policy.",
                        "Researchers discuss aggregate public safety statistics and migration-related policy claims.",
                        "A parliamentary discussion examines community safety policy in the context of migration."),
}
NEGATIVE_EXAMPLES = (
    "Germany France Spain Italy Mexico Russia Ukraine are names of countries.",
    "The article mentions a place name but provides no information about migration.",
    "A general news headline about politics and international affairs.",
    "A sports team won its match and the fans celebrated.",
    "The weather forecast predicts heavy rain and cold temperatures.",
    "An advertisement sells products at discounted prices.",
    "A brief general statement that migration is a complex issue.",
    "A report discusses international conflict without describing migrants or migration policy.",
)
# Separate negative smoke-test examples. No actual user records in this fixture.
NEGATIVE_HOLDOUT = (
    "Germany and Mexico were mentioned in an unrelated sports report.",
    "Les actualités évoquent la campagne électorale sans parler d’immigration.",
    "نشر شخص صورة لأفق المدينة.",
    "A report on the economy mentions several countries but no policy about migration.",
    "Общее высказывание о мире и последних событиях.",
    "Az időjárás-jelentés havazást jelez.",
    "Un anuncio recomienda un destino turístico.",
    "An article discusses the latest football results.",
)
FOCUS_MIN = .50
FOCUS_MARGIN = .06
FOCUS_NEG_MARGIN = .04

class FocusModel:
    """Small semantic probes on the existing locally stored multilingual vectors."""
    def __init__(self, examples, negatives):
        import numpy as np
        self.np = np
        self.keys = sorted(FOCUS_EXAMPLES)
        self.allowed = set(self.keys)
        if set(examples) != set(self.keys):
            raise ValueError("Invalid focus vocabulary")
        self.matrix = np.stack([self.unit(v) for k in self.keys for v in examples[k]])
        self.splits = np.cumsum([len(examples[k]) for k in self.keys])[:-1]
        self.negatives = np.stack([self.unit(v) for v in negatives])
    def unit(self, vector):
        a = self.np.asarray(vector, dtype=self.np.float32)
        norm = self.np.linalg.norm(a)
        if a.ndim != 1 or not self.np.isfinite(a).all() or not self.np.isfinite(norm) or norm<=0:
            raise ValueError("Invalid semantic vector")
        return a/norm
    def decide(self, vector):
        np=self.np
        if vector is None:
            return None
        a=self.unit(vector)
        if a.size!=self.matrix.shape[1]:
            raise ValueError("Incompatible focus model dimensions")
        scores=np.array([max(v) for v in np.split(self.matrix @ a,self.splits)])
        order=np.argsort(-scores,kind="stable")
        top=float(scores[order[0]])
        if top<FOCUS_MIN or top-float(scores[order[1]])<FOCUS_MARGIN:
            return None
        if top-float(max(self.negatives @ a))<FOCUS_NEG_MARGIN:
            return None
        winner=self.keys[int(order[0])]
        return winner if winner in self.allowed else None

def build_focus_model(model, normalize):
    # Reuse the pinned existing sentence-transformer; no new model, data, or network provider.
    keys=sorted(FOCUS_EXAMPLES)
    anchors=[t for k in keys for t in FOCUS_EXAMPLES[k][:2]]
    vectors=model.encode([normalize(t) for t in anchors+list(NEGATIVE_EXAMPLES)],batch_size=32,normalize_embeddings=True,show_progress_bar=False)
    fm=FocusModel({k:vectors[i*2:i*2+2] for i,k in enumerate(keys)},vectors[len(anchors):])
    probe=model.encode([normalize(FOCUS_EXAMPLES[k][2]) for k in keys]+[normalize(t) for t in NEGATIVE_HOLDOUT],batch_size=32,normalize_embeddings=True,show_progress_bar=False)
    passing={k for k,v in zip(keys,probe[:len(keys)]) if fm.decide(v)==k}
    positives=len(passing)
    # Disable untested/failed focus prototypes individually, then test negatives.
    fm.allowed=passing
    false_positives=sum(fm.decide(v) is not None for v in probe[len(keys):])
    passed=positives>=math.ceil(len(keys)/2) and false_positives<=1
    audit={"method":"focus_probe_synthetic_v1","positive_total":len(keys),"positive_correct":positives,
           "negative_total":len(NEGATIVE_HOLDOUT),"negative_false_positive":false_positives,
           "passed":passed,"real_world_validated":False}
    return (fm if passed else None),audit

def group_focus(total,votes):
    ranked=Counter(v for v in votes if v in CUES).most_common()
    if not ranked:
        return {"focus_state":"unavailable","focus_topic":"none"}
    best,n=ranked[0]
    if n>=2 and n/total>=.60 and (len(ranked)==1 or ranked[1][1]<n):
        return {"focus_state":"consensus","focus_topic":best}
    return {"focus_state":"mixed" if len(ranked)>1 else "weak","focus_topic":"none"}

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
    fs,ft=signal.get("focus_state"),signal.get("focus_topic")
    if fs=="consensus" and ft in CUES:
        pass
    elif fs in {"mixed","weak","unavailable"}:
        ft="none"
    else:
        fs,ft="unavailable","none"
    return {"topic":topic,"size":posts if posts>=MIN_COUNT else "2-4",
            "topic_votes":votes,"cue_counts":cues,
            "semantic_state":state,"semantic_topic":candidate,
            "focus_state":fs,"focus_topic":ft}

def fingerprint(e):
    return hashlib.sha256(json.dumps([METHOD,MODEL,e],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def allowed_decisions(e):
    """Make every model answer an admissible, evidence-grounded decision.
    No name or focus is based only on a country, keyword without support,
    shared topic label, or general semantic similarity.
    """
    topic=e["topic"]
    semantic=e["semantic_topic"]
    ss=e["semantic_state"]
    fs,ft=e["focus_state"],e["focus_topic"]
    choices=[]
    conflict=(ss=="mixed" or fs=="mixed" or
              (ss=="consensus" and topic in TOPICS and semantic!=topic))
    if fs=="consensus":
        compatible=CUES[ft][0]
        if ss=="consensus" and semantic not in compatible:
            conflict=True
        elif not conflict:
            if topic in compatible:
                choices.append("supported:"+ft)
            else:
                choices.append("candidate:"+ft)
        elif ss=="consensus" and semantic in compatible and topic not in compatible and ss!="mixed":
            # Concordant finer and coarse evidence can flag a proposed alternative.
            choices.append("candidate:"+ft)
    # Lexical signal is only admissible for naming if coarse semantic evidence agrees,
    # and a finer semantic result does not contradict it.
    if not conflict and ss=="consensus" and semantic==topic:
        for focus in e["cue_counts"]:
            if topic in CUES[focus][0] and (fs!="consensus" or focus==ft):
                c="supported:"+focus
                if c not in choices:
                    choices.append(c)
        choices.append("consistent:none")
    if choices or conflict or e["cue_counts"] or fs=="consensus" or len(e["topic_votes"])>1 or (ss=="consensus" and semantic!=topic):
        choices.append("review:none")
    choices.append("insufficient:none")
    return choices

def validate(e, status, focus):
    return isinstance(status,str) and isinstance(focus,str) and status+":"+focus in allowed_decisions(e)

def record(e, status, focus):
    out = {"method":METHOD,"model":MODEL,"fingerprint":fingerprint(e),
           "assessment":status,"focus":focus,"source":"aggregate_profile_review",
           "validated_accuracy":False}
    if status in {"supported","candidate"}:
        basis=("semantic_and_keyword" if e["focus_topic"]==focus and focus in e["cue_counts"]
               else "semantic_focus" if e["focus_topic"]==focus else "semantic_theme_and_keyword")
        out.update(title_hu=CUES[focus][1], title_en=CUES[focus][2],evidence_basis=basis)
        if focus in e["cue_counts"]:
            out["cue_records"]=e["cue_counts"][focus]
    return out

def model_batch(batch):
    # A separate strict enum for every input profile. It is impossible to select
    # a different profile's option under the schema. No index duplication.
    props = {"r"+str(i):{"type":"string","enum":allowed_decisions(e)} for i,e in enumerate(batch)}
    schema = {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
    payload = [{"key":"r"+str(i),**e,"allowed_decisions":allowed_decisions(e)} for i,e in enumerate(batch)]
    mapping = {k:{"compatible_topics":v[0],"meaning":v[2]} for k,v in CUES.items()}
    prompt = ("Interpret only supplied aggregate public-discourse signals. Never infer a specific event, "
              "person, behaviour, migration route, repost, or factual claim. No raw texts are provided. "
              "For every key choose exactly one listed decision. The first option is the most specific "
              "admissible candidate, based on existing multilingual semantic evidence. Prefer it when "
              "there are no contradictions. Candidate is a proposed thematic subtitle, not a change of topic. "
              "Choose review for conflicting or ambiguous signals, consistent if existing theme aligns "
              "but no narrower focus is supported, insufficient if evidence does not justify interpretation. "
              "Do not use missing data as evidence. No free-form output. Vocabulary: "+json.dumps(mapping,ensure_ascii=False))
    body = {"model":MODEL,"store":False,"instructions":prompt,
            "input":json.dumps(payload,ensure_ascii=False),"max_output_tokens":2400,
            "text":{"format":{"type":"json_schema","name":"narrative_context_v3","strict":True,"schema":schema}}}
    req = urllib.request.Request("https://api.openai.com/v1/responses",data=json.dumps(body).encode(),
        headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=45) as reply:
        raw = json.load(reply)
    if raw.get("status") != "completed":
        raise RuntimeError("AI response incomplete")
    parts = [p["text"] for item in raw.get("output",[]) if item.get("type")=="message"
             for p in item.get("content",[]) if p.get("type")=="output_text"]
    parsed=json.loads("".join(parts))
    if not isinstance(parsed,dict) or set(parsed)!=set(props):
        raise ValueError("Invalid response keys")
    result=[]
    for i,e in enumerate(batch):
        decision=parsed["r"+str(i)]
        if not isinstance(decision,str) or decision not in allowed_decisions(e):
            raise ValueError("Invalid response decision")
        status,focus=decision.split(":",1)
        result.append({"index":i,"assessment":status,"focus":focus})
    return result

def enrich(data, previous, call=None, max_calls=MAX_CALLS, semantic_profiles=None, focus_audit=None):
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
               "supported":0,"candidate":0,"consistent":0,"review":0,"insufficient":0,"pending":0,
               "focus_consensus_groups":0,"semantic_focus_titles":0,"keyword_and_semantic_titles":0,
               "api_errors":0,"invalid_responses":0,"focus_audit":focus_audit or {"passed":False,"real_world_validated":False},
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
        if e["focus_state"]=="consensus":
            summary["focus_consensus_groups"] += 1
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
    queue.sort(key=lambda e:(len(allowed_decisions(e["e"]))==1,-len(e["rows"]),fingerprint(e["e"])))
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
                    summary["invalid_responses"] += 1
            except ValueError:
                # Structured invalid response, distinct from transport/incomplete failures.
                summary["errors"] += 1
                summary["invalid_responses"] += 1
                continue
            except Exception:
                # No credential, request text, or response text in logs.
                summary["errors"] += 1
                summary["api_errors"] += 1
                break
    for r in rows:
        if r.get("ai_context"):
            summary[r["ai_context"]["assessment"]] += 1
            basis=r["ai_context"].get("evidence_basis")
            if basis in {"semantic_focus","semantic_and_keyword"}:
                summary["semantic_focus_titles"] += 1
            if basis in {"semantic_and_keyword","semantic_theme_and_keyword"}:
                summary["keyword_and_semantic_titles"] += 1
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
    sidecar=json.loads(args.semantic_profiles.read_text(encoding="utf-8")) if args.semantic_profiles else {}
    semantic=sidecar.get("profiles",sidecar)
    audit=sidecar.get("focus_audit")
    if args.semantic_profiles and set(semantic) != {r["narrative_id"] for r in data["timelines"]}:
        raise ValueError("Semantic profiles do not match current timeline")
    summary=enrich(data,previous,model_batch if os.getenv("OPENAI_API_KEY") else None,args.max_calls,semantic,audit)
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




