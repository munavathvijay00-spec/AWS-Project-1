"""Optional local inbox worker. Only import files that have stopped changing."""
from pathlib import Path
import time
from uuid import uuid4
from fastapi import HTTPException
from main import parse,ROOT

def scan(folder,previous):
    current={}
    for path in folder.iterdir():
        kind=path.suffix.lower()[1:]
        if kind not in ('csv','xlsx') or path.is_symlink() or not path.is_file() or path.name.startswith(('~','.')):
            continue
        info=path.stat()
        stamp=(info.st_size,info.st_mtime_ns)
        current[path]=stamp
        if previous.get(path)!=stamp:
            continue
        with path.open('rb') as f:
            data=f.read(5000001)
        if path.stat().st_mtime_ns!=stamp[1]:
            continue
        try:
            print(path.name,parse(data,kind,origin='Inbox '+kind.upper()),flush=True)
            status='processed'
        except HTTPException as exc:
            print(path.name,exc.detail,flush=True)
            status='rejected'
        dest=folder/status
        dest.mkdir(exist_ok=True)
        path.rename(dest/(uuid4().hex+path.suffix))
    return current

if __name__=='__main__':
    folder=ROOT/'inbox'
    folder.mkdir(exist_ok=True)
    print('Watching',folder,flush=True)
    previous={}
    while True:
        try:
            previous=scan(folder,previous)
        except OSError as error:
            print(error,flush=True)
        time.sleep(5)
