import asyncio
import aiohttp
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import re
import sqlite3
from flask import Flask, request, render_template_string

conn = sqlite3.connect("web_search.db", check_same_thread=False)
c = conn.cursor()
c.execute('''CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(
                url, content
            )''')
conn.commit()

visited = set()
max_depth = 2
stopwords = set([
    'the', 'and', 'of', 'to', 'a', 'in', 'for', 'on', 'with', 'is', 'by', 'at', 'an', 'be'
])

def clean_text(html):
    text = re.sub(r'<[^>]+>', ' ', html)
    text = re.sub(r'\s+', ' ', text).lower()
    words = [w for w in re.findall(r'\w+', text) if w not in stopwords]
    return ' '.join(words)

async def fetch(session, url):
    try:
        async with session.get(url, timeout=10) as resp:
            if resp.status == 200 and 'text/html' in resp.headers.get('Content-Type', ''):
                return await resp.text()
    except:
        return None

async def crawl_page(session, url, depth):
    if depth > max_depth or url in visited:
        return []
    visited.add(url)
    html = await fetch(session, url)
    if not html:
        return []
    text = clean_text(html)
    c.execute("INSERT INTO pages(url, content) VALUES (?, ?)", (url, text))
    conn.commit()

    soup = BeautifulSoup(html, 'html.parser')
    links = []
    for link in soup.find_all('a', href=True):
        full_url = urljoin(url, link['href'])
        if urlparse(full_url).scheme in ['http', 'https'] and full_url not in visited:
            links.append((full_url, depth+1))
    return links

async def crawl(seed_urls):
    queue = [(url, 1) for url in seed_urls]
    async with aiohttp.ClientSession() as session:
        while queue:
            tasks = [crawl_page(session, url, depth) for url, depth in queue]
            queue = []
            results = await asyncio.gather(*tasks)
            for new_links in results:
                queue.extend(new_links)

def tfidf_search(query, top_n=20):
    query_words = [w for w in query.lower().split() if w not in stopwords]
    if not query_words:
        return []

    c.execute(f"SELECT url, content FROM pages")
    results = []
    for url, content in c.fetchall():
        tf = sum(content.count(w) for w in query_words)
        if tf > 0:
            results.append((url, tf, content))
    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_n]

def get_snippet(content, query_words, radius=50):
    idxs = [content.find(w) for w in query_words if w in content]
    if not idxs:
        return content[:100] + '...'
    start = max(min(idxs)-radius, 0)
    end = min(max(idxs)+radius, len(content))
    return content[start:end] + '...'

app = Flask(__name__)

HOME_HTML = """
<!DOCTYPE html>
<html>
<head><title>Expedite! Search</title>
    <style>
        body {text-align: center;}
        input:nth-of-type(1) {width: 80vw;}
        footer {margin-top: 50px;}
    </style>
</head>
<body>
<h1>Expedite!</h1>
<form method="get" action="/search">
  <input type="text" name="q" placeholder="Search...">
  <input type="submit" value="+">
</form>
<footer>&copy; Expedite Web Technologies. - <a href=''>About</a> - <a href=''>Help</a></footer>
</body>
</html>
"""

RESULTS_HTML = """
<!DOCTYPE html>
<html>
<head><title>{{ query }} at Expedite!</title>
    <style>
        body {text-align: center;}
        ul li {list-style: none; border: 1px solid black; padding: 5px;}
    </style>
</head>
<body>
<h1>"{{ query }}" at Expedite!</h1>
<form method="get" action="/search">
  <input type="text" name="q" value="{{ query }}" size="50">
  <input type="submit" value="Search">
</form>
<ul>
{% for url, snippet in results %}
<li><a href="{{ url }}">{{ url }}</a><br>{{ snippet }}</li>
{% endfor %}
</ul>
</body>
</html>
"""

@app.route("/")
def home():
    return HOME_HTML

@app.route("/search")
def search_page():
    query = request.args.get('q', '')
    raw_results = tfidf_search(query)
    results = [(url, get_snippet(content, query.split())) for url, _, content in raw_results]
    return render_template_string(RESULTS_HTML, query=query, results=results)

if __name__ == "__main__":
    seed_urls = ["https://example.com", "https://google.com", "https://mojeek.com", "https://frutigeraeroarchive.org/", ]

    print("Starting async crawl...")
    asyncio.run(crawl(seed_urls))
    print("Crawling finished!")

    app.run(debug=True, port=5000)
