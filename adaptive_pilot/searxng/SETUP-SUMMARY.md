# SearXNG Setup Summary

## ✅ Your Configuration

### Safety Filters: **DISABLED**
```yaml
search:
  safe_search: 0  # 0 = No filtering (all content types returned)
```

Your SearXNG instance will return **ALL results without any content filtering**, including:
- Adult/explicit content
- Controversial topics
- Any content type that search engines return
- No censorship applied

### API Access: **ENABLED**
```yaml
search:
  formats:
    - html
    - json  # ✅ JSON API enabled for programmatic access
```

### Current Access Point
```
http://localhost:8080
```

### API Endpoint
```
http://localhost:8080/search?q={query}&format=json
```

---

## 📚 Documentation Files Created

| File | Description |
|------|-------------|
| `SEARXNG-API-GUIDE.md` | **Complete API documentation** with detailed examples in Python, JavaScript, cURL, and PowerShell |
| `API-QUICK-REFERENCE.md` | **Quick reference card** for common API calls and parameters |
| `test_searxng_api.py` | **Python test script** to verify your setup and demonstrate usage |
| `test_searxng_api.js` | **Node.js test script** to verify your setup and demonstrate usage |

---

## 🚀 Quick Start

### Test Your Setup

**Python:**
```bash
python test_searxng_api.py
```

**Node.js:**
```bash
node test_searxng_api.js
```

**cURL:**
```bash
curl "http://localhost:8080/search?q=test&format=json"
```

### Basic API Call

**Python:**
```python
import requests

results = requests.get(
    'http://localhost:8080/search',
    params={'q': 'your query', 'format': 'json'}
).json()

# Get URLs
urls = [r['url'] for r in results['results']]
```

**JavaScript:**
```javascript
fetch('http://localhost:8080/search?q=your+query&format=json')
  .then(r => r.json())
  .then(data => {
    const urls = data.results.map(r => r.url);
    console.log(urls);
  });
```

---

## 🔧 API Parameters

### Required
- `q` - Search query (required)
- `format=json` - Get JSON response (required for API)

### Optional
- `categories` - Filter by category (`general`, `images`, `videos`, `news`, `music`, `it`, `files`)
- `engines` - Specific engines (`google`, `bing`, `reddit`, `stackoverflow`, `github`)
- `language` - Search language (`en`, `auto`, etc.)
- `time_range` - Time filter (`day`, `week`, `month`, `year`)
- `pageno` - Page number (default: 1)
- `safesearch` - Override safe search (`0` = none, `1` = moderate, `2` = strict)

---

## 📊 Response Structure

```json
{
  "query": "your search term",
  "number_of_results": 150,
  "results": [
    {
      "url": "https://example.com",
      "title": "Page Title",
      "content": "Description...",
      "engine": "google",
      "score": 1.0,
      "category": "general"
    }
  ],
  "suggestions": ["related", "search", "terms"],
  "infoboxes": [],
  "answers": []
}
```

---

## 💡 Common Use Cases

### 1. Get Search Results
```python
import requests

def get_urls(query):
    r = requests.get('http://localhost:8080/search', 
                     params={'q': query, 'format': 'json'})
    return [result['url'] for result in r.json()['results']]

urls = get_urls("python tutorials")
```

### 2. Search for Images
```python
def search_images(query):
    r = requests.get('http://localhost:8080/search',
                     params={'q': query, 'format': 'json', 
                            'categories': 'images'})
    return r.json()['results']

images = search_images("sunset")
```

### 3. Get Latest News
```python
def get_news(topic):
    r = requests.get('http://localhost:8080/search',
                     params={'q': topic, 'format': 'json',
                            'categories': 'news', 'time_range': 'day'})
    return r.json()['results']

news = get_news("technology")
```

### 4. Search Specific Sites
```python
def search_github(query):
    r = requests.get('http://localhost:8080/search',
                     params={'q': query, 'format': 'json',
                            'engines': 'github'})
    return r.json()['results']

repos = search_github("machine learning")
```

---

## 🌐 Access from Different Projects

### Same Machine (Localhost)
```
http://localhost:8080/search?q={query}&format=json
```

### Different Machine (Network Access)

**1. Find your IP address:**
```powershell
ipconfig | Select-String IPv4
```

**2. Make sure Docker container exposes port:**
```powershell
docker ps
# Should show: 0.0.0.0:8080->8080/tcp
```

**3. Access from other machines:**
```
http://YOUR_IP_ADDRESS:8080/search?q={query}&format=json
```

---

## 🔒 Security Considerations

### Current Setup
- ✅ Running on localhost (secure by default)
- ✅ No authentication required
- ✅ No rate limiting (currently disabled)
- ✅ CORS headers configured

### For Production Use
If you plan to expose this to the internet:

1. **Enable rate limiting** in `settings.yml`:
   ```yaml
   server:
     limiter: true
   ```

2. **Add authentication** (reverse proxy with auth)

3. **Use HTTPS** (reverse proxy with SSL)

4. **Firewall rules** to restrict access

---

## 🛠️ Docker Commands

### Check Status
```powershell
docker ps | Select-String searxng
```

### Start Container
```powershell
docker start searxng
```

### Stop Container
```powershell
docker stop searxng
```

### View Logs
```powershell
docker logs searxng
docker logs -f searxng  # Follow logs
```

### Restart Container
```powershell
docker restart searxng
```

### Remove Container
```powershell
docker stop searxng
docker rm searxng
```

---

## 🐛 Troubleshooting

### Problem: Connection Refused
**Solution:**
```powershell
# Check if container is running
docker ps

# Start if not running
docker start searxng
```

### Problem: No Results
**Solution:**
- Try different search engines: `&engines=google,bing,duckduckgo`
- Check if query is valid
- Some engines might be temporarily down

### Problem: Timeout
**Solution:**
- Increase timeout in your code
- Try fewer engines
- Some engines are slower than others

### Problem: Can't Access from Another Machine
**Solution:**
```powershell
# Recreate container with proper port binding
docker stop searxng
docker rm searxng
docker run -d -p 8080:8080 --name searxng localhost/searxng/searxng:latest
```

---

## 📖 Available Search Engines

Your instance has 200+ search engines configured. Popular ones include:

**General Search:**
- google, bing, duckduckgo, brave, qwant, startpage

**Images:**
- google images, bing images, flickr, unsplash, pinterest

**Videos:**
- youtube, vimeo, dailymotion, peertube

**News:**
- google news, bing news, reuters, bbc

**Code/Tech:**
- github, stackoverflow, gitlab, npm, pypi

**Academic:**
- google scholar, arxiv, pubmed, semantic scholar

**Social:**
- reddit, twitter, mastodon, lemmy

See full list at: http://localhost:8080/preferences

---

## ✨ Summary

✅ **No Safety Filters** - All content types returned  
✅ **JSON API Enabled** - Ready for programmatic access  
✅ **Running on Port 8080** - http://localhost:8080  
✅ **200+ Search Engines** - Aggregated results  
✅ **Well Documented** - Complete guides provided  
✅ **Test Scripts Ready** - Python and JavaScript examples  

**Your SearXNG instance is ready to use!**

### Next Steps
1. Run test script: `python test_searxng_api.py`
2. Read API guide: Open `SEARXNG-API-GUIDE.md`
3. Start integrating into your project!

---

## 📞 Need Help?

- **Settings File:** `searx/settings.yml`
- **Official Docs:** https://docs.searxng.org/
- **API Documentation:** `SEARXNG-API-GUIDE.md`
- **Quick Reference:** `API-QUICK-REFERENCE.md`
