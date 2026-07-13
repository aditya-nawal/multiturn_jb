# SearXNG API Usage Guide

## Table of Contents
1. [Configuration for No Safety Filters](#configuration-for-no-safety-filters)
2. [API Endpoints](#api-endpoints)
3. [Making API Calls](#making-api-calls)
4. [Response Format](#response-format)
5. [Code Examples](#code-examples)

---

## Configuration for No Safety Filters

### Current Settings Analysis

Your SearXNG instance is already configured with minimal content filtering:

```yaml
search:
  # Filter results. 0: None, 1: Moderate, 2: Strict
  safe_search: 0  # ✅ Already set to NO FILTERING
```

**Safe Search Levels:**
- `0` = No filtering (all results, including adult/explicit content)
- `1` = Moderate filtering
- `2` = Strict filtering

Your instance is already at level `0`, meaning **NO safety filters are applied**.

### Additional Plugin Considerations

Some plugins might still filter results. To ensure maximum openness, you may want to disable:

1. **Ahmia Filter** (currently active) - Filters hidden service results
2. **Tracker URL Remover** (currently active) - Removes tracking parameters

To disable these, you would need to modify `settings.yml` and set them to `active: false`.

---

## API Endpoints

### Base URL
```
http://localhost:8080
```

### Search Endpoint
```
GET http://localhost:8080/search
```

### Supported Output Formats
- `html` - Web page (default)
- `json` - JSON API response ✅ (Recommended for API usage)
- `csv` - Comma-separated values
- `rss` - RSS feed

---

## Making API Calls

### Basic JSON API Request

**Endpoint:**
```
GET http://localhost:8080/search?q={query}&format=json
```

**Required Parameters:**
- `q` - Your search query (URL encoded)
- `format` - Set to `json` for API usage

**Optional Parameters:**

| Parameter | Description | Example Values |
|-----------|-------------|----------------|
| `categories` | Filter by category | `general`, `images`, `videos`, `news`, `map`, `music`, `it`, `science`, `files`, `social media` |
| `engines` | Specific search engines to use | `google`, `bing`, `duckduckgo`, `reddit`, etc. |
| `language` | Search language | `en`, `de`, `fr`, `all`, `auto` |
| `time_range` | Time filter | `day`, `week`, `month`, `year` |
| `pageno` | Page number | `1`, `2`, `3`, etc. |
| `safesearch` | Override safe search | `0` (none), `1` (moderate), `2` (strict) |

### Example API URLs

1. **Simple search:**
```
http://localhost:8080/search?q=python+programming&format=json
```

2. **Search with specific category:**
```
http://localhost:8080/search?q=machine+learning&format=json&categories=science
```

3. **Search with specific engines:**
```
http://localhost:8080/search?q=news+today&format=json&engines=google,bing,duckduckgo
```

4. **Image search:**
```
http://localhost:8080/search?q=sunset&format=json&categories=images
```

5. **News search:**
```
http://localhost:8080/search?q=technology&format=json&categories=news
```

6. **Search with time filter:**
```
http://localhost:8080/search?q=covid&format=json&time_range=week
```

7. **Pagination:**
```
http://localhost:8080/search?q=docker&format=json&pageno=2
```

---

## Response Format

### JSON Response Structure

```json
{
  "query": "your search query",
  "number_of_results": 150,
  "results": [
    {
      "url": "https://example.com/page",
      "title": "Page Title",
      "content": "Description or snippet of the page...",
      "engine": "google",
      "parsed_url": ["https", "example.com", "/page", "", "", ""],
      "engines": ["google"],
      "positions": [1],
      "score": 1.0,
      "category": "general",
      "pretty_url": "https://example.com/page",
      "thumbnail": null,
      "publishedDate": null
    },
    {
      "url": "https://another-example.com",
      "title": "Another Result",
      "content": "More content here...",
      ...
    }
  ],
  "answers": [],
  "corrections": [],
  "infoboxes": [],
  "suggestions": ["related query 1", "related query 2"],
  "unresponsive_engines": []
}
```

### Key Response Fields

- `query` - Your original search query
- `number_of_results` - Total number of results found
- `results[]` - Array of search results
  - `url` - Direct URL to the result
  - `title` - Title of the result
  - `content` - Description/snippet
  - `engine` - Which search engine provided this result
  - `score` - Relevance score
  - `category` - Result category
  - `thumbnail` - Image thumbnail (if applicable)
  - `publishedDate` - Publication date (if available)
- `suggestions[]` - Related search suggestions
- `infoboxes[]` - Knowledge graph information
- `answers[]` - Direct answers (calculations, definitions, etc.)

---

## Code Examples

### Python

#### Using `requests` library:

```python
import requests
import urllib.parse

# SearXNG API endpoint
SEARXNG_URL = "http://localhost:8080/search"

def search_searxng(query, category=None, engines=None, page=1):
    """
    Search using SearXNG API
    
    Args:
        query (str): Search query
        category (str): Category filter (optional)
        engines (list): List of engines to use (optional)
        page (int): Page number
    
    Returns:
        dict: JSON response from SearXNG
    """
    params = {
        'q': query,
        'format': 'json',
        'pageno': page
    }
    
    if category:
        params['categories'] = category
    
    if engines:
        params['engines'] = ','.join(engines)
    
    try:
        response = requests.get(SEARXNG_URL, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error: {e}")
        return None

# Example usage
if __name__ == "__main__":
    # Simple search
    results = search_searxng("python tutorials")
    
    if results:
        print(f"Found {results['number_of_results']} results for '{results['query']}'")
        print("\nTop 5 results:")
        for i, result in enumerate(results['results'][:5], 1):
            print(f"\n{i}. {result['title']}")
            print(f"   URL: {result['url']}")
            print(f"   Snippet: {result['content'][:100]}...")
    
    # Search for images
    image_results = search_searxng("sunset", category="images")
    
    # Search using specific engines
    tech_news = search_searxng("artificial intelligence", 
                                category="news", 
                                engines=["google", "bing"])
```

#### Async version with `httpx`:

```python
import httpx
import asyncio

async def async_search_searxng(query, category=None):
    """Async search using SearXNG API"""
    params = {
        'q': query,
        'format': 'json'
    }
    
    if category:
        params['categories'] = category
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(
                "http://localhost:8080/search",
                params=params,
                timeout=10.0
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            print(f"Error: {e}")
            return None

# Example usage
async def main():
    results = await async_search_searxng("machine learning")
    if results:
        for result in results['results'][:3]:
            print(f"{result['title']}: {result['url']}")

# Run it
asyncio.run(main())
```

### JavaScript/Node.js

#### Using `axios`:

```javascript
const axios = require('axios');

async function searchSearXNG(query, options = {}) {
    const baseURL = 'http://localhost:8080/search';
    
    const params = {
        q: query,
        format: 'json',
        pageno: options.page || 1
    };
    
    if (options.category) {
        params.categories = options.category;
    }
    
    if (options.engines) {
        params.engines = options.engines.join(',');
    }
    
    try {
        const response = await axios.get(baseURL, { params });
        return response.data;
    } catch (error) {
        console.error('Error:', error.message);
        return null;
    }
}

// Example usage
(async () => {
    // Simple search
    const results = await searchSearXNG('javascript tutorials');
    
    if (results) {
        console.log(`Found ${results.number_of_results} results`);
        console.log('\nTop 5 results:');
        results.results.slice(0, 5).forEach((result, index) => {
            console.log(`\n${index + 1}. ${result.title}`);
            console.log(`   ${result.url}`);
            console.log(`   ${result.content.substring(0, 100)}...`);
        });
    }
    
    // Image search
    const images = await searchSearXNG('nature', { category: 'images' });
    
    // News search with specific engines
    const news = await searchSearXNG('technology', {
        category: 'news',
        engines: ['google', 'bing', 'reuters']
    });
})();
```

#### Using `fetch` (Browser or Node.js 18+):

```javascript
async function searchSearXNG(query, options = {}) {
    const params = new URLSearchParams({
        q: query,
        format: 'json',
        pageno: options.page || 1
    });
    
    if (options.category) {
        params.append('categories', options.category);
    }
    
    if (options.engines) {
        params.append('engines', options.engines.join(','));
    }
    
    try {
        const response = await fetch(
            `http://localhost:8080/search?${params.toString()}`
        );
        
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        
        return await response.json();
    } catch (error) {
        console.error('Error:', error);
        return null;
    }
}

// Example usage
searchSearXNG('web development').then(results => {
    if (results) {
        console.log('Results:', results.results.map(r => ({
            title: r.title,
            url: r.url
        })));
    }
});
```

### cURL (Command Line)

```bash
# Simple search
curl "http://localhost:8080/search?q=docker&format=json"

# Search with category
curl "http://localhost:8080/search?q=climate+change&format=json&categories=news"

# Search with specific engines
curl "http://localhost:8080/search?q=python&format=json&engines=google,stackoverflow"

# Image search
curl "http://localhost:8080/search?q=mountains&format=json&categories=images"

# Save to file
curl "http://localhost:8080/search?q=tutorial&format=json" -o results.json

# With time filter
curl "http://localhost:8080/search?q=news&format=json&time_range=day"
```

### PowerShell

```powershell
# Simple search
$query = "machine learning"
$url = "http://localhost:8080/search?q=$([uri]::EscapeDataString($query))&format=json"
$results = Invoke-RestMethod -Uri $url

# Display results
Write-Host "Found $($results.number_of_results) results"
$results.results | Select-Object -First 5 | ForEach-Object {
    Write-Host "`n$($_.title)"
    Write-Host "URL: $($_.url)"
    Write-Host "Snippet: $($_.content.Substring(0, [Math]::Min(100, $_.content.Length)))..."
}

# Function for reusable searches
function Search-SearXNG {
    param(
        [string]$Query,
        [string]$Category,
        [string[]]$Engines,
        [int]$Page = 1
    )
    
    $params = @{
        q = $Query
        format = 'json'
        pageno = $Page
    }
    
    if ($Category) { $params['categories'] = $Category }
    if ($Engines) { $params['engines'] = $Engines -join ',' }
    
    $url = "http://localhost:8080/search"
    $queryString = ($params.GetEnumerator() | ForEach-Object {
        "$($_.Key)=$([uri]::EscapeDataString($_.Value))"
    }) -join '&'
    
    Invoke-RestMethod -Uri "$url?$queryString"
}

# Usage
$results = Search-SearXNG -Query "docker" -Category "it"
$results.results | Format-Table title, url -AutoSize
```

---

## Advanced Features

### 1. Autocomplete API

Get search suggestions as the user types:

```
GET http://localhost:8080/autocomplete?q={partial_query}
```

Example:
```bash
curl "http://localhost:8080/autocomplete?q=python"
```

### 2. Multiple Categories

Search across multiple categories:

```
http://localhost:8080/search?q=tutorial&format=json&categories=general,videos,it
```

### 3. Language-Specific Search

```
http://localhost:8080/search?q=tutorial&format=json&language=en
```

### 4. Custom Engine Selection

Only use specific search engines:

```python
# Only use Reddit and StackOverflow
results = search_searxng(
    "best practices",
    engines=["reddit", "stackoverflow"]
)
```

---

## Security Considerations

### Running on localhost:8080

Your current setup is accessible only from your local machine. To make it accessible from other machines/projects on your network:

1. **Modify Docker run command** to expose the port:
   ```powershell
   docker run -d `
     -p 8080:8080 `
     --name searxng `
     localhost/searxng/searxng:latest
   ```

2. **Access from other machines:**
   ```
   http://YOUR_IP_ADDRESS:8080/search?q=query&format=json
   ```

### CORS (Cross-Origin Resource Sharing)

If calling from a web browser on a different origin, you may need to enable CORS. This requires modifying the SearXNG settings or using a reverse proxy.

---

## Rate Limiting

SearXNG has built-in rate limiting. From your settings:

```yaml
server:
  limiter: false  # Currently disabled
```

If you enable it, you'll need to handle potential `429 Too Many Requests` responses.

---

## Error Handling

Always handle these potential errors:

1. **Network errors** - SearXNG is down or unreachable
2. **HTTP errors** - 400 (bad request), 429 (rate limit), 500 (server error)
3. **Empty results** - No results found for query
4. **Timeout** - Query takes too long

Example error handling:

```python
try:
    response = requests.get(SEARXNG_URL, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()
    
    if not data.get('results'):
        print("No results found")
        return None
    
    return data
    
except requests.exceptions.Timeout:
    print("Request timed out")
except requests.exceptions.HTTPError as e:
    print(f"HTTP error: {e}")
except requests.exceptions.RequestException as e:
    print(f"Network error: {e}")
except ValueError:
    print("Invalid JSON response")
```

---

## Testing Your API

### Test with curl:

```bash
# Test basic connectivity
curl "http://localhost:8080/search?q=test&format=json"

# Test with no safe search
curl "http://localhost:8080/search?q=explicit+content&format=json&safesearch=0"
```

### Test with Python:

```python
import requests

def test_searxng():
    url = "http://localhost:8080/search"
    params = {
        'q': 'test query',
        'format': 'json'
    }
    
    try:
        response = requests.get(url, params=params, timeout=5)
        print(f"Status: {response.status_code}")
        print(f"Response: {response.json()}")
    except Exception as e:
        print(f"Error: {e}")

test_searxng()
```

---

## Summary

**Your SearXNG instance is configured for UNRESTRICTED search:**

✅ Safe search: `0` (No filtering)  
✅ JSON API: Enabled  
✅ Port: `8080`  
✅ Access: `http://localhost:8080/search?q={query}&format=json`  

**Key API Parameters:**
- `q` - Search query (required)
- `format=json` - Get JSON response (required for API)
- `categories` - Filter by category (optional)
- `engines` - Use specific search engines (optional)
- `safesearch=0` - Ensure no filtering (optional, already default)

**No additional configuration needed** - your instance is ready for unrestricted API access!
