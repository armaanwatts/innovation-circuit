"""Regression test for legacy speakers, new grouped people, scoped photos and reordering."""
import io,os,tempfile
os.environ['APP_SECRET']='test-host-speaker-secret-abcdefghijklmnopqrstuvwxyz-0123456789'
os.environ['DATABASE_URL']='sqlite:///'+tempfile.mktemp(prefix='ic-people-',suffix='.db')
os.environ['COOKIE_SECURE']='false'
from fastapi.testclient import TestClient
from sqlalchemy import select
from PIL import Image
from app.main import app
from app.models import Base, User, Role, Event, EventPerson
from app.core import DB, engine, new_id, ph,totp_secret,get_totp

def png():
    img=Image.new('RGB',(200,200),'steelblue');b=io.BytesIO();img.save(b,'PNG');return b.getvalue()

def test_legacy_migration_and_host_speaker_workflows():
    Base.metadata.create_all(engine)
    secret=totp_secret()
    with DB() as s:
        s.add(User(id='root_people',email='test-root@sample.org',name='Root',pass_hash=ph.hash('sample-password-123456'),totp_secret=secret));s.flush()
        s.add(Role(id=new_id(),user_id='root_people',role='superadmin',scope_kind='society',scope_id='*'))
        s.add(Event(id=new_id(),slug='domaiyn-labs-founders-session',title='DomAiyn Labs — A Conversation with the Founders',category='Founders Session',start='2027-11-20T13:30:00+05:30',created_by='root_people',status='published',speaker='Parth Varshney & Pragat Pagariya',speaker_role='Founder & CEO; Co-Founder & CTO'))
        s.add(Event(id=new_id(),slug='old-guest-talk',title='An Old Guest Talk',category='Lecture',start='2027-11-25T13:30:00+05:30',created_by='root_people',status='published',speaker='Legacy Dr Speaker & Co',speaker_role='Founder; Writer'))
        s.commit()
    with TestClient(app) as client:
        dom=client.get('/api/events/domaiyn-labs-founders-session').json()
        assert [x['name'] for x in dom['hosts']]==['The Innovation Circuit']
        assert [x['name'] for x in dom['speakers']]==['Parth Varshney','Pragat Pagariya']
        assert [x['designation'] for x in dom['speakers']]==['Founder & CEO','Co-Founder & CTO']
        assert [x['organisation'] for x in dom['speakers']]==['DomAiyn Labs','DomAiyn Labs']
        legacy=client.get('/api/events/old-guest-talk').json()
        assert legacy['speakers'][0]['name']=='Legacy Dr Speaker & Co'
        assert legacy['speakers'][0]['designation']=='Founder; Writer'
        assert legacy['hosts']==[]
        credentials=client.post('/api/admin/login',json={'email':'test-root@sample.org','password':'sample-password-123456','totp':get_totp(secret)})
        assert credentials.status_code==200,credentials.text
        head={'X-CSRF-Token':credentials.json()['csrf']}
        event=next(e for e in client.get('/api/admin/events').json() if e['slug']=='domaiyn-labs-founders-session')
        def payload(event):
            keys=['title','slug','category','start','end','duration','location','venue','mode','capacity','visibility','eligibility','invitation_required','description','long','speaker','speakerRole','agenda','faqs','question','art','glyph','division','hosts','speakers']
            d={k:event[k] for k in keys}
            return d
        p=payload(event)
        p['hosts'].append({'name':'York Entrepreneurship Society','designation':'Collaborating host','organisation':'University of York Mumbai','bio':'Guest event collaborator'})
        p['speakers'][0]['bio']='Founder and AI security leader'
        p['speakers'].insert(0,p['speakers'].pop(1))
        update=client.put('/api/admin/events/domaiyn-labs-founders-session',json=p,headers=head)
        assert update.status_code==200,update.text
        new=update.json()
        assert [x['name'] for x in new['hosts']]==['The Innovation Circuit','York Entrepreneurship Society']
        assert [x['name'] for x in new['speakers']]==['Pragat Pagariya','Parth Varshney']
        first_id=new['speakers'][0]['id']
        upload=client.post(f'/api/admin/events/domaiyn-labs-founders-session/people/{first_id}/photo',headers=head,files={'file':('portrait.png',png(),'image/png')})
        assert upload.status_code==200,upload.text
        assert upload.json()['photo_url']
        public=client.get('/api/events/domaiyn-labs-founders-session').json()
        assert public['speakers'][0]['photo_url']
        photo=client.get(public['speakers'][0]['photo_url'])
        assert photo.status_code==200 and photo.content.startswith(b'\xff\xd8')
        assert client.get('/api/events/old-guest-talk/people/'+first_id+'/photo').status_code==404
        assert client.post('/api/admin/events/domaiyn-labs-founders-session/people/'+first_id+'/photo',files={'file':('x.png',png(),'image/png')}).status_code==403
        assert client.post('/api/admin/events/domaiyn-labs-founders-session/people/'+first_id+'/photo',headers=head,files={'file':('bad.png',b'garbage','image/png')}).status_code==415
        p=payload(client.get('/api/admin/events').json()[0]) if client.get('/api/admin/events').json()[0]['slug']=='domaiyn-labs-founders-session' else payload(next(e for e in client.get('/api/admin/events').json() if e['slug']=='domaiyn-labs-founders-session'))
        p['hosts']=[];p['speakers']=[]
        removed=client.put('/api/admin/events/domaiyn-labs-founders-session',json=p,headers=head)
        assert removed.status_code==200,removed.text
        assert client.get('/api/events/domaiyn-labs-founders-session').json()['speakers']==[]
        assert client.get(public['speakers'][0]['photo_url']).status_code==404
        assert 'people-columns' in client.get('/admin').text
        assert 'peopleSectionHTML' in client.get('/events').text
        with DB() as s:
            e=s.scalar(select(Event).where(Event.slug=='domaiyn-labs-founders-session'))
            assert e.speaker=='Parth Varshney & Pragat Pagariya'  # legacy stays intact
            assert not s.scalars(select(EventPerson).where(EventPerson.event_id==e.id)).all()
    # Migration must not restore entries that administrators intentionally removed.
    from app.event_people import migrate_legacy_people
    migrate_legacy_people()
    with DB() as s:
        e=s.scalar(select(Event).where(Event.slug=='domaiyn-labs-founders-session'))
        assert not s.scalars(select(EventPerson).where(EventPerson.event_id==e.id)).all()
