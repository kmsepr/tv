#!/usr/bin/env python3
import os
import time
import logging
import random
import requests
import subprocess
from urllib.parse import quote
from flask import Flask, Response, render_template_string, abort, stream_with_context, request

# ============================================================
# Basic Setup
# ============================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

app = Flask(__name__)

REFRESH_INTERVAL = 1800
LOGO_FALLBACK = "https://iptv-org.github.io/assets/logo.png"

# ============================================================
# PLAYLISTS (QUALITY REMOVED) - UPDATED WITH MANY LANGUAGES
# ============================================================
PLAYLISTS = {
    "all": "https://iptv-org.github.io/iptv/index.m3u",

    # Countries
    "india": "https://iptv-org.github.io/iptv/countries/in.m3u",
    "usa": "https://iptv-org.github.io/iptv/countries/us.m3u",
    "uk": "https://iptv-org.github.io/iptv/countries/uk.m3u",
    "uae": "https://iptv-org.github.io/iptv/countries/ae.m3u",
    "newzealand": "https://iptv-org.github.io/iptv/countries/nz.m3u",
    "saudi": "https://iptv-org.github.io/iptv/countries/sa.m3u",
    "pakistan": "https://iptv-org.github.io/iptv/countries/pk.m3u",
    "iran": "https://iptv-org.github.io/iptv/countries/ir.m3u",

    # Categories
    "news": "https://iptv-org.github.io/iptv/categories/news.m3u",
    "sports": "https://iptv-org.github.io/iptv/categories/sports.m3u",
    "movies": "https://iptv-org.github.io/iptv/categories/movies.m3u",
    "music": "https://iptv-org.github.io/iptv/categories/music.m3u",
    "kids": "https://iptv-org.github.io/iptv/categories/kids.m3u",
    "entertainment": "https://iptv-org.github.io/iptv/categories/entertainment.m3u",

    # Languages (extended list)
    "english":   "https://iptv-org.github.io/iptv/languages/eng.m3u",
    "hindi":     "https://iptv-org.github.io/iptv/languages/hin.m3u",
    "tamil":     "https://iptv-org.github.io/iptv/languages/tam.m3u",
    "telugu":    "https://iptv-org.github.io/iptv/languages/tel.m3u",
    "malayalam": "https://iptv-org.github.io/iptv/languages/mal.m3u",
    "kannada":   "https://iptv-org.github.io/iptv/languages/kan.m3u",
    "marathi":   "https://iptv-org.github.io/iptv/languages/mar.m3u",
    "gujarati":  "https://iptv-org.github.io/iptv/languages/guj.m3u",
    "bengali":   "https://iptv-org.github.io/iptv/languages/ben.m3u",
    "punjabi":   "https://iptv-org.github.io/iptv/languages/pan.m3u",

    # International languages
    "arabic":  "https://iptv-org.github.io/iptv/languages/ara.m3u",
    "urdu":    "https://iptv-org.github.io/iptv/languages/urd.m3u",
    "french":  "https://iptv-org.github.io/iptv/languages/fra.m3u",
    "spanish": "https://iptv-org.github.io/iptv/languages/spa.m3u",
    "german":  "https://iptv-org.github.io/iptv/languages/deu.m3u",
    "turkish": "https://iptv-org.github.io/iptv/languages/tur.m3u",
    "russian": "https://iptv-org.github.io/iptv/languages/rus.m3u",
    "chinese": "https://iptv-org.github.io/iptv/languages/zho.m3u",
    "japanese":"https://iptv-org.github.io/iptv/languages/jpn.m3u",
    "korean":  "https://iptv-org.github.io/iptv/languages/kor.m3u",

    "vietnamese": "https://iptv-org.github.io/iptv/languages/vie.m3u",
}

SHELF_GROUPS = {
    "Featured": ["all"],
    "Countries": ["india", "usa", "uk", "uae", "newzealand", "saudi", "pakistan", "iran"],
    "Categories": ["news", "sports", "movies", "music", "kids", "entertainment"],
    "Languages": [
        "english", "hindi", "tamil", "telugu", "malayalam", "kannada",
        "marathi", "gujarati", "bengali", "punjabi", "arabic", "urdu",
        "french", "spanish", "german", "turkish", "russian", "chinese",
        "japanese", "korean", "vietnamese"
    ],
}

CACHE = {}

# ============================================================
# M3U PARSER
# ============================================================
def parse_extinf(line: str):
    if "," in line:
        left, title = line.split(",", 1)
    else:
        left, title = line, ""

    attrs = {}
    pos = 0
    while True:
        eq = left.find("=", pos)
        if eq == -1:
            break
        key_end = eq
        key_start = left.rfind(" ", 0, key_end)
        colon = left.rfind(":", 0, key_end)
        if colon > key_start:
            key_start = colon
        key = left[key_start + 1:key_end].strip()

        if eq + 1 < len(left) and left[eq + 1] == '"':
            val_start = eq + 2
            val_end = left.find('"', val_start)
            if val_end == -1:
                break
            val = left[val_start:val_end]
            pos = val_end + 1
        else:
            val_end = left.find(" ", eq + 1)
            if val_end == -1:
                val_end = len(left)
            val = left[eq + 1:val_end].strip()
            pos = val_end

        attrs[key] = val
    return attrs, title.strip()

def parse_m3u(text: str):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    channels = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("#EXTINF"):
            attrs, title = parse_extinf(lines[i])
            j = i + 1
            url = None
            while j < len(lines):
                if not lines[j].startswith("#"):
                    url = lines[j]
                    break
                j += 1
            if url:
                channels.append({
                    "title": title or attrs.get("tvg-name") or "Unknown",
                    "url": url,
                    "logo": attrs.get("tvg-logo") or "",
                    "group": attrs.get("group-title") or "",
                    "tvg_id": attrs.get("tvg-id") or "",
                })
            i = j + 1
        else:
            i += 1
    return channels

# ============================================================
# Cache Loader
# ============================================================
def get_channels(name: str):
    now = time.time()
    cached = CACHE.get(name)
    if cached and now - cached.get("time", 0) < REFRESH_INTERVAL:
        return cached["channels"]

    url = PLAYLISTS.get(name)
    if not url:
        logging.error("Playlist not found: %s", name)
        return []

    logging.info("[%s] Fetching playlist: %s", name, url)
    try:
        resp = requests.get(url, timeout=25)
        resp.raise_for_status()
        channels = parse_m3u(resp.text)
        CACHE[name] = {"time": now, "channels": channels}
        logging.info("[%s] Loaded %d channels", name, len(channels))
        return channels
    except Exception as e:
        logging.error("Load failed %s: %s", name, e)
        return []

# ============================================================
# HTML TEMPLATES
# ============================================================
HOME_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>IPTVFLIX — Live TV</title>
<style>
:root{
  --bg:#141414;
  --surface:#1f1f1f;
  --surface-hover:#2b2b2b;
  --accent:#e50914;
  --accent-hover:#f6121d;
  --text:#ffffff;
  --muted:#b3b3b3;
  --fav:#f5c518;
  --border:#333333;
}
*{box-sizing:border-box}
body{
  background:var(--bg);
  color:var(--text);
  font-family:Arial,Helvetica,sans-serif;
  margin:0;
  padding:0 0 36px 0;
}
a:focus,button:focus,input:focus{
  outline:3px solid #ffffff;
  outline-offset:2px;
}

/* Top bar */
.topbar{
  position:sticky;
  top:0;
  z-index:20;
  background:rgba(20,20,20,0.96);
  border-bottom:1px solid var(--border);
  padding:12px 16px;
  display:flex;
  flex-wrap:wrap;
  align-items:center;
  justify-content:space-between;
  gap:10px;
}
.brand{
  font-size:22px;
  font-weight:bold;
  letter-spacing:1.5px;
  color:var(--accent);
  text-decoration:none;
}
.nav-actions{
  display:flex;
  flex-wrap:wrap;
  align-items:center;
  gap:8px;
}
.btn-red{
  background:var(--accent);
  color:#fff;
  text-decoration:none;
  padding:8px 14px;
  border-radius:4px;
  font-weight:bold;
  font-size:14px;
  border:none;
  cursor:pointer;
  display:inline-block;
}
.btn-red:hover{background:var(--accent-hover)}
.btn-fav{
  background:var(--surface);
  color:var(--fav);
  border:1px solid var(--fav);
  text-decoration:none;
  padding:8px 12px;
  border-radius:4px;
  font-weight:bold;
  font-size:14px;
  display:inline-block;
}
.btn-fav:hover{background:var(--fav);color:#000}

.search-form{
  display:flex;
  align-items:center;
  gap:6px;
}
.search-form input{
  padding:8px 10px;
  border-radius:4px;
  background:#0d0d0d;
  border:1px solid #555;
  color:#fff;
  font-size:14px;
  width:170px;
}
.btn-dark{
  padding:8px 11px;
  border-radius:4px;
  border:1px solid #666;
  background:var(--surface);
  color:#fff;
  font-size:14px;
  cursor:pointer;
}
.btn-dark:hover{background:var(--surface-hover);border-color:#fff}

/* Hero Banner */
.hero{
  background:linear-gradient(90deg, rgba(20,20,20,0.98) 0%, rgba(20,20,20,0.82) 60%, rgba(229,9,20,0.22) 100%), var(--surface);
  padding:22px 16px;
  border-bottom:1px solid var(--border);
}
.hero h1{
  margin:0 0 8px 0;
  font-size:24px;
}
.hero p{
  margin:0 0 14px 0;
  color:var(--muted);
  font-size:14px;
  max-width:680px;
}
.shortcut-bar{
  display:flex;
  flex-wrap:wrap;
  gap:8px;
  font-size:12px;
  color:var(--muted);
}
.kbd{
  background:#000;
  border:1px solid #555;
  color:#fff;
  padding:2px 6px;
  border-radius:4px;
  font-family:monospace;
}

/* Shelves */
.container{padding:8px 16px}
.shelf{margin-top:20px}
.shelf-title{
  margin:0 0 10px 0;
  font-size:18px;
  border-left:4px solid var(--accent);
  padding-left:10px;
}
.tile-grid{
  display:grid;
  grid-template-columns:repeat(auto-fill, minmax(145px, 1fr));
  gap:10px;
}
.tile{
  background:var(--surface);
  border:1px solid var(--border);
  border-radius:6px;
  padding:12px;
  text-decoration:none;
  color:var(--text);
  display:flex;
  flex-direction:column;
  justify-content:space-between;
  min-height:74px;
  transition:transform 0.12s ease, background 0.12s ease;
}
.tile:hover{
  background:var(--surface-hover);
  border-color:var(--accent);
  transform:translateY(-2px);
}
.tile-num{
  font-size:12px;
  color:var(--muted);
  font-family:monospace;
}
.tile-name{
  font-size:15px;
  font-weight:bold;
  margin-top:4px;
}
</style>
</head>
<body>

<div class="topbar">
  <a class="brand" href="/">IPTVFLIX</a>

  <div class="nav-actions">
    <a class="btn-red" href="/random" id="btn-random">0: 🎲 Random</a>
    <a class="btn-fav" href="/favourites" id="btn-favs">⭐ Favourites</a>

    <form class="search-form" action="/search" method="get">
      <input id="home-search" name="q" placeholder="Search channel..." >
      <button class="btn-dark" type="submit">🔍</button>
    </form>
  </div>
</div>

<div class="hero">
  <h1>Unlimited Live Channels. Instant Playback.</h1>
  <p>Browse global TV playlists by country, genre, or language—or jump straight into a random stream or low-data 240p feed.</p>
  <div class="shortcut-bar">
    <span><span class="kbd">0</span> Random Channel</span>
    <span><span class="kbd">/</span> Search</span>
    <span><span class="kbd">1</span>–<span class="kbd">9</span> Quick Jump</span>
    <span><span class="kbd">Esc</span> Exit Input</span>
  </div>
</div>

<div class="container">
  {% set ns = namespace(counter=1) %}
  {% for section_name, keys in shelves.items() %}
  <div class="shelf" id="shelf-{{ loop.index }}">
    <h2 class="shelf-title">{{ section_name }}</h2>
    <div class="tile-grid">
      {% for key in keys %}
      <a class="tile" href="/list/{{ key }}" {% if ns.counter <= 9 %}data-hotkey="{{ ns.counter }}"{% endif %}>
        <span class="tile-num">{% if ns.counter <= 9 %}Key {{ ns.counter }}{% else %}Playlist{% endif %}</span>
        <span class="tile-name">{{ key|capitalize }}</span>
      </a>
      {% set ns.counter = ns.counter + 1 %}
      {% endfor %}
    </div>
  </div>
  {% endfor %}
</div>

<script>
document.addEventListener("keydown", function(e){
  const active = document.activeElement;
  const isTyping = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");

  if(e.key === "Escape"){
    if(isTyping){ active.blur(); }
    return;
  }

  if(isTyping){
    return;
  }

  if(e.key === "0"){
    e.preventDefault();
    window.location.href = "/random";
    return;
  }

  if(e.key === "/"){
    e.preventDefault();
    const box = document.getElementById("home-search");
    if(box){ box.focus(); box.select(); }
    return;
  }

  if(/^[1-9]$/.test(e.key)){
    const target = document.querySelector('.tile[data-hotkey="' + e.key + '"]');
    if(target){
      e.preventDefault();
      window.location.href = target.getAttribute("href");
    }
  }
});
</script>
</body>
</html>"""

LIST_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ group|capitalize }} Channels — IPTVFLIX</title>
<style>
body{background:#141414;color:#fff;font-family:Arial;padding:12px;margin:0}
a:focus,button:focus,input:focus{outline:3px solid #fff;outline-offset:2px}
.card{display:flex;align-items:center;gap:10px;border:1px solid #333;border-radius:6px;padding:8px;margin:8px 0;background:#1f1f1f}
.card img{width:42px;height:42px;background:#2a2a2a;border-radius:6px}
a.btn{border:1px solid #555;color:#fff;padding:6px 10px;border-radius:4px;text-decoration:none;margin-right:6px;background:#2b2b2b;display:inline-block}
a.btn:hover{background:#e50914;border-color:#e50914}
a.btn-rand{background:#e50914;border-color:#e50914;color:#fff;font-weight:bold}
button.k{padding:6px 10px;border-radius:4px;border:1px solid #555;background:#2b2b2b;color:#fff;margin-left:4px;cursor:pointer}
button.k:hover{background:#444}
input#search{width:60%;padding:8px;border-radius:4px;border:1px solid #555;background:#0d0d0d;color:#fff}
</style>
</head>
<body>
<h3 style="margin-top:0">{{ group|capitalize }} Channels</h3>
<a class="btn" href="/">← Home</a>
<a class="btn btn-rand" href="/random/{{ group }}">0: 🎲 Random</a>
<button class="k" onclick="window.location.href='/random/{{ group }}'">0: 🎲</button>

<div style="margin-top:10px;">
  <input id="search" placeholder="Type or press / to search..." >
  <button class="k" onclick="doSearch()">🔍</button>
  <button class="k" onclick="clearSearch()">✖</button>
</div>

<div id="channelList" style="margin-top:12px;">
{% for ch in channels %}
<div class="card" data-url="{{ ch.url }}" data-title="{{ ch.title }}">
  <div style="font-size:18px;width:40px;text-align:center;color:#b3b3b3">{{ loop.index }}.</div>

  <img src="{{ ch.logo or fallback }}" onerror="this.src='{{ fallback }}'">

  <div style="flex:1">
    <strong>{{ ch.title }}</strong>
    <div style="margin-top:6px">
      <a class="btn" href="/watch/{{ group }}/{{ loop.index0 }}" target="_blank">▶️</a>
      <a class="btn" href="/watch-240p/{{ group }}/{{ loop.index0 }}" target="_blank">📉 240p</a>
      <button class="k" style="color:#f5c518;border-color:#f5c518" onclick='addFav("{{ ch.title|replace('"','&#34;') }}","{{ ch.url }}","{{ ch.logo }}")'>⭐</button>
    </div>
  </div>
</div>
{% endfor %}
</div>

<script>
document.addEventListener("keydown", function(e){
  const active = document.activeElement;
  const isTyping = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
  if(e.key === "Escape"){
    if(isTyping){ active.blur(); }
    return;
  }
  if(isTyping){
    return;
  }
  if(e.key === "0"){
    e.preventDefault();
    window.location.href = "/random/{{ group }}";
  } else if(e.key === "/"){
    e.preventDefault();
    const s = document.getElementById("search");
    if(s){ s.focus(); s.select(); }
  }
});

function updateSearch(ch){
  const inp = document.getElementById('search');
  inp.value = inp.value + ch;
}

function clearSearch(){
  document.getElementById('search').value = '';
}

function doSearch(){
  const q = document.getElementById('search').value.trim();
  if(!q) {
    alert("Type something to search");
    return;
  }
  window.location = '/search?q=' + encodeURIComponent(q);
}

function addFav(title, url, logo){
  let f = JSON.parse(localStorage.getItem('favs') || '[]');
  if (!f.find(x => x.url === url)) {
    f.push({title:title, url:url, logo:logo});
    localStorage.setItem('favs', JSON.stringify(f));
    alert('Added to favourites');
  } else {
    alert('Already in favourites');
  }
}
</script>
</body>
</html>
"""

SEARCH_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Search results — IPTVFLIX</title>
<style>
body{background:#141414;color:#fff;font-family:Arial;padding:12px;margin:0}
a:focus,button:focus,input:focus{outline:3px solid #fff;outline-offset:2px}
.card{display:flex;align-items:center;gap:10px;border:1px solid #333;border-radius:6px;padding:8px;margin:8px 0;background:#1f1f1f}
.card img{width:42px;height:42px;background:#2a2a2a;border-radius:6px}
a.btn{border:1px solid #555;color:#fff;padding:6px 10px;border-radius:4px;text-decoration:none;margin-right:6px;background:#2b2b2b;display:inline-block}
a.btn:hover{background:#e50914;border-color:#e50914}
button.k{padding:6px 10px;border-radius:4px;border:1px solid #555;background:#2b2b2b;color:#fff;margin-left:4px;cursor:pointer}
input#q{width:70%;padding:8px;border-radius:4px;border:1px solid #555;background:#0d0d0d;color:#fff}
</style>
</head>
<body>
<h3 style="margin-top:0">Search results for: "<span id="term">{{ query }}</span>"</h3>
<a class="btn" href="/">← Home</a>
<button class="k" style="background:#e50914;border-color:#e50914" onclick="window.location.href='/random'">0: 🎲</button>

<div style="margin-top:10px;">
  <input id="q" value="{{ query }}" placeholder="Search..." >
  <button class="k" onclick="goSearch()">🔍</button>
  <button class="k" onclick="clearBox()">✖</button>
</div>

<div id="results" style="margin-top:12px;">
{% if results %}
  {% for r in results %}
    <div class="card">
      <img src="{{ r.logo or fallback }}" onerror="this.src='{{ fallback }}'">
      <div style="flex:1">
        <strong>{{ r.title }}</strong>
        <div style="margin-top:6px">
          <a class="btn" href="/watch/all/{{ r.index }}" target="_blank">▶ Watch</a>
          <button class="k" style="color:#f5c518;border-color:#f5c518" onclick='addFav("{{ r.title|replace('"','&#34;') }}","{{ r.url }}","{{ r.logo }}")'>⭐</button>
        </div>
      </div>
    </div>
  {% endfor %}
{% else %}
  <div style="padding:16px;border:1px solid #333;background:#1f1f1f;border-radius:6px">No results found.</div>
{% endif %}
</div>

<script>
document.addEventListener("keydown", function(e){
  const active = document.activeElement;
  const isTyping = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
  if(e.key === "Escape"){
    if(isTyping){ active.blur(); }
    return;
  }
  if(isTyping){
    return;
  }
  if(e.key === "0"){
    e.preventDefault();
    window.location.href = "/random";
  } else if(e.key === "/"){
    e.preventDefault();
    const box = document.getElementById("q");
    if(box){ box.focus(); box.select(); }
  }
});

function goSearch(){
  const q = document.getElementById('q').value.trim();
  if(!q){ alert("Type something"); return; }
  window.location = '/search?q=' + encodeURIComponent(q);
}
function clearBox(){ document.getElementById('q').value = ''; }

function addFav(title, url, logo){
  let f = JSON.parse(localStorage.getItem('favs') || '[]');
  if (!f.find(x => x.url === url)) {
    f.push({title:title, url:url, logo:logo});
    localStorage.setItem('favs', JSON.stringify(f));
    alert('Added to favourites');
  } else {
    alert('Already in favourites');
  }
}

document.getElementById('q').addEventListener('keydown', function(e){
  if(e.key === 'Enter'){ goSearch(); }
});
</script>
</body>
</html>
"""

WATCH_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ channel.title }} — IPTVFLIX</title>
<style>
body{
    background:#141414;
    color:#fff;
    margin:0;
    font-family:Arial;
    padding:10px;
    text-align:center;
}
a:focus,button:focus,input:focus,video:focus{outline:3px solid #fff;outline-offset:2px}
video{
    width:100%;
    height:auto;
    max-height:85vh;
    border:2px solid #333;
    border-radius:6px;
    background:#000;
    margin-top:10px;
}
.btn{
    display:inline-block;
    padding:8px 14px;
    border:1px solid #555;
    color:#fff;
    border-radius:4px;
    text-decoration:none;
    cursor:pointer;
    margin:6px;
    background:#2b2b2b;
}
.btn:hover{
    background:#e50914;
    border-color:#e50914;
}
#urlBox{
    width:90%;
    padding:8px;
    font-size:14px;
    border-radius:4px;
    border:1px solid #555;
    background:#0d0d0d;
    color:#fff;
    margin-top:12px;
}
.copy-btn{
    padding:8px 14px;
    border:1px solid #555;
    border-radius:4px;
    color:#fff;
    background:#2b2b2b;
    margin-left:6px;
    cursor:pointer;
}
.copy-btn:hover{
    background:#444;
}
</style>
</head>
<body>

<h3 style="margin-top:4px">{{ channel.title }}</h3>

<!-- Buttons -->
<div style="margin-top:5px;">
  <a class="btn" href="/">🏠 Home</a>
  <button class="btn" onclick="reloadVideo()">🔄 Reload</button>
  <button class="btn" style="background:#e50914;border-color:#e50914" onclick="window.location.href='{{ random_url or '/random' }}'">0: 🎲 Random</button>
  <button class="btn" style="border-color:#f5c518;color:#f5c518;" onclick="addFavWatch()">⭐ Favourite</button>
</div>

<!-- Copy URL box -->
<div style="margin-top:15px;">
  <input id="urlBox" value="{{ channel.url }}" readonly>
  <button class="copy-btn" onclick="copyURL()">📋 Copy</button>
</div>

<!-- Video Player -->
<video id="vid" controls autoplay playsinline>
  <source src="{{ channel.url }}" type="{{ mime_type }}">
</video>

<script>
document.addEventListener("keydown", function(e){
  const active = document.activeElement;
  const isTyping = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
  if(e.key === "Escape"){
    if(isTyping){ active.blur(); }
    return;
  }
  if(isTyping){
    return;
  }
  if(e.key === "0"){
    e.preventDefault();
    window.location.href = "{{ random_url or '/random' }}";
  }
});

function reloadVideo(){
    const v = document.getElementById("vid");
    v.src = v.src;
    v.play();
}

function addFavWatch(){
    let f = JSON.parse(localStorage.getItem('favs') || '[]');
    const t = "{{ channel.title }}";
    const u = "{{ channel.url }}";
    const l = "{{ channel.logo }}";

    if (!f.find(x => x.url === u)) {
        f.push({title:t, url:u, logo:l});
        localStorage.setItem('favs', JSON.stringify(f));
        alert("Added to favourites");
    } else {
        alert("Already in favourites");
    }
}

function copyURL(){
    const box = document.getElementById("urlBox");
    box.select();
    box.setSelectionRange(0, 99999);
    navigator.clipboard.writeText(box.value);
    alert("M3U8 URL copied!");
}
</script>

</body>
</html>"""

FAV_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Favourites — IPTVFLIX</title>
<style>
body{background:#141414;color:#fff;font-family:Arial;padding:12px;margin:0}
a:focus,button:focus,input:focus{outline:3px solid #fff;outline-offset:2px}
.card{display:flex;align-items:center;gap:10px;border:1px solid #f5c518;border-radius:6px;padding:8px;margin:8px 0;background:#1f1f1f}
.card img{width:42px;height:42px;background:#2a2a2a;border-radius:6px}
a.btn{border:1px solid #f5c518;color:#f5c518;padding:6px 10px;border-radius:4px;text-decoration:none;margin-right:6px;background:#2b2b2b;display:inline-block}
a.btn:hover{background:#f5c518;color:#000}
button.k{padding:6px 10px;border-radius:4px;border:1px solid #555;background:#2b2b2b;color:#fff;margin-left:4px;cursor:pointer}
</style>
</head>
<body>
<h2 style="margin-top:0">⭐ Favourites</h2>
<a class="btn" href="/">← Home</a>
<button class="k" style="background:#e50914;border-color:#e50914" onclick="window.location.href='/random'">0: 🎲</button>

<div id="favList" style="margin-top:12px;"></div>

<script>
document.addEventListener("keydown", function(e){
  const active = document.activeElement;
  const isTyping = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
  if(e.key === "Escape"){
    if(isTyping){ active.blur(); }
    return;
  }
  if(isTyping){
    return;
  }
  if(e.key === "0"){
    e.preventDefault();
    window.location.href = "/random";
  }
});

function loadFavs(){
  let f = JSON.parse(localStorage.getItem('favs') || '[]');
  let html = "";
  f.forEach((c,i)=>{
    html += `
    <div class="card">
      <img src="${c.logo||''}" onerror="this.src='${'""" + LOGO_FALLBACK + """'}'">
      
      <button onclick="delFav(${i})" 
              style="background:#2b2b2b;color:#ff4d4d;border:1px solid #ff4d4d;
                     border-radius:4px;padding:4px 10px;font-size:20px;
                     cursor:pointer;">
        ×
      </button>

      <div style="flex:1">
        <strong>${c.title}</strong>
        <div style="margin-top:6px">
          <a class="btn"
   href="/watch-direct?title=${encodeURIComponent(c.title)}&url=${encodeURIComponent(c.url)}&logo=${encodeURIComponent(c.logo)}"
   target="_blank">▶ Watch</a>

<a class="btn"
   href="/watch-240p-direct?u=${encodeURIComponent(c.url)}&title=${encodeURIComponent(c.title)}&logo=${encodeURIComponent(c.logo)}"
   target="_blank">📉 240p</a>
        </div>
      </div>
    </div>`;
  });
  document.getElementById('favList').innerHTML = html;
}

function delFav(index){
  let f = JSON.parse(localStorage.getItem('favs') || '[]');
  f.splice(index, 1);
  localStorage.setItem('favs', JSON.stringify(f));
  loadFavs();
}
loadFavs();
</script>
</body>
</html>
"""

# ============================================================
# ROUTES
# ============================================================

@app.route("/")
def home():
    return render_template_string(HOME_HTML, playlists=PLAYLISTS, shelves=SHELF_GROUPS)

@app.route("/list/<group>")
def list_group(group):
    if group not in PLAYLISTS:
        abort(404)
    channels = get_channels(group)
    return render_template_string(LIST_HTML, group=group, channels=channels, fallback=LOGO_FALLBACK)

@app.route("/favourites")
def favourites():
    return render_template_string(FAV_HTML)

@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return render_template_string(SEARCH_HTML, query="", results=[], fallback=LOGO_FALLBACK)

    ql = q.lower()
    all_channels = get_channels("all")
    results = []
    for idx, ch in enumerate(all_channels):
        title = (ch.get("title") or "").lower()
        group = (ch.get("group") or "").lower()
        if ql in title or ql in group or ql in (ch.get("url") or "").lower():
            results.append({
                "index": idx,
                "title": ch.get("title"),
                "url": ch.get("url"),
                "logo": ch.get("logo"),
            })
    return render_template_string(SEARCH_HTML, query=q, results=results, fallback=LOGO_FALLBACK)

@app.route("/random")
def random_global():
    channels = get_channels("all")
    if not channels:
        abort(404)
    ch = random.choice(channels)
    url = ch["url"]
    mime = "application/vnd.apple.mpegurl" if ".m3u8" in url else "video/mp4"
    return render_template_string(WATCH_HTML, channel=ch, mime_type=mime, random_url="/random")

@app.route("/random/<group>")
def random_category(group):
    if group not in PLAYLISTS:
        abort(404)
    channels = get_channels(group)
    if not channels:
        abort(404)
    ch = random.choice(channels)
    url = ch["url"]
    mime = "application/vnd.apple.mpegurl" if ".m3u8" in url else "video/mp4"
    return render_template_string(WATCH_HTML, channel=ch, mime_type=mime, random_url=f"/random/{group}")

@app.route("/watch/<group>/<int:idx>")
def watch_channel(group, idx):
    if group not in PLAYLISTS:
        abort(404)
    channels = get_channels(group)
    if idx < 0 or idx >= len(channels):
        abort(404)
    ch = channels[idx]
    url = ch["url"]
    mime = "application/vnd.apple.mpegurl" if ".m3u8" in url else "video/mp4"
    return render_template_string(WATCH_HTML, channel=ch, mime_type=mime, random_url=f"/random/{group}")

@app.route("/watch/fav/<int:index>")
def watch_fav(index):
    return "Favourites are stored in browser localStorage. Open from /favourites.", 400

@app.route("/play-240p-direct")
def play_240p_direct():
    u = request.args.get("u")
    if not u:
        abort(404)

    headers = {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "no-cache"
    }

    return Response(
        stream_with_context(proxy_video_240p(u)),
        mimetype="video/mp2t",
        headers=headers
    )

@app.route("/watch-direct")
def watch_direct():
    title = request.args.get("title", "Channel")
    url = request.args.get("url")
    logo = request.args.get("logo", "")

    if not url:
        return "Invalid URL", 400

    mime = "application/vnd.apple.mpegurl" if ".m3u8" in url else "video/mp4"

    channel = {
        "title": title,
        "url": url,
        "logo": logo
    }

    return render_template_string(WATCH_HTML, channel=channel, mime_type=mime, random_url="/random")

# ============================================================
# 240p Low-data video proxy
# ============================================================
def proxy_video_240p(source_url: str):
    cmd = [
        "ffmpeg", "-loglevel", "error",

        "-reconnect", "1",
        "-reconnect_streamed", "1",
        "-reconnect_delay_max", "5",

        "-i", source_url,

        "-vf", "scale=-2:240,fps=12",

        "-c:v", "libx264",
        "-profile:v", "baseline",
        "-level", "3.0",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-pix_fmt", "yuv420p",

        "-b:v", "45k",
        "-maxrate", "50k",
        "-bufsize", "90k",

        "-g", "24",
        "-keyint_min", "24",
        "-sc_threshold", "0",

        "-c:a", "aac",
        "-ac", "1",
        "-ar", "22050",
        "-b:a", "16k",

        "-f", "mpegts",
        "pipe:1"
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0
    )

    try:
        while True:
            data = proc.stdout.read(64 * 1024)
            if not data:
                break
            yield data
    finally:
        try:
            proc.terminate()
            time.sleep(0.5)
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass

@app.route("/play-240p/<group>/<int:idx>")
def play_240p(group, idx):
    if group not in PLAYLISTS:
        abort(404)

    channels = get_channels(group)
    if idx < 0 or idx >= len(channels):
        abort(404)

    ch = channels[idx]

    headers = {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "no-cache"
    }

    return Response(
        stream_with_context(proxy_video_240p(ch["url"])),
        mimetype="video/mp2t",
        headers=headers
    )

@app.route("/watch-240p/<group>/<int:idx>")
def watch_240p(group, idx):
    if group not in PLAYLISTS:
        abort(404)

    channels = get_channels(group)
    if idx < 0 or idx >= len(channels):
        abort(404)

    ch = channels[idx]

    channel = {
        "title": ch["title"] + " (240p)",
        "url": f"/play-240p/{group}/{idx}",
        "logo": ch.get("logo", "")
    }

    return render_template_string(
        WATCH_HTML,
        channel=channel,
        mime_type="video/mp2t",
        random_url=f"/random/{group}"
    )

@app.route("/watch-240p-direct")
def watch_240p_direct():
    u = request.args.get("u")
    title = request.args.get("title", "Channel")
    logo = request.args.get("logo", "")

    if not u:
        abort(404)

    channel = {
        "title": title + " (240p)",
        "url": f"/play-240p-direct?u={quote(u, safe='')}",
        "logo": logo
    }

    return render_template_string(
        WATCH_HTML,
        channel=channel,
        mime_type="video/mp2t",
        random_url="/random"
    )

# ============================================================
# Entry
# ============================================================
if __name__ == "__main__":
    print("Running IPTV Restream on http://0.0.0.0:8000")
    app.run(host="0.0.0.0", port=8000, debug=False, threaded=True)
