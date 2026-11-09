"""Run locally with the NEW project's .env; source project remains unchanged."""
import argparse, os, sqlite3, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dotenv import dotenv_values
from sqlalchemy import create_engine, inspect, select, func
from app.core import engine, ROOT, SECRET
from app.models import Base
from app import storage

PATH_COLUMNS={'event_media':'file_path','event_people':'photo_path',
              'certificate_templates':'path','certificate_issued_archives':'pdf_path'}

def migrate(source,apply=False):
 source=Path(source).expanduser().resolve()
 db=source/'data'/'innovation_circuit.db'
 if not db.is_file():raise SystemExit('Source SQLite database not found')
 if engine.dialect.name!='postgresql':raise SystemExit('Target DATABASE_URL must be Neon PostgreSQL')
 if not storage.cloud_enabled():raise SystemExit('Set STORAGE_BACKEND=cloudinary')
 old_secret=dotenv_values(source/'.env').get('APP_SECRET')
 if not old_secret or old_secret!=SECRET:
  raise SystemExit('Set the NEW project APP_SECRET to the existing source APP_SECRET before migration. Do not share it.')
 with tempfile.TemporaryDirectory(prefix='ic-migration-') as temp:
  # SQLite backup API gives a consistent, read-only source snapshot.
  with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as src, sqlite3.connect(Path(temp)/'snapshot.db') as dest:src.backup(dest)
  original=create_engine('sqlite:///'+str(Path(temp)/'snapshot.db'))
  try:
   existing=set(inspect(original).get_table_names())
   unknown=existing-set(Base.metadata.tables)-{'sqlite_sequence','alembic_version'}
   if unknown:raise SystemExit('Unrecognised source tables; migration needs review: '+', '.join(sorted(unknown)))
   records={};assets={}
   with original.connect() as c:
    for table in Base.metadata.sorted_tables:
     if table.name not in existing:continue
     cols={x['name'] for x in inspect(original).get_columns(table.name)}
     unknown_cols=cols-set(table.c.keys())
     if unknown_cols:raise SystemExit('Unknown columns in '+table.name+'; migration needs review')
     rows=[dict(row) for row in c.execute(select(*(col for col in table.c if col.name in cols))).mappings()]
     for row in rows:
      attr=PATH_COLUMNS.get(table.name)
      if attr and row.get(attr):
       rel=storage.relative(row[attr]);local=source/rel
       if not local.is_file():raise SystemExit('Missing source asset: '+str(rel))
       assets[str(rel)]=local;row[attr]=str(ROOT/rel)
      if table.name=='notification_outbox' and row.get('status') in ('pending','sending','failed'):
       row['status']='review';row['last_error']='Held during cloud migration; review before resending'
     # Expire old sessions and one-time proofs on cutover.
     if table.name in ('sessions','email_challenges','email_proofs','payment_sessions'):rows=[]
     records[table.name]=rows
     print(table.name+': '+str(len(rows))+' records')
   for p in (source/'static'/'media').glob('*'):
    if p.is_file() and p.suffix=='.webp':assets[str(p.relative_to(source))]=p
   print('Assets to copy:',len(assets))
   if not apply:
    print('Dry run only. Stop the old server/worker, back up locally, then rerun with --apply.');return
   Base.metadata.create_all(engine)
   with engine.begin() as target:
    # Lock all application tables to prevent writes during an atomic import.
    target.exec_driver_sql('LOCK TABLE '+', '.join('"'+t.name+'"' for t in Base.metadata.sorted_tables)+' IN ACCESS EXCLUSIVE MODE')
    for table in Base.metadata.sorted_tables:
     if target.scalar(select(func.count()).select_from(table)):
      raise SystemExit('Target is not empty. Nothing imported; use a new Neon database/branch.')
    for local in assets.values():storage.persist(local)
    for table in Base.metadata.sorted_tables:
     rows=records.get(table.name,[])
     for start in range(0,len(rows),200):target.execute(table.insert(),rows[start:start+200])
     if target.scalar(select(func.count()).select_from(table))!=len(rows):raise RuntimeError('Migration count mismatch')
   print('Migration complete. Original source unchanged. Old unsent emails remain on review hold.')
  finally:original.dispose()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--apply',action='store_true');a=p.parse_args()
 migrate(a.source,a.apply)
