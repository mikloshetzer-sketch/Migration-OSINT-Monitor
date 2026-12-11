"""V17.5: deterministic staged PDF; never publishes latest or archive."""
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from datetime import date
from xml.sax.saxutils import escape, quoteattr
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer,
    PageBreak, NextPageTemplate, KeepTogether)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Circle
from analysis.report_quality import validate

ROOT=Path(__file__).resolve().parents[1]
D='dashboard-data.json'; B='bot-coordination.json'; R='regional-intelligence.json'
MONTHS='január február március április május június július augusztus szeptember október november december'.split()
NAVY=colors.HexColor('#073a58'); BLUE=colors.HexColor('#1199d3'); MUTED=colors.HexColor('#526b7a')
LABELS={'operational_events_24h':'Operatív jelzések','influence_signals_24h':'Befolyásolási jelzések','access_signals_24h':'Átkelési jelzések','correlated_events_24h':'Korrelált jelzések','total_posts':'Összes bejegyzés','analyzed_posts':'Elemzett bejegyzés','distinct_authors':'Szerzői azonosítók','coordination_signal_groups':'Azonos szövegcsoport','matching_post_pairs':'Hasonló szövegpár','shared_url_windows':'Közös URL-időablak','pair_count':'Visszatérő pár','unknown':'Ismeretlen','UNKNOWN':'Ismeretlen','uncategorized':'Besorolatlan','GLOBAL':'Globális','migration_routes':'Migrációs útvonalak','migration_policy':'Migrációs politika','human_smuggling':'Embercsempészet','human_trafficking':'Emberkereskedelem','border_security':'Határbiztonság','humanitarian_situation':'Humanitárius helyzet','security_related':'Biztonsági téma','verification_related':'Ellenőrzés','pro_migration_messaging':'Migrációpárti üzenet','anti_migration_messaging':'Migrációellenes üzenet'}
def label(k,meta=None):
    m=(meta or {}).get(k,{})
    return str(m.get('label_hu') or m.get('name') or LABELS.get(k,k.replace('_',' ')))
def number(v):
    return f'{v:,.2f}'.rstrip('0').rstrip('.').replace(',',' ').replace('.',',')
def numeric(v): return type(v) in (int,float) and math.isfinite(v) and v>=0
def fonts():
    base=Path(os.environ.get('REPORT_FONT_DIR','/usr/share/fonts/truetype/dejavu'))
    for name,file in [('Body','DejaVuSans.ttf'),('BodyBold','DejaVuSans-Bold.ttf'),('Heading','DejaVuSerif-Bold.ttf')]:
        pdfmetrics.registerFont(TTFont(name,str(base/file)))
    pdfmetrics.registerFontFamily('Body',normal='Body',bold='BodyBold',italic='Body',boldItalic='BodyBold')
def bars(values,width,palette,meta=None,limit=12):
    rows=[(label(str(k),meta),v) for k,v in values.items() if numeric(v)]
    rows=sorted(rows,key=lambda x:x[1],reverse=True)[:limit]
    if not rows:return None
    h=28+len(rows)*23; g=Drawing(width,h); left=width*.43; span=width-left-65; maximum=max(v for _,v in rows) or 1
    for i,(name,v) in enumerate(rows):
        y=h-20-i*23
        while pdfmetrics.stringWidth(name,'Body',8)>left-8 and len(name)>4:name=name[:-4]+'…'
        g.add(String(0,y+3,name,fontName='Body',fontSize=8,fillColor=NAVY))
        g.add(Rect(left,y,span*v/maximum,12,fillColor=palette[i%len(palette)],strokeColor=None))
        g.add(String(left+span+5,y+3,number(v),fontName='Body',fontSize=8,fillColor=NAVY))
    return g

def chart_specs(sid,m):
    d=m.get(D,{}); b=m.get(B,{}); r=m.get(R,{})
    def spec(title,values,unit,period,source,meta=None):return (title,values,unit,period,source,meta)
    bp='A koordinációs adatállomány vizsgált időszaka'; rp='A regionális adatállomány vizsgált időszaka'
    if sid=='operational':return [spec('Operatív és információs jelzések', {k:v for k,v in d.get('operational_assessment',{}).items() if k.endswith('_24h')},'jelzés','A dashboard 24 órás ablaka',D)]
    if sid=='information':return [spec('Aktuális gyűjtési futás', {k:d.get('current_run',{}).get(k) for k in ['posts_returned','unique_posts_collected','non_operational_filtered','influence_signals']},'bejegyzés / jelzés (külön mutatók)','Utolsó futás',D)]
    if sid=='correlations':return [spec('Heti információs aktivitás',{str(x.get('week_start',''))[:10]:x.get('posts') for x in d.get('information_activity_weekly',[])},'bejegyzés','Heti bontás; utolsó hét részleges lehet',D)]
    if sid=='overview':return [spec('Adatállomány',{k:b.get(k) for k in ['total_posts','analyzed_posts','distinct_authors']},'darab (eltérő mutatók)',bp,B)]
    if sid=='platforms':return [spec('Elemzett bejegyzések platformonként',b.get('analyzed_platform_counts',{}),'bejegyzés',bp,B)]
    if sid=='coordination':return [spec('Koordinációs indikátorok',{'coordination_signal_groups':b.get('coordination_signal_groups'),'matching_post_pairs':b.get('similar_text_coordination',{}).get('matching_post_pairs'),'shared_url_windows':b.get('url_coordination',{}).get('shared_url_windows'),'pair_count':b.get('recurring_coordination',{}).get('pair_count')},'darab (eltérő indikátorok, nem összegezhetők)',bp,B)]
    if sid=='network':
        sizes=b.get('extended_network',{}).get('component_sizes',[])
        return [spec('Hálózati komponensek mérete',{f'Komponens {i+1}':v for i,v in enumerate(sizes)} if isinstance(sizes,list) else sizes,'csomópont',bp,B)]
    if sid=='behavior':return [spec('Óránkénti aktivitás (UTC)',{f'{h:02d}:00':sum(v.get(str(h),0) for v in b.get('behavior_analysis',{}).get('hourly_activity_utc',{}).values()) for h in range(24)} if b.get('behavior_analysis',{}).get('hourly_activity_utc') else {},'bejegyzés',bp,B)]
    if sid=='topics':return [spec('Narratív témák',b.get('narrative_analysis',{}).get('topic_counts',{}),'témacímke (átfedés lehetséges)',bp,B)]
    if sid=='historical':return [spec('Időszaki normalizált jelzések',{f'{k} nap – {name}':v.get(field) for k,v in b.get('historical_analysis',{}).get('periods_days',{}).items() if v.get('comparison_available') is True for name,field in [('aktuális','current_signals_per_1000_posts'),('előző','previous_signals_per_1000_posts')]},'jelzés / 1000 bejegyzés','Elérhető összehasonlítások',B)]
    if sid=='quality':return [spec('Regionális besorolási lefedettség',{k.replace('_coverage_percent',''):v for k,v in r.get('quality',{}).items() if k.endswith('_coverage_percent')},'százalék; nem pontosság',rp,R)]
    if sid=='languages':return [spec('Nyelvi megoszlás',r.get('language_counts',{}),'bejegyzés',rp,R)]
    if sid=='geography':return [spec('Régióemlítések',r.get('region_counts',{}),'bejegyzéscímke; nem esemény',rp,R,r.get('region_metadata')),spec('Helyszínemlítések',r.get('location_counts',{}),'bejegyzéscímke',rp,R,r.get('location_metadata'))]
    if sid=='regional_topics':return [spec('Regionális témák',r.get('topic_counts',{}),'témacímke (átfedés lehetséges)',rp,R,r.get('topic_metadata'))]
    return []

class ReportDoc(BaseDocTemplate):
    def afterFlowable(self,f):
        if isinstance(f,Paragraph) and f.style.name=='Section':
            key=f._bookmark; self.canv.bookmarkPage(key); self.canv.addOutlineEntry(f.getPlainText(),key,0,False); self.notify('TOCEntry',(0,f.getPlainText(),self.page,key))

def render(report,rules,root=ROOT,target=None):
    root=Path(root); target=Path(target or root/'ai-report-staged.pdf'); result=validate(report,rules,root)
    if not result['passed']:raise ValueError('; '.join(result['errors']))
    fonts(); layout=rules['layout']; cover=rules['cover']; W,H=A4; margin=layout['margin_mm']*mm; width=W-2*margin-12
    palette=[colors.HexColor(c) for c in layout['palette']]
    body=ParagraphStyle('Body',fontName='Body',fontSize=layout['body_pt'],leading=layout['body_pt']*layout['leading_multiplier'],textColor=NAVY,spaceAfter=9,splitLongWords=True)
    heading=ParagraphStyle('Section',fontName='Heading',fontSize=layout['heading_pt'],leading=24,textColor=NAVY,spaceAfter=14,keepWithNext=True)
    small=ParagraphStyle('Caption',parent=body,fontSize=layout['caption_pt'],leading=13,textColor=MUTED,spaceAfter=8)
    def p(t,style=body):return Paragraph(escape(str(t)).replace('\n','<br/>'),style)
    def cover_page(c,doc):
        image=root/cover['path']; c.drawImage(str(image),0,0,W,H,mask='auto'); day=date.fromisoformat(report['date']); stamp=f'{day.year}. {MONTHS[day.month-1]} {day.day}.'
        x,y=cover['date_anchor_normalized_top_left']; c.setFont('Heading',cover['date_font_pt']); c.setFillColor(colors.HexColor(cover['date_color'])); c.drawString(x*W,(1-y)*H,stamp)
    def interior(c,doc):
        c.setStrokeColor(BLUE); c.line(margin,H-margin+10,W-margin,H-margin+10); c.setFont('Body',8); c.setFillColor(MUTED); c.drawString(margin,H-margin+20,'TÖRÉSVONALAK  |  MIGRATION INTELLIGENCE PLATFORM'); c.drawString(margin,margin-18,'toresvonalak.blog  |  AI-támogatott, ember által nem ellenőrzött jelentés'); c.drawRightString(W-margin,margin-18,str(doc.page))
    story=[Spacer(1,1),NextPageTemplate('Interior'),PageBreak()]
    story.append(p('Tartalomjegyzék',ParagraphStyle('TOCTitle',parent=heading)))
    toc=TableOfContents(); toc.levelStyles=[ParagraphStyle('TOC',parent=body,fontSize=10,leading=16,leftIndent=0)]; story.extend([toc,PageBreak()])
    def title(t,key):
        a=p(t,heading); a._bookmark=key; story.append(a)
    def paragraphs(t):
        for part in t.split('\n\n'):
            if part.strip():story.append(p(part))
    for key,t in [('introduction','Bevezetés'),('executive_summary','Vezetői összefoglaló')]:
        title(t,key); paragraphs(report[key]); story.append(PageBreak())
    inputs={s['spec']['id']:s for s in report['report_data']['sections']}; sources={s['dataset']:s for s in report['report_data']['sources']}; fig=0
    for s in report['sections']:
        if s['number'] in (1,4):story.append(p('I. Migration Intelligence Platform' if s['number']==1 else 'II. Social Media Intelligence',small))
        title(f"{s['number']}. {s['title']}",s['id']); paragraphs(s['body']); inp=inputs[s['id']]
        for name,values,unit,period,src,meta in chart_specs(s['id'],inp['metrics']):
            g=bars(values,width,palette,meta,24 if s['id']=='behavior' else 12)
            if g is None:story.append(p(f'{name}: nincs ábrázolható adat.',small));continue
            fig+=1; source=sources[src]; caption=f'{fig}. ábra – {name}. Mértékegység: {unit}. Időszak: {period}. Forrás: [{source["id"]}] {src}; pillanatkép: {source["snapshot_timestamp"]}. A sávok a megfigyelt mutatók nagyságát jelzik; nem igazolnak fizikai eseményt vagy oksági kapcsolatot.'
            story.append(KeepTogether([g,p(caption,small)]))
        if inp['missing_fields']:story.append(p('Hiányzó bemeneti mezők: '+', '.join(inp['missing_fields']),small))
        story.append(PageBreak())
    for key,t in [('overall_conclusions','Átfogó következtetések'),('limitations','Módszertani korlátok'),('english_summary','English Summary')]:
        title(t,key); paragraphs(report[key]); story.append(PageBreak())
    title('Forrásjegyzék','references')
    for s in report['report_data']['sources']:
        story.append(p(f'[{s["id"]}] {s["dataset"]} – adatállomány. Pillanatkép: {s["snapshot_timestamp"]}. SHA-256: {s["sha256"]}',small)); story.append(Paragraph('<link href='+quoteattr(s['url'])+' color="#1199d3">'+escape(s['url'])+'</link>',small))
    story.append(p('A hivatkozások az összesített repoadatokra mutatnak. Az eredeti bejegyzések állításait a jelentés nem ellenőrizte önállóan.',small))
    fd,tmp=tempfile.mkstemp(suffix='.pdf',dir=target.parent); os.close(fd)
    try:
        doc=ReportDoc(tmp,pagesize=A4,title=rules['title'],author='Törésvonalak',leftMargin=margin,rightMargin=margin,topMargin=margin,bottomMargin=margin)
        doc.addPageTemplates([PageTemplate(id='Cover',frames=[Frame(margin,margin,W-2*margin,H-2*margin)],onPage=cover_page),PageTemplate(id='Interior',frames=[Frame(margin,margin,W-2*margin,H-2*margin)],onPage=interior)])
        doc.multiBuild(story); os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return target

def main():
    rules=json.loads((ROOT/'config/ai_report_rules.json').read_text(encoding='utf-8')); report=json.loads((ROOT/'ai-report-staged.json').read_text(encoding='utf-8')); print('Staged PDF:',render(report,rules))
if __name__=='__main__':main()
