"""Aggregate native sharing metadata already supplied by X and Telegram.

No profile, post, source URL, original-post reference or text is stored here.
A unit is a collected observation in one monitor run, not a unique lifetime post.
"""
SCHEMA_SQL = '''CREATE TABLE IF NOT EXISTS native_share_run_v1 (
    run_id INTEGER NOT NULL,
    platform TEXT NOT NULL CHECK(platform IN ('X','TELEGRAM')),
    observations INTEGER NOT NULL DEFAULT 0,
    native_original INTEGER NOT NULL DEFAULT 0,
    native_repost INTEGER NOT NULL DEFAULT 0,
    native_quote INTEGER NOT NULL DEFAULT 0,
    native_reply INTEGER NOT NULL DEFAULT 0,
    native_type_unknown INTEGER NOT NULL DEFAULT 0,
    forwards_known INTEGER NOT NULL DEFAULT 0,
    forwards_positive INTEGER NOT NULL DEFAULT 0,
    forwards_sum INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id,platform)
)'''
UPSERT_SQL = '''INSERT INTO native_share_run_v1
(run_id,platform,observations,native_original,native_repost,native_quote,native_reply,native_type_unknown,forwards_known,forwards_positive,forwards_sum)
VALUES (?,?,1,?,?,?,?,?,?,?,?)
ON CONFLICT(run_id,platform) DO UPDATE SET
 observations=observations+1,
 native_original=native_original+excluded.native_original,
 native_repost=native_repost+excluded.native_repost,
 native_quote=native_quote+excluded.native_quote,
 native_reply=native_reply+excluded.native_reply,
 native_type_unknown=native_type_unknown+excluded.native_type_unknown,
 forwards_known=forwards_known+excluded.forwards_known,
 forwards_positive=forwards_positive+excluded.forwards_positive,
 forwards_sum=forwards_sum+excluded.forwards_sum'''


def create_native_share_schema(execute):
    execute(SCHEMA_SQL)


def native_share_values(post, source):
    """Use explicit native signals only; missing fields remain unknown."""
    if source == 'X':
        kind=post.get('post_type')
        refs=post.get('referenced_tweets')
        types={r.get('type') for r in refs if isinstance(r,dict) and isinstance(r.get('type'),str)} if isinstance(refs,list) else set()
        if 'retweeted' in types and post.get('is_repost') is True: kind='REPOST'
        elif 'quoted' in types and post.get('is_quote') is True: kind='QUOTE'
        elif 'replied_to' in types and post.get('is_reply') is True: kind='REPLY'
        elif kind=='ORIGINAL' and isinstance(refs,list) and not refs and all(post.get(k) is False for k in ('is_repost','is_quote','is_reply')):kind='ORIGINAL'
        else:kind='UNKNOWN'
        return tuple(int(kind==k) for k in ('ORIGINAL','REPOST','QUOTE','REPLY','UNKNOWN'))+(0,0,0)
    if source=='TELEGRAM':
        metrics=post.get('public_metrics')
        value=metrics.get('forwards') if isinstance(metrics,dict) else None
        known=type(value) is int and 0<=value<=2**31-1
        return (0,0,0,0,0,int(known),int(known and value>0),value if known else 0)
    return None


def store_native_share_observation(execute, post, source, run_id):
    """Call once per collected record per run, in existing transaction."""
    values=native_share_values(post,source)
    if values is not None:
        if type(run_id) is not int or run_id<=0:raise ValueError('invalid monitor run')
        execute(UPSERT_SQL,(run_id,source,*values))
