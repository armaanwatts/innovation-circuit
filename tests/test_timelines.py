import pytest
from fastapi import HTTPException
from app.timelines import clean_date,label,clean_entries,legacy_progress,legacy_achievements,render

def test_dates_preserve_precision_and_reject_invalid_dates():
 for x in ['2026','2026-10','2026-10-20']:assert clean_date(x)==x
 assert label('2026')=='2026' and label('2026-10')=='Oct 2026' and label('2026-10-20')=='20 Oct 2026'
 for x in ['2026-02-30','2026-13','2026-1','today','0000']:
  with pytest.raises(HTTPException):clean_date(x)
 rows=clean_entries([{'id':'a','title':'Later','date':'2026-11'},{'id':'b','title':'Earlier','date':'2026-10'},{'id':'c','title':'Unknown'}]);html=render(rows)
 assert html.index('Earlier')<html.index('Later')<html.index('Unknown') and 'datetime="2026-10"' in html
 with pytest.raises(HTTPException):clean_entries([{'title':'Unsafe','url':'javascript:alert(1)'}])

def test_legacy_timelines_are_render_only_and_keep_descriptions():
 source='Oct, 2026 — Concept\n\nThe idea emerged.\n\nOct, 2026 — Prototype\n\nFirst working version.'
 rows=legacy_progress(source);assert len(rows)==2 and rows[0]['date']=='2026-10' and 'idea emerged' in rows[0]['_html']
 assert legacy_progress('This has no dates.\n\nKeep all these notes.') is None
 assert 'First working version.' in render(rows)
 rich='ICRICH1:<p><strong>Student-led development</strong></p><p>Built by two students.</p><p><strong>Real-world testing</strong></p><p>Used on campus.</p>'
 cards=legacy_achievements(rich);assert cards.count('<article>')==2 and 'Built by two students.' in cards and 'Used on campus.' in cards
