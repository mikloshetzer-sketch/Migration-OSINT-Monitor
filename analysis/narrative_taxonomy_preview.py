"""Fixed public-policy theme preview; aggregate only, read-only corpus."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

PLATFORMS = ('x', 'reddit', 'mastodon', 'telegram', 'facebook', 'other')
MIN_LETTERS = 45
MIN_CELL = 5
# Language-independent search of specific phrases (no dependency on stored language).
# Unicode accents/diacritics are folded, but token boundaries are retained.
RULES = {
    'policy_regulation': ('Migrációs politika és szabályozás', (
        'immigration policy|migration policy|immigration law|immigration reform|migration legislation|residence permits|immigration legislation',
        'política migratoria|ley de extranjería|reforma migratoria|legislación migratoria|permisos de residencia',
        'politique migratoire|loi immigration|loi sur immigration|réforme migratoire|titre de séjour|titres de séjour',
        'سياسة الهجرة|قانون الهجرة|تشريعات الهجرة|تصاريح الإقامة|إصلاح قوانين الهجرة',
        'миграционная политика|миграционной политики|миграционное законодательство|закон о миграции|вид на жительство',
        'migrációs politika|migrációs szabályozás|bevándorlási törvény|bevándorlási politika|tartózkodási engedély',
    )),
    'asylum_protection': ('Menekültügy és nemzetközi védelem', (
        'asylum policy|asylum law|asylum procedure|asylum applications|asylum seekers rights|refugee protection|refugee status|right to asylum',
        'política de asilo|derecho de asilo|solicitudes de asilo|protección internacional|estatuto de refugiado|procedimiento de asilo',
        'droit d asile|politique d asile|demandes d asile|statut de réfugié|protection internationale',
        'حق اللجوء|طلبات اللجوء|سياسة اللجوء|الحماية الدولية للاجئين|وضع اللاجئ|إجراءات اللجوء',
        'право на убежище|политика предоставления убежища|статус беженца|заявления о предоставлении убежища|защита беженцев',
        'menedékjog|menekültügyi politika|menedékkérelmek|menedékkérelem|menekültstátusz|nemzetközi védelem',
    )),
    'border_policy': ('Határvédelmi politika', (
        'border security policy|border protection policy|border legislation|border management policy|border control policy',
        'política fronteriza|política de control fronterizo|política de seguridad fronteriza|legislación fronteriza',
        'politique frontalière|politique de contrôle des frontières|politique de sécurité des frontières',
        'سياسة أمن الحدود|سياسة مراقبة الحدود|سياسة إدارة الحدود|تشريعات الحدود',
        'политика пограничного контроля|политика охраны границ|миграционный контроль на границе',
        'határvédelmi politika|határellenőrzési politika|határvédelmi szabályozás|határvédelmi törvény',
    )),
    'deportation_return': ('Deportálás és visszaküldés', (
        'deportation policy|deportation order|deportation orders|mass deportation|mass deportations|forced returns|return policy|deportation law|deportation of migrants|migrant deportations',
        'política de deportación|deportaciones masivas|expulsiones colectivas|devoluciones en caliente|retorno forzoso|deportación de migrantes',
        'politique d expulsion|expulsions collectives|expulsions massives|retours forcés|expulsion des migrants',
        'سياسة الترحيل|الترحيل الجماعي|ترحيل المهاجرين|الإعادة القسرية|الطرد الجماعي',
        'депортационная политика|массовая депортация|массовую депортацию|массовой депортации|депортация мигрантов|депортации мигрантов|принудительное возвращение',
        'deportálási politika|tömeges deportálás|kényszerű visszaküldés|migránsok kitoloncolása|kitoloncolási szabályok',
    )),
    'trafficking_discourse': ('Embercsempészet és emberkereskedelem közéleti megítélése', (
        'anti trafficking policy|human trafficking legislation|anti smuggling law|fight against human trafficking|victims of trafficking|anti trafficking measures',
        'lucha contra la trata|ley contra la trata|víctimas de trata|política contra el tráfico de personas',
        'lutte contre la traite|loi contre la traite|victimes de la traite|politique contre le trafic de migrants',
        'مكافحة الاتجار بالبشر|ضحايا الاتجار بالبشر|قانون مكافحة الاتجار|مكافحة تهريب المهاجرين',
        'борьба с торговлей людьми|жертвы торговли людьми|закон о противодействии торговле людьми',
        'emberkereskedelem elleni küzdelem|emberkereskedelem áldozatai|embercsempészet elleni fellépés|emberkereskedelem elleni törvény',
    )),
    'humanitarian': ('Humanitárius helyzet', (
        'humanitarian aid|humanitarian assistance|humanitarian crisis|refugee assistance|refugee health care|humanitarian protection|aid for refugees',
        'ayuda humanitaria|crisis humanitaria|asistencia humanitaria|asistencia a refugiados|ayuda a migrantes',
        'aide humanitaire|crise humanitaire|assistance humanitaire|aide aux réfugiés|aide aux migrants',
        'المساعدات الإنسانية|مساعدات إنسانية|الأزمة الإنسانية|مساعدة اللاجئين|مساعدة المهاجرين',
        'гуманитарная помощь|гуманитарной помощи|гуманитарный кризис|помощь беженцам|помощи беженцам',
        'humanitárius segítség|humanitárius segély|humanitárius válság|menekültek támogatása|menekültek ellátása',
    )),
    'economic_effects': ('Migráció gazdasági hatásai', (
        'economic impact of immigration|economic impact of migration|immigration and the economy|migrant workers|labour migration|labor migration|migration and employment|economic contribution of migrants',
        'impacto económico de la inmigración|trabajadores migrantes|migración laboral|inmigración y empleo|contribución económica de los migrantes',
        'impact économique de l immigration|travailleurs migrants|migration de travail|immigration et emploi',
        'الآثار الاقتصادية للهجرة|العمال المهاجرون|العمال المهاجرين|هجرة العمالة|الهجرة وسوق العمل',
        'экономические последствия миграции|трудовая миграция|трудовой миграции|трудовые мигранты|миграция и рынок труда',
        'migráció gazdasági hatásai|bevándorlás gazdasági hatása|munkavállalási célú migráció|munkaerő migráció|migráns munkavállalók',
    )),
    'social_integration': ('Migráció társadalmi megítélése és integráció', (
        'migrant integration|refugee integration|immigrant integration|integration of migrants|public attitudes towards immigration|anti immigrant sentiment|social inclusion of refugees|discrimination against migrants',
        'integración de migrantes|integración de inmigrantes|integración de refugiados|actitudes hacia la inmigración|discriminación contra migrantes',
        'intégration des migrants|intégration des réfugiés|intégration des immigrés|discrimination envers les migrants',
        'اندماج المهاجرين|اندماج اللاجئين|التمييز ضد المهاجرين|الاندماج الاجتماعي للاجئين',
        'интеграция мигрантов|интеграции мигрантов|интеграция беженцев|отношение к мигрантам|дискриминация мигрантов',
        'migránsok integrációja|menekültek integrációja|bevándorlók integrációja|bevándorlás társadalmi megítélése|migránsok diszkriminációja',
    )),
    'geopolitics': ('Geopolitika és migráció', (
        'migration diplomacy|migration agreement|migration agreements|migration cooperation|instrumentalisation of migration|instrumentalization of migration|migration as political leverage',
        'diplomacia migratoria|acuerdo migratorio|acuerdos migratorios|cooperación migratoria|instrumentalización de la migración',
        'diplomatie migratoire|accord migratoire|accords migratoires|coopération migratoire|instrumentalisation de la migration',
        'دبلوماسية الهجرة|اتفاقية الهجرة|اتفاقيات الهجرة|التعاون في مجال الهجرة|توظيف الهجرة سياسيا|استغلال الهجرة سياسيا',
        'миграционная дипломатия|миграционное соглашение|миграционные соглашения|сотрудничество в сфере миграции|инструментализация миграции',
        'migrációs diplomácia|migrációs megállapodás|migrációs együttműködés|migráció politikai eszközként|migráció instrumentalizálása',
    )),
    'media_discourse': ('Dezinformációról és médiabefolyásról szóló közbeszéd', (
        'migration misinformation|immigration misinformation|misinformation about migrants|disinformation about migration|false claims about migrants|media coverage of migration|media portrayal of refugees',
        'desinformación sobre migración|desinformación sobre la inmigración|bulos sobre migrantes|cobertura mediática de la migración',
        'désinformation sur la migration|désinformation sur les migrants|fausses informations sur les migrants|couverture médiatique de la migration',
        'معلومات مضللة عن المهاجرين|التضليل حول الهجرة|التضليل بشأن الهجرة|التغطية الإعلامية للهجرة',
        'дезинформация о миграции|дезинформация о мигрантах|ложные сведения о мигрантах|освещение миграции в сми',
        'migrációs dezinformáció|migránsokról szóló álhírek|migráció médiamegjelenítése|bevándorlással kapcsolatos dezinformáció',
    )),
}

def normalize(value):
    text = unicodedata.normalize('NFKC', str(value or '')).casefold()
    text = re.sub(r'https?://\S+|www\.\S+|(?<!\w)@[^\s]+', ' ', text)
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c) and c != '\u0640')
    return ' '.join(re.findall(r'[^\W_]+', text, flags=re.UNICODE))

def pattern(phrases):
    return re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(normalize(p)) for p in phrases) + r')(?!\w)')

PATTERNS = {key: pattern(p for lang in langs for p in lang.split('|')) for key, (_, langs) in RULES.items()}
CONTEXT = re.compile(r'(?<!\w)(?:[a-z]*migr[a-z]*|refugees?|asylum|refugiad[oa]s?|asilo|refugies?|asile|menekult\w*|menedek\w*|bevandorl\w*|emberkereskedelem\w*|embercsempeszet\w*|munkavallalasi|(?:[а-я]+)?мигра\w*|бежен\w*|убежищ\w*|(?:ال|و|وال|لل)?(?:هجر\w*|مهاجر\w*|لاجئ\w*|لجوء|لاجئون)|human trafficking|traite des etres humains|trata de personas|traite|торговл\w* людьми|الاتجار بالبشر)(?!\w)')

def classify(value):
    text = normalize(value)
    if sum(c.isalpha() for c in text) < MIN_LETTERS:
        return 'short_or_empty'
    if not CONTEXT.search(text):
        return 'no_migration_context'
    matches = [key for key, pat in PATTERNS.items() if pat.search(text)]
    if not matches:
        return 'no_specific_rule'
    if len(matches) != 1:
        return 'ambiguous'
    return matches[0]

def masked(n):
    return n if n == 0 or n >= MIN_CELL else None

def preview(path):
    source = Path(path).resolve()
    db = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    stats = {p: Counter() for p in PLATFORMS}
    try:
        db.execute('PRAGMA query_only=ON')
        required = {'source','text','is_noise','is_operational'}
        if not required <= {r[1] for r in db.execute('PRAGMA table_info(collected_posts)')}:
            raise ValueError('Unsupported source schema')
        total = db.execute('SELECT COUNT(*) FROM collected_posts').fetchone()[0]
        for platform, value in db.execute('SELECT source,text FROM collected_posts WHERE is_noise=0 AND is_operational=0'):
            p = str(platform or '').strip().lower()
            stats[p if p in PLATFORMS else 'other'][classify(value)] += 1
    finally:
        db.close()
    counts = sum(stats.values(), Counter())
    scope = sum(counts.values())
    classified = sum(counts[key] for key in RULES)
    def breakdown(counter):
        # Suppress the whole breakdown if a small positive cell is present:
        # avoids deriving its count by subtracting other cells from totals.
        vals = [counter[key] for key in RULES]
        return {key: counter[key] for key in RULES} if all(v==0 or v>=MIN_CELL for v in vals) else None
    return {
        'method': 'fixed_public_policy_taxonomy_preview_v1',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'source_records': total, 'scope_records': scope,
        'excluded_noise_operational_or_missing_flags': total-scope,
        'classified': classified, 'unclassified_in_scope': scope-classified,
        'coverage_percent_in_scope': round(100*classified/scope,2) if scope else None,
        'minimum_letters': MIN_LETTERS, 'minimum_cell': MIN_CELL,
        'categories': [{'id':k,'label_hu':label,'records':masked(counts[k])} for k,(label,_) in RULES.items()] if breakdown(counts) is not None else [{'id':k,'label_hu':label,'records':None} for k,(label,_) in RULES.items()],
        'unclassified_reasons': {k: counts[k] for k in ('short_or_empty','no_migration_context','no_specific_rule','ambiguous')} if all(counts[k]==0 or counts[k]>=MIN_CELL for k in ('short_or_empty','no_migration_context','no_specific_rule','ambiguous')) else None,
        'platforms': [{'platform':p,'scope_records':masked(sum(s.values())), 'classified':masked(sum(s[k] for k in RULES)), 'unclassified':masked(sum(s.values())-sum(s[k] for k in RULES))} for p,s in stats.items()],
        'classification_validated': False, 'database_writes': False, 'new_collection': False, 'individual_results_exported': False,
        'limitations': ['Conservative phrase rules in six languages; not a semantic classifier or verified accuracy measure.', 'One category only: multiple rule hits abstain. No stored language label required.', 'Records are not unique stories; themes do not imply reposting, coordination, factual falsity or individual intent.', 'No operational records, post-level results, identifiers, text or links exported. Existing narrative state and dashboard unchanged.']
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', type=Path, default=Path('database/migration_osint_monitor.db'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.db.resolve():
        parser.error('Output must not be source database')
    result = json.dumps(preview(args.db), ensure_ascii=False, indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result+'\n', encoding='utf-8')
    print(result)

if __name__ == '__main__':
    main()
