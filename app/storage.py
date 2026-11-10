"""Durable private Cloudinary assets; local disk is only a disposable cache."""
import os, re, tempfile
from pathlib import Path
import httpx
from fastapi import HTTPException
ROOT=Path(__file__).resolve().parent.parent

def cloud_enabled(): return os.getenv('STORAGE_BACKEND','local')=='cloudinary'

def relative(path):
    path=Path(path)
    try: rel=path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        # Migrate absolute paths recorded by the original macOS installation.
        raw=path.as_posix()
        for marker in ('/data/', '/static/media/'):
            if marker in raw:
                rel=Path(marker.lstrip('/')+raw.split(marker,1)[1]); break
        else: raise ValueError('Asset path is outside storage')
    if '..' in rel.parts or not (str(rel).startswith('data/') or str(rel).startswith('static/media/')):
        raise ValueError('Unsupported asset path')
    return rel

def public_id(path):
    prefix=os.getenv('CLOUDINARY_FOLDER','innovation-circuit').strip('/')
    if not re.fullmatch(r'[A-Za-z0-9_/-]+',prefix): raise ValueError('Invalid storage folder')
    return prefix+'/'+relative(path).as_posix()

def persist(path):
    if not cloud_enabled(): return
    try:
        import cloudinary.uploader
        cloudinary.uploader.upload(str(path),public_id=public_id(path),resource_type='raw',
            type='authenticated',overwrite=True,unique_filename=False,timeout=30)
    except Exception:
        raise HTTPException(503,'File storage unavailable; please retry') from None

def local_path(path):
    local=ROOT/relative(path) if cloud_enabled() else Path(path)
    if local.is_file() or not cloud_enabled(): return local
    import cloudinary.utils
    url=cloudinary.utils.cloudinary_url(public_id(path),resource_type='raw',
        type='authenticated',sign_url=True,secure=True)[0]
    try:
        with httpx.stream('GET',url,timeout=30,follow_redirects=False) as response:
            if response.status_code==404:return local
            response.raise_for_status()
            local.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=local.parent,delete=False) as f:
                temp=Path(f.name);size=0
                try:
                    for chunk in response.iter_bytes():
                        size+=len(chunk)
                        if size>32*1024*1024:raise ValueError('Asset too large')
                        f.write(chunk)
                except BaseException:
                    temp.unlink(missing_ok=True);raise
            temp.replace(local)
    except Exception:
        raise HTTPException(503,'File storage unavailable; please retry') from None
    return local

def exists(path): return local_path(path).is_file()

def remove(path):
    if cloud_enabled():
        import cloudinary.uploader
        try: cloudinary.uploader.destroy(public_id(path),resource_type='raw',type='authenticated',invalidate=True,timeout=15)
        except Exception: raise HTTPException(503,'File storage unavailable; please retry') from None
        (ROOT/relative(path)).unlink(missing_ok=True)
    else: Path(path).unlink(missing_ok=True)
