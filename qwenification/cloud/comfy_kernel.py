# Qwenification Kaggle proxy kernel (GPU T4/P100, 30h/week free)
# How to use: kaggle.com -> Your profile -> Kernels -> New Kernel -> Accelerator GPU.
# Paste this whole file into the kernel's single code cell and click Run All.
# It prints a public URL; paste it into Qwenification -> Settings -> Providers -> kaggle.
import os, sys, time, json as _json, threading, subprocess, urllib.request, urllib.error
print("python", sys.version.split()[0])

# 1) install ComfyUI
if not os.path.isdir('/kaggle/working/comfyui'):
    subprocess.run('git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /kaggle/working/comfyui '
                   '&& pip install -q -r /kaggle/working/comfyui/requirements.txt '
                   '&& git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite /kaggle/working/comfyui/custom_nodes/videohelpersuite',
                   shell=True, check=False)

# 2) checkpoint: attach a Kaggle Dataset containing a .safetensors (fast, cached),
#    otherwise download SD1.5. Any attached model dir is symlinked in.
CKPT_DIR = '/kaggle/working/comfyui/models/checkpoints'
ckpts = [f for d in os.listdir('/kaggle/input') if os.path.isdir('/kaggle/input/'+d)
         for f in os.listdir('/kaggle/input/'+d) if f.endswith(('.safetensors','.ckpt'))]
if ckpts:
    src = next(os.path.join('/kaggle/input', d, f) for d in os.listdir('/kaggle/input')
               for f in os.listdir('/kaggle/input/'+d) if f.endswith(('.safetensors','.ckpt')))
    os.symlink(src, os.path.join(CKPT_DIR, os.path.basename(src)))
else:
    subprocess.run(['wget','-q','-O',CKPT_DIR+'/model.safetensors',
                    'https://huggingface.co/runwayml/stable-diffusion-v1-5/resolve/main/v1-5-pruned-emaonly.safetensors'])

# 3) start comfy
COMFY='/kaggle/working/comfyui'
proc = subprocess.Popen([sys.executable, COMFY+'/main.py','--listen','127.0.0.1','--port','8188'],
                        stdout=open('/tmp/comfy.log','wb'), stderr=subprocess.STDOUT)
BASE='http://127.0.0.1:8188'
for _ in range(90):
    try: urllib.request.urlopen(BASE+'/system_stats', timeout=2); break
    except Exception: time.sleep(2)

# 4) REST proxy (same protocol as cloud/colab_proxy.ipynb)
API_TOKEN = ""   # optional shared secret -> set same value in Qwenification provider api_key
from flask import Flask, request, Response, jsonify
app = Flask('qwen-proxy')
def _ok(): return (not API_TOKEN) or request.headers.get('X-Api-Key','')==API_TOKEN

@app.route('/health')
def health():
    try:
        s=_json.loads(urllib.request.urlopen(BASE+'/system_stats',timeout=5).read())
        return jsonify(ok=True,name='kaggle',gpu=s['devices'][0]['name'] if s.get('devices') else 'cpu',comfy=True)
    except Exception as e:
        return jsonify(ok=False,err=str(e)),503

@app.route('/upload',methods=['POST'])
def upload():
    if not _ok(): return jsonify(error='bad key'),401
    f=request.files['file']; safe=os.path.basename(f.filename).replace('..','_')
    f.save(os.path.join(COMFY,'input',safe)); return jsonify(name=safe)

@app.route('/prompt',methods=['POST'])
def prompt():
    if not _ok(): return jsonify(error='bad key'),401
    wf=request.get_json()['workflow']
    req=urllib.request.Request(BASE+'/prompt',data=_json.dumps({'prompt':wf,'client_id':'qwenification'}).encode(),
                               headers={'Content-Type':'application/json'})
    try: out=_json.loads(urllib.request.urlopen(req,timeout=60).read())
    except urllib.error.HTTPError as e: return jsonify(error=e.read().decode('utf-8','replace')[:500])
    if out.get('error'): return jsonify(error=str(out['error'])[:500])
    return jsonify(prompt_id=out['prompt_id'])

@app.route('/history/<pid>')
def history(pid):
    h=urllib.request.urlopen(BASE+'/history/'+pid,timeout=30).read()
    return Response(h,mimetype='application/json')

@app.route('/queue')
def queue():
    q=_json.loads(urllib.request.urlopen(BASE+'/queue',timeout=10).read())
    return jsonify(running=len(q.get('queue_running',[])),pending=len(q.get('queue_pending',[])))

@app.route('/view')
def view():
    qs='&'.join('%s=%s'%(k,request.args[k]) for k in request.args)
    return Response(urllib.request.urlopen(BASE+'/view?'+qs,timeout=600).read(),mimetype='application/octet-stream')

threading.Thread(target=lambda: app.run(host='127.0.0.1',port=9090),daemon=True).start()

# 5) tunnel: try cloudflared binary from PATH/kaggle, fallback pyngrok-style wget
subprocess.run('wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /tmp/cf && chmod +x /tmp/cf', shell=True)
tun=subprocess.Popen(['/tmp/cf','tunnel','--url','9090','--no-autoupdate'],stdout=open('/tmp/tun.log','wb'),stderr=subprocess.STDOUT)
url=''
for _ in range(20):
    time.sleep(1)
    m=[l.split()[-1] for l in open('/tmp/tun.log').read().splitlines() if 'https://' in l and 'trycloudflare' in l]
    if m: url=m[0]; break
print('='*60); print('PASTE INTO QWENIFICATION (provider: kaggle):'); print(url or 'TUNNEL FAILED - check /tmp/tun.log'); print('='*60)
