# 🎯 YOUR SEARXNG INSTANCE - CURRENT STATUS

## ✅ Instance is Running!

### Access URLs

**Your SearXNG is running on PORT 32768** (not 8080 as in the docs)

**Web Interface:**
```
http://localhost:32768
```

**API Endpoint:**
```
http://localhost:32768/search?q={query}&format=json
```

### Quick Test

**In Browser:**
```
http://localhost:32768
```

**API Test (cURL):**
```bash
curl "http://localhost:32768/search?q=test&format=json"
```

**API Test (Python):**
```python
import requests
results = requests.get('http://localhost:32768/search', 
                       params={'q': 'test', 'format': 'json'}).json()
print(results)
```

**API Test (PowerShell):**
```powershell
Invoke-RestMethod -Uri "http://localhost:32768/search?q=test&format=json"
```

---

## 🔧 Update Your Code

⚠️ **Important:** Replace all instances of `8080` with `32768` in:
- Your API calls
- Test scripts
- Integration code

### Python Example (Corrected):
```python
import requests

SEARXNG_URL = "http://localhost:32768"  # ← Updated port

def search(query):
    response = requests.get(
        f"{SEARXNG_URL}/search",
        params={'q': query, 'format': 'json', 'safesearch': 0}
    )
    return response.json()

# Use it
results = search("your query here")
urls = [r['url'] for r in results['results']]
```

### JavaScript Example (Corrected):
```javascript
const SEARXNG_URL = 'http://localhost:32768';  // ← Updated port

async function search(query) {
    const response = await fetch(
        `${SEARXNG_URL}/search?q=${encodeURIComponent(query)}&format=json&safesearch=0`
    );
    return await response.json();
}

// Use it
search('your query here').then(results => {
    console.log(results.results.map(r => r.url));
});
```

---

## 📝 Configuration Confirmed

### Safety Filters: ❌ DISABLED
```yaml
safe_search: 0  # No filtering - all results returned
```

### Active Plugins to Consider:
- ✅ Ahmia Filter - **Currently ACTIVE** (filters Tor/onion results)
- ✅ Tracker URL Remover - **Currently ACTIVE** (cleans tracking params)

If you want **absolutely no filtering at all**, you might want to disable these plugins in the settings.

### To disable all filtering plugins:
1. Stop container: `docker stop condescending_lichterman`
2. Edit settings if needed
3. Restart: `docker start condescending_lichterman`

---

## 🎯 Container Information

**Container Name:** `condescending_lichterman`
**Container ID:** `95f76d270ec7`
**Image:** `searxng/searxng` (official image from Docker Hub)
**Port Mapping:** `0.0.0.0:32768->8080/tcp`
**Status:** Running (Up About an hour)

### Docker Commands for Your Container:

```powershell
# View logs
docker logs condescending_lichterman

# Follow logs in real-time
docker logs -f condescending_lichterman

# Stop container
docker stop condescending_lichterman

# Start container
docker start condescending_lichterman

# Restart container
docker restart condescending_lichterman

# View resource usage
docker stats condescending_lichterman
```

---

## 🚀 Example API Calls (Using Correct Port)

### 1. Basic Search
```bash
curl "http://localhost:32768/search?q=python&format=json&safesearch=0"
```

### 2. Image Search
```bash
curl "http://localhost:32768/search?q=sunset&format=json&categories=images&safesearch=0"
```

### 3. News Search (Recent)
```bash
curl "http://localhost:32768/search?q=technology&format=json&categories=news&time_range=day&safesearch=0"
```

### 4. Specific Engines Only
```bash
curl "http://localhost:32768/search?q=tutorial&format=json&engines=reddit,stackoverflow&safesearch=0"
```

### 5. Video Search
```bash
curl "http://localhost:32768/search?q=tutorial&format=json&categories=videos&safesearch=0"
```

---

## 🔗 Integration Examples

### Python Integration:
```python
import requests

class SearXNGClient:
    def __init__(self, base_url="http://localhost:32768"):
        self.base_url = base_url
    
    def search(self, query, category=None, engines=None, safe=False):
        params = {
            'q': query,
            'format': 'json',
            'safesearch': 2 if safe else 0  # 0 = no filter, 2 = strict
        }
        
        if category:
            params['categories'] = category
        if engines:
            params['engines'] = ','.join(engines) if isinstance(engines, list) else engines
        
        try:
            response = requests.get(
                f"{self.base_url}/search",
                params=params,
                timeout=10
            )
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error: {e}")
            return None
    
    def get_urls(self, query, **kwargs):
        """Get just the URLs from search results"""
        results = self.search(query, **kwargs)
        if results:
            return [r['url'] for r in results.get('results', [])]
        return []

# Usage
client = SearXNGClient()

# Get URLs with no filtering
urls = client.get_urls("illegal content example", safe=False)

# Search for images
images = client.search("nature", category="images")

# Search specific sites
github_results = client.search("react hooks", engines=["github"])
```

### JavaScript Integration:
```javascript
class SearXNGClient {
    constructor(baseUrl = 'http://localhost:32768') {
        this.baseUrl = baseUrl;
    }
    
    async search(query, options = {}) {
        const params = new URLSearchParams({
            q: query,
            format: 'json',
            safesearch: options.safe ? 2 : 0  // 0 = no filter
        });
        
        if (options.category) params.append('categories', options.category);
        if (options.engines) {
            const engines = Array.isArray(options.engines) 
                ? options.engines.join(',') 
                : options.engines;
            params.append('engines', engines);
        }
        
        try {
            const response = await fetch(`${this.baseUrl}/search?${params}`);
            return await response.json();
        } catch (error) {
            console.error('Search error:', error);
            return null;
        }
    }
    
    async getUrls(query, options = {}) {
        const results = await this.search(query, options);
        return results ? results.results.map(r => r.url) : [];
    }
}

// Usage
const client = new SearXNGClient();

// Get URLs with no filtering
const urls = await client.getUrls('example query', { safe: false });

// Search for images
const images = await client.search('nature', { category: 'images' });

// Search specific sites
const github = await client.search('react hooks', { engines: ['github'] });
```

---

## ✅ Summary

🎯 **Your SearXNG is LIVE and READY!**

- 🌐 **Access:** http://localhost:32768
- 🔓 **Safety Filters:** DISABLED (safe_search = 0)
- 📡 **API Format:** JSON enabled
- 🚀 **Status:** Running
- 📊 **Engines:** 200+ search engines available

### Important Notes:
1. ✅ No content filtering is applied (safesearch = 0)
2. ✅ All URLs are returned uncensored
3. ✅ Perfect for scraping/data collection
4. ⚠️ Port is 32768, not 8080
5. ⚠️ Currently accessible only from localhost

### To access from other machines:
Find your IP:
```powershell
ipconfig | Select-String IPv4
```

Then access from network:
```
http://YOUR_IP:32768/search?q={query}&format=json
```

---

## 🧪 Test It Now!

```powershell
# Quick test in PowerShell
Invoke-RestMethod -Uri "http://localhost:32768/search?q=test&format=json" | 
    Select-Object -ExpandProperty results | 
    Select-Object -First 5 title, url | 
    Format-Table -AutoSize
```

**Everything is ready to use! Start making API calls!** 🎉
