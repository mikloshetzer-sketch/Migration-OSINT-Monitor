"""Fixed-field, aggregate-only inventory of possible Facebook engagement fields.

Inoreader's documented article schema does not establish that these fields
are present or that their values originate from Facebook. This module does
not save any engagement values, post references, identities or raw payloads.
"""
import re

METHOD = "inoreader_facebook_field_inventory_v1"
GROUPS = {
    "share_count": (
        "shares", "shares.count", "share_count", "shareCount", "sharesCount",
        "share_count.total", "engagement.share_count", "engagement.shares",
    ),
    "reaction_count": (
        "reactions", "reactions.count", "reactions.summary.total_count",
        "reaction_count", "reactionCount", "reactionsCount",
        "likes", "likes.count", "likes.summary.total_count", "like_count",
        "likeCount", "likesCount", "engagement.reaction_count", "engagement.reactions",
        "engagement.likes",
    ),
    "repost_reference": (
        "shared_post", "shared_post.id", "sharedPost", "sharedPost.id",
        "shared_post_id", "sharedPostId", "shared_story", "sharedStory",
        "original_post", "original_post.id", "originalPost", "originalPost.id",
        "original_post_id", "originalPostId", "repost_of", "repostOf",
        "reshared_post", "resharedPost", "shared_from", "sharedFrom",
        "parent_post_id", "parentPostId",
    ),
}
# Only fixed paths in plausible metadata containers; never traverse arbitrary keys,
# article text, HTML, categories, author or origin data.
PREFIXES = ("", "facebook.", "metadata.", "metadata.facebook.", "social.", "origin.facebook.")
FIELDS = {prefix + path: group for group, paths in GROUPS.items()
          for path in paths for prefix in PREFIXES}
MISSING = object()


def lookup(item, path):
    value = item
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def reference_shape(value):
    # Shape test only. Does not verify a relationship and never stores the value.
    if isinstance(value, str):
        return bool(re.fullmatch(r"[A-Za-z0-9._:-]{1,256}",value)
                    or re.fullmatch(r"https?://[^\s]{1,2048}",value))
    if type(value) is int:
        return 0 < value <= 2**63-1
    if isinstance(value, dict):
        return any(reference_shape(value.get(k)) for k in ("id","postId","post_id","url")
                   if not isinstance(value.get(k), (dict,list)))
    return False


def plausible(value, group):
    if group == "repost_reference":
        return reference_shape(value)
    return type(value) is int and 0 <= value <= 2**63-1


class Audit:
    def __init__(self):
        self.inspected = 0
        self.fields = {}
        self.groups = dict.fromkeys(GROUPS,0)

    def observe(self, item):
        if not isinstance(item,dict):
            return
        self.inspected += 1
        found = set()
        for path, group in FIELDS.items():
            value = lookup(item,path)
            if value is MISSING:
                continue
            field = self.fields.setdefault(path, {"present":0,"plausible_shape":0})
            field["present"] += 1
            if plausible(value,group):
                field["plausible_shape"] += 1
                found.add(group)
        for group in found:
            self.groups[group] += 1

    def report(self):
        return {"method":METHOD,"inspected_items":self.inspected,
                "items_with_candidate_shape":dict(self.groups),
                "fields":{k:dict(v) for k,v in sorted(self.fields.items())},
                "native_fields_verified":False,"individual_values_saved":False}


def safe_report(value):
    """Allowlist counts again before emitting a public health report."""
    if not isinstance(value,dict) or value.get("method") != METHOD:
        return None
    n=value.get("inspected_items")
    if type(n) is not int or not 0 <= n <= 4000:
        return None
    groups=value.get("items_with_candidate_shape")
    fields=value.get("fields")
    if not isinstance(groups,dict) or set(groups)!=set(GROUPS) or not isinstance(fields,dict):
        return None
    if any(type(x) is not int or not 0<=x<=n for x in groups.values()):
        return None
    clean={}
    for k,v in fields.items():
        if k not in FIELDS or not isinstance(v,dict):
            return None
        a,b=v.get("present"),v.get("plausible_shape")
        if type(a) is not int or type(b) is not int or not 0<=b<=a<=n:
            return None
        clean[k]={"present":a,"plausible_shape":b}
    for group,count in groups.items():
        observed=[v["plausible_shape"] for k,v in clean.items() if FIELDS[k]==group]
        if count < max(observed, default=0) or count > sum(observed):
            return None
    return {"method":METHOD,"inspected_items":n,"items_with_candidate_shape":dict(groups),
            "fields":clean,"native_fields_verified":False,"individual_values_saved":False}
