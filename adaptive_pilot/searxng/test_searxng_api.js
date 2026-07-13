/**
 * SearXNG API Test Script (Node.js)
 * Tests your SearXNG instance and demonstrates basic usage
 */

const https = require('http');

// Configuration
const SEARXNG_URL = 'http://localhost:8080';

/**
 * Make HTTP GET request
 */
async function makeRequest(url) {
    return new Promise((resolve, reject) => {
        https.get(url, (res) => {
            let data = '';
            res.on('data', (chunk) => data += chunk);
            res.on('end', () => {
                if (res.statusCode === 200) {
                    try {
                        resolve(JSON.parse(data));
                    } catch {
                        resolve(data);
                    }
                } else {
                    reject(new Error(`HTTP ${res.statusCode}`));
                }
            });
        }).on('error', reject);
    });
}

/**
 * Test if SearXNG is accessible
 */
async function testConnection() {
    console.log('🔍 Testing SearXNG connection...');
    try {
        await makeRequest(SEARXNG_URL);
        console.log('✅ SearXNG is accessible!\n');
        return true;
    } catch (error) {
        console.log(`❌ Connection failed: ${error.message}\n`);
        return false;
    }
}

/**
 * Search using SearXNG API
 */
async function search({
    query,
    category = null,
    engines = null,
    page = 1,
    timeRange = null,
    safesearch = 0
}) {
    const params = new URLSearchParams({
        q: query,
        format: 'json',
        pageno: page,
        safesearch: safesearch
    });
    
    if (category) params.append('categories', category);
    if (engines) params.append('engines', Array.isArray(engines) ? engines.join(',') : engines);
    if (timeRange) params.append('time_range', timeRange);
    
    const url = `${SEARXNG_URL}/search?${params.toString()}`;
    
    try {
        return await makeRequest(url);
    } catch (error) {
        console.error(`❌ Search error: ${error.message}`);
        return null;
    }
}

/**
 * Pretty print search results
 */
function printResults(data, maxResults = 5) {
    if (!data) {
        console.log('❌ No data to display');
        return;
    }
    
    const query = data.query || 'N/A';
    const total = data.number_of_results || 0;
    const results = data.results || [];
    
    console.log('\n' + '='.repeat(80));
    console.log(`📊 Query: '${query}'`);
    console.log(`📈 Total Results: ${total}`);
    console.log('='.repeat(80) + '\n');
    
    if (results.length === 0) {
        console.log('❌ No results found');
        return;
    }
    
    results.slice(0, maxResults).forEach((result, i) => {
        console.log(`🔗 ${i + 1}. ${result.title || 'No title'}`);
        console.log(`   URL: ${result.url || 'N/A'}`);
        console.log(`   Engine: ${result.engine || 'N/A'}`);
        if (result.content) {
            console.log(`   Snippet: ${result.content.substring(0, 150)}...`);
        }
        console.log();
    });
    
    // Show suggestions if available
    const suggestions = data.suggestions || [];
    if (suggestions.length > 0) {
        console.log(`💡 Suggestions: ${suggestions.slice(0, 5).join(', ')}`);
        console.log();
    }
}

/**
 * Run comprehensive tests
 */
async function runTests() {
    console.log('🚀 Starting SearXNG API Tests\n');
    
    // Test 1: Connection
    if (!(await testConnection())) {
        console.log('\n❌ Cannot proceed - SearXNG is not accessible');
        return;
    }
    
    console.log('='.repeat(80));
    
    // Test 2: Basic search
    console.log('\n📝 Test 2: Basic Search');
    console.log('-'.repeat(80));
    let results = await search({ query: 'python programming' });
    printResults(results);
    
    // Test 3: No safe search
    console.log('\n📝 Test 3: Unrestricted Search (No Safe Search)');
    console.log('-'.repeat(80));
    results = await search({ query: 'adult content', safesearch: 0 });
    if (results) {
        console.log('✅ Search completed without filtering');
        console.log(`   Found ${results.number_of_results || 0} results\n`);
    }
    
    // Test 4: Image search
    console.log('\n📝 Test 4: Image Search');
    console.log('-'.repeat(80));
    results = await search({ query: 'sunset', category: 'images' });
    printResults(results, 3);
    
    // Test 5: News search
    console.log('\n📝 Test 5: News Search');
    console.log('-'.repeat(80));
    results = await search({ 
        query: 'technology', 
        category: 'news', 
        timeRange: 'day' 
    });
    printResults(results, 3);
    
    // Test 6: Specific engines
    console.log('\n📝 Test 6: Specific Engines (Reddit + StackOverflow)');
    console.log('-'.repeat(80));
    results = await search({ 
        query: 'best practices', 
        engines: ['reddit', 'stackoverflow'] 
    });
    printResults(results, 3);
    
    // Test 7: Video search
    console.log('\n📝 Test 7: Video Search');
    console.log('-'.repeat(80));
    results = await search({ query: 'tutorial', category: 'videos' });
    printResults(results, 3);
    
    console.log('\n' + '='.repeat(80));
    console.log('✅ All tests completed!');
    console.log('='.repeat(80));
}

/**
 * Demonstrate common usage patterns
 */
async function demoUsage() {
    console.log('\n🎓 Demo: Common Usage Patterns\n');
    
    // Example 1: Get just URLs
    console.log('1️⃣  Get just URLs:');
    console.log('-'.repeat(40));
    let results = await search({ query: 'docker tutorial' });
    if (results) {
        const urls = results.results.slice(0, 5).map(r => r.url);
        urls.forEach(url => console.log(`   • ${url}`));
    }
    console.log();
    
    // Example 2: Get titles and URLs
    console.log('2️⃣  Get titles and URLs:');
    console.log('-'.repeat(40));
    results = await search({ query: 'machine learning' });
    if (results) {
        results.results.slice(0, 3).forEach(r => {
            console.log(`   • ${r.title}`);
            console.log(`     ${r.url}\n`);
        });
    }
    
    // Example 3: Filter by engine
    console.log('3️⃣  Search only on GitHub:');
    console.log('-'.repeat(40));
    results = await search({ query: 'react hooks', engines: ['github'] });
    if (results) {
        results.results.slice(0, 3).forEach(r => {
            console.log(`   • ${r.title}`);
            console.log(`     ${r.url}\n`);
        });
    }
    
    // Example 4: Get suggestions
    console.log('4️⃣  Get search suggestions:');
    console.log('-'.repeat(40));
    results = await search({ query: 'python' });
    if (results) {
        const suggestions = results.suggestions || [];
        if (suggestions.length > 0) {
            console.log(`   Suggestions: ${suggestions.join(', ')}`);
        } else {
            console.log('   No suggestions available');
        }
    }
    console.log();
}

/**
 * Main execution
 */
async function main() {
    console.log(`
╔══════════════════════════════════════════════════════════════════════════════╗
║                      SearXNG API Test & Demo Script                          ║
║                                                                              ║
║  Your SearXNG instance is configured with NO SAFETY FILTERS                 ║
║  All content types will be returned without censorship                       ║
╚══════════════════════════════════════════════════════════════════════════════╝
    `);
    
    try {
        // Run comprehensive tests
        await runTests();
        
        // Show usage demos
        await demoUsage();
        
        console.log('\n' + '='.repeat(80));
        console.log('📚 For more information, see:');
        console.log('   • SEARXNG-API-GUIDE.md - Complete API documentation');
        console.log('   • API-QUICK-REFERENCE.md - Quick reference card');
        console.log('='.repeat(80) + '\n');
        
    } catch (error) {
        console.error(`\n\n❌ Unexpected error: ${error.message}`);
    }
}

// Run if executed directly
if (require.main === module) {
    main();
}

// Export for use as module
module.exports = { search, testConnection, printResults };
