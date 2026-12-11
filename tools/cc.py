"""Dev-bridge client for Clearance Cut. Active only when devbridge.on sits beside the
installed add-in.

usage: python3 tools/cc.py job.json [timeout_s]
  job.json is a job such as {"cmd": "ping"} or {"cmd": "exec", "code": "out['n'] = 1"}
  (exec code gets app, out, core and adsk). Prints the result, or the error.
"""
import json
import os
import sys
import time

if sys.platform == 'win32':
    BASE = os.path.join(os.environ['APPDATA'], 'Autodesk', 'Autodesk Fusion 360')
else:
    BASE = os.path.expanduser('~/Library/Application Support/Autodesk/Autodesk Fusion 360')
D = os.path.join(BASE, 'API', 'AddIns', 'ClearanceCut', 'devjobs')


def main():
    job = json.load(open(sys.argv[1]))
    timeout = float(sys.argv[2]) if len(sys.argv) > 2 else 300
    jid = 'cc_%d' % int(time.time() * 1000)
    os.makedirs(os.path.join(D, 'inbox'), exist_ok=True)
    tmp = os.path.join(D, 'inbox', jid + '.part')
    with open(tmp, 'w') as f:
        json.dump(dict(job, job_id=jid), f)
    os.replace(tmp, os.path.join(D, 'inbox', jid + '.json'))
    res = os.path.join(D, 'outbox', jid + '.json')
    t0 = time.time()
    while not os.path.exists(res):
        if time.time() - t0 > timeout:
            sys.exit('TIMEOUT: is the add-in running with devbridge.on?')
        time.sleep(0.3)
    r = json.load(open(res))
    print(json.dumps(r.get('result'), indent=1, default=str))
    if r.get('error'):
        print('ERROR', r['error'])
        sys.exit(1)


if __name__ == '__main__':
    main()
