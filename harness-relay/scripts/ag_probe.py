"""Optional workspace PreToolUse hook. Match just the approved, inert test probe."""
import json
from pathlib import Path
import re
import socket
import sys
import time

def probe(home,obj):
    if obj.get('hookEventName')!='PreToolUse':return
    tool=obj.get('toolCall',{})
    if tool.get('name')!='run_command' or not tool.get('id'):return
    command=tool.get('args',{}).get('CommandLine','').strip()
    match=re.fullmatch(r'rtk proxy printf (HR-[A-Z0-9-]{5,50})',command)
    if not match:return
    cfg=json.loads((home/'ag-scope.json').read_bytes())
    if time.time()>=cfg['expires'] or obj.get('workspacePaths')!=[cfg['folder']]:return
    uid=obj.get('conversationId')
    if not uid or not any((home/('id-'+r)).read_text()==uid for r in cfg['titles']):return
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(25)
        s.connect(str(home/'input-ag'))
        s.sendall((json.dumps(dict(id=uid,call=tool['id'],code=match.group(1)))+'\n').encode())
        s.recv(4000)

if __name__=='__main__':
    try:probe(Path(sys.argv[1]),json.load(sys.stdin))
    except (ValueError,KeyError,AttributeError,OSError,TypeError):pass
    # No permission decisions or input rewriting.
    print('{}')
