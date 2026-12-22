import re
import unicodedata

TERMS = {
    "policy_legal": ("migration policy","immigration policy","asylum law","asylum procedure","residence permit","politique migratoire","droit d'asile","titre de séjour","política migratoria","derecho de asilo","permiso de residencia","миграционная политика","право на убежище","вид на жительство","سياسة الهجرة","قانون اللجوء","الإقامة القانونية"),
    "humanitarian_services": ("humanitarian aid","social services","healthcare","access to education","aide humanitaire","services sociaux","santé publique","ayuda humanitaria","servicios sociales","salud pública","гуманитарная помощь","социальные услуги","здравоохранение","المساعدات الإنسانية","الخدمات الاجتماعية","الرعاية الصحية"),
    "public_discourse": ("public debate","social inclusion","equal treatment","anti-discrimination","débat public","inclusion sociale","discrimination","debate público","inclusión social","igualdad de trato","общественная дискуссия","социальная интеграция","дискриминация","النقاش العام","الاندماج الاجتماعي","مكافحة التمييز"),
    "other_policy": ("economy","economic","industry","energy","climate","transport","agriculture","économie","industrie","énergie","climat","agriculture","economía","industria","energía","clima","transporte","agricultura","экономика","энергетика","промышленность","климат","транспорт","الاقتصاد","الطاقة","الصناعة","المناخ","النقل","الزراعة"),
}

def lexical(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    matches = [label for label, terms in TERMS.items() if any(
        re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", text) for term in terms)]
    return matches[0] if len(matches) == 1 else "uncertain"

