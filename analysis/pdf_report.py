"""Render audited Migration OSINT JSON to PDF, without an AI API call."""
import argparse
import json
import math
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether
from reportlab.graphics.shapes import Drawing, Rect, String

ROOT = Path(__file__).resolve().parents[1]
NAVY = colors.HexColor('#073a58')
BLUE = colors.HexColor('#1199d3')
MUTED = colors.HexColor('#526b7a')
SECTIONS = [('lead','Vezetői összefoglaló'),('overview','Helyzetértékelés'),('routes','Migrációs útvonalak'),('online_narratives','Online narratívák'),('language_intelligence','Nyelvi intelligencia'),('regional_intelligence','Földrajzi intelligencia'),('topic_intelligence','Tematikus elemzés'),('coordination_intelligence','Koordinációs indikátorok'),('historical_trends','Időbeli összehasonlítás'),('correlations','Összefüggések'),('outlook','Kilátások'),('limitations','Módszertani korlátok'),('english_summary','English summary')]
LANG = {'en':'Angol','es':'Spanyol','de':'Német','fr':'Francia','ru':'Orosz','ar':'Arab','uk':'Ukrán','unknown':'Ismeretlen'}
REG = {'MIDDLE_EAST':'Közel-Kelet','NORTH_AFRICA':'Észak-Afrika','WESTERN_MED':'Nyugat-Mediterráneum','SOUTH_ASIA':'Dél-Ázsia','HORN':'Afrika szarva','ENGLISH_CHANNEL':'La Manche','WESTERN_BALKANS':'Nyugat-Balkán'}
TOP = {'migration_policy':'Migrációs politika','migration_routes':'Migrációs útvonalak','border_security':'Határbiztonság','human_smuggling':'Embercsempészet','human_trafficking':'Emberkereskedelem','humanitarian_situation':'Humanitárius helyzet','verification_related':'Ellenőrzés'}

def fmt(n):
    return f'{n:,.0f}'.replace(',', ' ')

def render(data, target):
    if data.get('status') != 'generated_unreviewed' or data.get('quality_review',{}).get('automated_pass') is not True:
        raise ValueError('Only reports passing automated review may be published')
    day = date.fromisoformat(data['date']).isoformat()
    report = data['report']
    for key in ['title'] + [k for k,_ in SECTIONS]:
        if not isinstance(report.get(key),str) or not report[key].strip():
            raise ValueError(f'Missing report field: {key}')
    fontdir = Path(os.getenv('REPORT_FONT_DIR','/usr/share/fonts/truetype/dejavu'))
    for name,file in [('DV','DejaVuSans.ttf'),('DVB','DejaVuSans-Bold.ttf')]:
        pdfmetrics.registerFont(TTFont(name,str(fontdir/file)))
    styles = {k:ParagraphStyle(k,fontName=f,fontSize=s,leading=l,textColor=c,spaceAfter=a,keepWithNext=keep) for k,f,s,l,c,a,keep in [('title','DVB',23,29,NAVY,14,True),('head','DVB',13,18,NAVY,7,True),('body','DV',10,15,colors.HexColor('#243746'),9,False),('small','DV',8,12,MUTED,7,False)]}
    story=[]
    def p(value,style='body'):
        story.append(Paragraph(escape(str(value)).replace('\n','<br/>'),styles[style]))
    def chart(title,values,labels,note,exclude=()):
        if not isinstance(values,dict): return
        rows=sorted(((str(k),v) for k,v in values.items() if str(k).lower() not in exclude and isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0),key=lambda x:-x[1])[:8]
        if not rows:return
        d=Drawing(480, len(rows)*24+8)
        peak=rows[0][1]
        for i,(k,v) in enumerate(rows):
            y=d.height-24*(i+1)
            label=labels.get(k,k.replace('_',' '))[:30]
            d.add(String(0,y+5,label,fontName='DV',fontSize=8,fillColor=NAVY))
            d.add(Rect(177,y,235*v/peak,13,fillColor=BLUE,strokeColor=None))
            d.add(String(420,y+3,fmt(v),fontName='DV',fontSize=8,fillColor=NAVY))
        story.append(KeepTogether([Paragraph(escape(title),styles['head']),d,Paragraph(escape(note),styles['small'])]))
    sm=data.get('monitor_metrics',{}).get('social_media_intelligence',{})
    reg=sm.get('regional',{}); bot=sm.get('coordination',{})
    p('TÖRÉSVONALAK  /  MIGRATION OSINT MONITOR','small')
    p(report['title'],'title')
    p(f'Jelentés dátuma: {day} | AI-modell: {data.get("model","-")}','small')
    p(f'Előállítás: {data.get("generated_at","-")} | Dashboard: {data.get("data_updated_at","-")}','small')
    p('AI által készített, automatikusan ellenőrzött jelentés. Emberi szakértői validálás nem történt.','body')
    for key,label in SECTIONS:
        p(label,'head'); p(report[key])
        if key=='language_intelligence':
            p(f'Regionális adatállomány: {reg.get("start_date","-")} óta; pillanatkép: {reg.get("generated_at","-")}.','small')
            chart('Nyelvi megoszlás – vezető azonosított nyelvek',reg.get('language_counts'),LANG,'Forrás: a jelentés regionális adatpillanatképe. Ismeretlen nyelv nélkül; nem napi adatok.',('unknown','und'))
        elif key=='regional_intelligence':
            chart('Leggyakoribb azonosított régiók',reg.get('region_counts'),REG,'Forrás: regionális adatpillanatkép. Többszörös címkézés lehetséges; nem igazolt eseményhelyek.',('unknown','global'))
        elif key=='topic_intelligence':
            chart('Leggyakoribb azonosított témák',reg.get('topic_counts'),TOP,'Forrás: regionális adatpillanatkép. A kategóriák átfedhetnek; besorolatlan tartalmak nélkül.',('uncategorized','unknown'))
        elif key=='coordination_intelligence':
            p(f'Koordinációs pillanatkép: {bot.get("generated_at","-")}. A jelzések nem bizonyítanak bottevékenységet.','small')
            chart('Platformonkénti elemzett tartalmak',bot.get('analyzed_platform_counts'),{},'Forrás: koordinációs adatpillanatkép; a regionális minta ettől eltérhet.')
    p('Forrásjegyzék','head')
    for source in data.get('sources',[]):
        p(f'[{source.get("id","-")}] {source.get("platform","")} | {source.get("published_at","")}\n{source.get("url","")}','small')
    p('A forráshivatkozások online állításokat dokumentálnak, nem függetlenül igazolt eseményeket.','small')
    def footer(canvas,doc):
        canvas.setStrokeColor(colors.HexColor('#d9e5eb'));canvas.line(48,42,A4[0]-48,42)
        canvas.setFont('DV',8);canvas.setFillColor(MUTED)
        canvas.drawString(48,29,f'Migration OSINT Monitor | {day}')
        canvas.drawRightString(A4[0]-48,29,str(doc.page))
    SimpleDocTemplate(str(target),pagesize=A4,leftMargin=48,rightMargin=48,topMargin=42,bottomMargin=54,title=report['title'],author='Migration OSINT Monitor').build(story,onFirstPage=footer,onLaterPages=footer)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=ROOT);args=parser.parse_args()
    root=args.root;data=json.loads((root/'ai-report-latest.json').read_text(encoding='utf-8'))
    day=date.fromisoformat(data['date']).isoformat();archive=root/'ai-reports';archive.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        temp=Path(tmp)/'report.pdf';render(data,temp)
        if temp.stat().st_size<1000:raise RuntimeError('Invalid PDF')
        copy=Path(tmp)/'latest.pdf';shutil.copyfile(temp,copy)
        os.replace(temp,archive/f'{day}.pdf');os.replace(copy,root/'ai-report-latest.pdf')
    print(f'PDF generated: {day}')

if __name__=='__main__':main()
