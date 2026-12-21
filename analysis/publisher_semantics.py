"""Multilingual broad public-policy topic screening for publisher publications."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import sys
import unicodedata

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
MAX_ROWS = 100
MIN_ROWS = 10
MAX_BYTES = 2_000_000
MAX_TEXT = 2500
MIN_SCORE = 0.30
MIN_MARGIN = 0.05
THEMES = {
    "policy_legal": (
        "Public policy and legislation on immigration, asylum procedure and residence permits.",
        "Législation et politique publique sur l'asile, l'immigration et le séjour.",
        "Política pública y legislación sobre inmigración, asilo y residencia legal.",
        "Государственная политика и законодательство об иммиграции, убежище и видах на жительство.",
        "السياسة العامة والتشريعات المتعلقة بالهجرة واللجوء والإقامة القانونية."
    ),
    "humanitarian_services": (
        "Public policy for humanitarian aid, social services, education access and healthcare.",
        "Politique publique d'aide humanitaire, de services sociaux, de santé et d'éducation.",
        "Política pública de ayuda humanitaria, servicios sociales, salud y educación.",
        "Гуманитарная помощь, государственные социальные услуги, здравоохранение и образование.",
        "السياسة العامة للمساعدات الإنسانية والخدمات الاجتماعية والصحة والتعليم."
    ),
    "public_discourse": (
        "Public debate, equal treatment, social inclusion and anti-discrimination policy.",
        "Débat public, inclusion sociale, égalité de traitement et lutte contre les discriminations.",
        "Debate público, inclusión social, igualdad de trato y políticas contra la discriminación.",
        "Общественная дискуссия, социальная интеграция, равенство и недискриминация.",
        "النقاش العام والاندماج الاجتماعي والمساواة ومكافحة التمييز."
    ),
    "other_policy": (
        "Public policy on economic affairs, industry, energy, climate, transport, trade and agriculture.",
        "Politique économique, industrie, énergie, climat, transports, commerce et agriculture.",
        "Política económica, industria, energía, clima, transporte, comercio y agricultura.",
        "Экономическая политика, промышленность, энергетика, климат, транспорт, торговля и сельское хозяйство.",
        "السياسة الاقتصادية والصناعة والطاقة والمناخ والنقل والتجارة والزراعة."
    ),
}
TERMS = {
    "policy_legal": ("migration policy","immigration policy","asylum law","asylum procedure","residence permit","politique migratoire","droit d'asile","titre de séjour","política migratoria","derecho de asilo","permiso de residencia","миграционная политика","право на убежище","вид на жительство","سياسة الهجرة","قانون اللجوء","الإقامة القانونية"),
    "humanitarian_services": ("humanitarian aid","social services","healthcare","access to education","aide humanitaire","services sociaux","santé publique","ayuda humanitaria","servicios sociales","salud pública","гуманитарная помощь","социальные услуги","здравоохранение","المساعدات الإنسانية","الخدمات الاجتماعية","الرعاية الصحية"),
    "public_discourse": ("public debate","social inclusion","equal treatment","anti-discrimination","débat public","inclusion sociale","discrimination","debate público","inclusión social","igualdad de trato","общественная дискуссия","социальная интеграция","дискриминация","النقاش العام","الاندماج الاجتماعي","مكافحة التمييز"),
    "other_policy": ("economy","economic","industry","energy","climate","transport","agriculture","économie","industrie","énergie","climat","agriculture","economía","industria","energía","clima","transporte","agricultura","экономика","энергетика","промышленность","климат","транспорт","الاقتصاد","الطاقة","الصناعة","المناخ","النقل","الزراعة"),
}
LABELS = (*THEMES, "uncertain")


class InputError(ValueError):
    pass


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(text):
    if not isinstance(text, str):
        raise InputError("Invalid text")
    parser = TextHTML()
    parser.feed(text[:MAX_TEXT * 4])
    clean = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return clean[:MAX_TEXT]


def lexical(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    matches = [label for label, terms in TERMS.items() if any(
        re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", text) for term in terms)]
    return matches[0] if len(matches) == 1 else "uncertain"


def choose(scores):
    if len(scores) != len(THEMES) or any(not math.isfinite(float(x)) for x in scores):
        raise InputError("Invalid model scores")
    order = sorted(range(len(scores)), key=lambda i: float(scores[i]), reverse=True)
    first, second = order[:2]
    if scores[first] < MIN_SCORE or scores[first] - scores[second] < MIN_MARGIN:
        return "uncertain"
    return tuple(THEMES)[first]


def semantic_labels(texts):
    from sentence_transformers import SentenceTransformer
    import numpy as np
    # CPU inference, exact revision, no remote model code.
    model = SentenceTransformer(MODEL, revision=REVISION, device="cpu", trust_remote_code=False)
    anchors = [s for group in THEMES.values() for s in group]
    vectors = model.encode(anchors + texts, normalize_embeddings=True, show_progress_bar=False, batch_size=16)
    n = len(anchors)
    groups = []
    offset = 0
    for phrases in THEMES.values():
        group = vectors[offset:offset+len(phrases)].mean(axis=0)
        norm = np.linalg.norm(group)
        if not norm:
            raise InputError("Invalid model centroid")
        groups.append(group / norm)
        offset += len(phrases)
    return [choose(scores) for scores in vectors[n:] @ np.stack(groups).T]


