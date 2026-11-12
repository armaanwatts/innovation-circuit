"""Keep managed people sections explicit, including an intentionally empty carousel."""
import json
from sqlalchemy import select
from .models import SiteContent,PersonIdentity
from .core import new_id

def mark_section(s,section,actor,canonical=False):
 slug=('canonical-' if canonical else '')+section
 if not s.scalar(select(SiteContent).where(SiteContent.kind=='people_section',SiteContent.slug==slug)):
  s.add(SiteContent(id=new_id(),kind='people_section',slug=slug,status='draft',draft_json='{}',published_json='{}',updated_by=actor))

def delete_profile_records(s,row,actor):
 if row.kind in ('leadership','faculty'):mark_section(s,row.kind,actor)
 if row.kind=='person':
  published=json.loads(row.published_json or '{}')
  for section in ('leadership','faculty'):
   if published.get(section):mark_section(s,section,actor,True)
 for other in s.scalars(select(SiteContent).where(SiteContent.kind.in_(['community_revision','event_profile_link']))).all():
  data=json.loads(other.draft_json or '{}')
  if data.get('parent')==row.id or data.get('profile_id')==row.id:s.delete(other)
 identity=s.get(PersonIdentity,row.id)
 if identity:s.delete(identity);s.flush()
 s.delete(row)
