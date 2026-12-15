#pragma once

const char PAGE[] PROGMEM = R"rawhtml(
<!DOCTYPE html><html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flight Tracker</title>
<style>
body{font-family:sans-serif;text-align:center;padding:30px;background:#111;color:#eee}
button{font-size:1.3em;padding:16px 30px;margin:8px;border:3px solid transparent;border-radius:10px;color:#fff;background:#444}
button.active{border-color:#fff}
.chime{background:#0074d9}
input[type=range]{width:80%;margin-top:20px}
input[type=color]{width:80%;height:70px;border:0;border-radius:10px;background:none;padding:0}
#status{margin-top:10px;color:#aaa}
#banner{border-radius:12px;padding:14px;margin-bottom:16px;background:#555}
#banner .main{font-size:1.5em;font-weight:bold}
#banner .sub{font-size:0.95em;margin-top:4px;opacity:0.9}
.st-off{background:#b3261e !important}
.st-blank{background:#a66a00 !important}
.st-live{background:#1e8e3e !important}
</style></head><body>
<h2>Flight Tracker</h2>

<div id="banner"><div class="main">Connecting...</div><div class="sub"></div></div>

<button id="btnOn"  onclick="send('on')">ON</button>
<button id="btnOff" onclick="send('off')">OFF</button>

<h3>Color</h3>
<input type="color" id="picker" value="#00ff00">

<h3>Brightness</h3>
<input type="range" min="5" max="255" value="60"
 oninput="fetch('/b?v='+this.value)">

<h3>Chime</h3>
<button class="chime" onclick="send('chime')">Play chime</button><br>
<input type="range" id="vol" min="0" max="100" value="55"
 oninput="document.getElementById('volval').textContent=this.value"
 onchange="fetch('/vol?v='+this.value)">
<p>Volume: <span id="volval">55</span></p>

<h3>Image (32x32, centered)</h3>
<input type="file" id="file" accept="image/*"><br>
<button onclick="upload()">Upload</button>
<button onclick="send('clear')">Blank screen</button>
<div id="status"></div>

<script>
function status(t){ document.getElementById('status').textContent = t; }

const WHAT = {blank:'nothing drawn', color:'a solid color', image:'an image', flight:'flight info'};

function refresh(){
  const b = document.getElementById('banner');
  const main = b.querySelector('.main'), sub = b.querySelector('.sub');
  fetch('/status').then(r => r.json()).then(s => {
    const what = WHAT[s.mode] || s.mode;
    document.getElementById('btnOn').classList.toggle('active', s.on);
    document.getElementById('btnOff').classList.toggle('active', !s.on);
    if(!s.on){
      b.className = 'st-off';
      main.textContent = 'OFF - LEDs are dark';
      sub.textContent = 'When turned on it will show: ' + what;
    } else if(s.mode === 'blank'){
      b.className = 'st-blank';
      main.textContent = 'ON - blank screen';
      sub.textContent = 'Powered on, nothing is being drawn';
    } else {
      b.className = 'st-live';
      main.textContent = 'ON - showing ' + what;
      sub.textContent = '';
    }
  }).catch(() => {
    b.className = '';
    main.textContent = "Can't reach the board";
    sub.textContent = '';
  });
}

function send(cmd){ fetch('/do?c=' + cmd).then(refresh); }

// Show the saved volume when the page loads
fetch('/vol').then(r => r.text()).then(t => {
  document.getElementById('vol').value = t;
  document.getElementById('volval').textContent = t;
});

// Color picker: send live while dragging, at most every 100 ms
let last = 0, timer = null;
const picker = document.getElementById('picker');
function sendColor(){
  fetch('/color?hex=' + picker.value.substring(1));
}
picker.addEventListener('input', () => {
  const now = Date.now();
  if (now - last > 100) { last = now; sendColor(); }
  else { clearTimeout(timer); timer = setTimeout(sendColor, 100); }
});

function upload(){
  const f = document.getElementById('file').files[0];
  if(!f){ status('Pick a file first'); return; }
  const img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas');
    c.width = 32; c.height = 32;
    const x = c.getContext('2d');
    x.fillStyle = '#000'; x.fillRect(0,0,32,32);
    const s = Math.min(32/img.width, 32/img.height);
    const w = img.width*s, h = img.height*s;
    x.drawImage(img, (32-w)/2, (32-h)/2, w, h);
    const d = x.getImageData(0,0,32,32).data;
    let hex = '';
    for(let i=0;i<d.length;i+=4){
      const v = ((d[i]&0xF8)<<8) | ((d[i+1]&0xFC)<<3) | (d[i+2]>>3);
      hex += v.toString(16).padStart(4,'0');
    }
    status('Uploading...');
    fetch('/img', {method:'POST', body:hex})
      .then(r => r.text()).then(t => { status(t); refresh(); })
      .catch(() => status('Upload failed'));
  };
  img.src = URL.createObjectURL(f);
}

refresh();
setInterval(refresh, 2000);
</script>
</body></html>
)rawhtml";