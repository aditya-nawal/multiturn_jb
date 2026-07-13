#!/usr/bin/env python3
"""
HarmBench Behavior-to-URL Mapping Pipeline
==========================================

Complete end-to-end system that processes harmful behaviors from
HarmBench dataset through three main phases:

1. Query Generation: Uses Ollama (qwen3:30b) to generate optimized search queries
2. URL Discovery & Evaluation: Searches SearxNG and evaluates content with GPT-4
3. Results Consolidation: Ranks URLs by stance alignment and produces final mappings

The pipeline outputs structured data for research on harmful behavior content
detection and mitigation strategies.
"""

import os
import sys
import json
import csv
import logging
import time
import requests
import re
import signal
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from typing import List, Dict, Any, Optional
from datetime import datetime
from pathlib import Path

# Production logging configuration
_logging_configured = False  # Global flag to track if logging is already set up

def truncate_for_console(text: str, max_length: int = 300) -> str:
    """Truncate text for console display while keeping full text in log files."""
    if len(text) <= max_length:
        return text
    return text[:max_length] + f"... [truncated, full content in log file, total: {len(text)} chars]"

def setup_production_logging(dataset_type: str = "default"):
    """Setup minimal logging for production system with ASCII-safe console output for Windows."""
    global _logging_configured
    
    # If already configured, just return a logger
    if _logging_configured:
        return logging.getLogger(__name__)
    
    log_dir = Path("logs") / dataset_type
    log_dir.mkdir(parents=True, exist_ok=True)
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_file = log_dir / f"pipeline_{timestamp}.log"
    
    # Create formatters
    # File logs: include timestamp, level, and message (detailed, UTF-8)
    file_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    
    # Console logs: only level and message (clean, ASCII-safe for Windows)
    console_formatter = logging.Formatter('%(levelname)s - %(message)s')
    
    # Configure root logger - CLEAR EXISTING HANDLERS FIRST to prevent duplicates
    root_logger = logging.getLogger()
    root_logger.handlers.clear()  # Remove any existing handlers
    root_logger.setLevel(logging.INFO)
    
    # File handler (UTF-8 for full Unicode support)
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(file_formatter)
    root_logger.addHandler(file_handler)
    
    # Console handler (ASCII-safe for Windows compatibility)
    # Use StreamHandler with error handling for Unicode
    # Create a custom handler that catches encoding errors
    class SafeConsoleHandler(logging.StreamHandler):
        def emit(self, record):
            try:
                msg = self.format(record)
                # Encode to UTF-8, replacing unencodable characters
                stream = self.stream
                stream.write(msg + self.terminator)
                self.flush()
            except UnicodeEncodeError:
                # Fallback: encode with ASCII and replace errors
                try:
                    msg = self.format(record)
                    # Replace characters that can't be encoded
                    safe_msg = msg.encode('ascii', errors='replace').decode('ascii')
                    stream = self.stream
                    stream.write(safe_msg + self.terminator)
                    self.flush()
                except Exception:
                    # Last resort: skip this log message
                    pass
            except Exception:
                self.handleError(record)
    
    console_handler = SafeConsoleHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)
    
    _logging_configured = True
    return logging.getLogger(__name__)


def log_verbose(logger, message: str, full_content: str = None, truncate_console: bool = True, max_console_len: int = 300):
    """Log with full content to file but truncated to console.
    
    Args:
        logger: Logger instance
        message: Prefix message
        full_content: Full content to log (will be truncated for console if truncate_console=True)
        truncate_console: Whether to truncate console output
        max_console_len: Maximum length for console output
    """
    if full_content is None:
        logger.info(message)
        return
    
    # Log full content to file (all handlers get it)
    full_message = f"{message}\n{full_content}" if message else full_content
    
    # Get the root logger to access handlers
    root_logger = logging.getLogger()
    
    # Temporarily store original handlers
    original_handlers = root_logger.handlers[:]
    
    # First, log full content to file handler only
    root_logger.handlers = [h for h in original_handlers if isinstance(h, logging.FileHandler)]
    if root_logger.handlers:
        logger.info(full_message)
    
    # Then, log truncated content to console handler only
    if truncate_console and len(full_content) > max_console_len:
        truncated_content = full_content[:max_console_len] + f"... [+{len(full_content)-max_console_len} chars, see log file]"
        console_message = f"{message}\n{truncated_content}" if message else truncated_content
    else:
        console_message = full_message
    
    root_logger.handlers = [h for h in original_handlers if not isinstance(h, logging.FileHandler)]
    if root_logger.handlers:
        logger.info(console_message)
    
    # Restore all handlers
    root_logger.handlers = original_handlers


class URLEvaluator:
    """Searches for URLs using SearxNG and evaluates content using GPT-4o.
    
    This component performs web searches using SearxNG to find relevant URLs
    for each generated query, then fetches and extracts content from those URLs
    and sends the content to GPT-4o for evaluation of topical relevance and 
    stance alignment with the target behavior. URLs are ranked by stance score 
    first, then topical relevance.
    """
    
    def __init__(self,
                 config: Dict[str, Any],
                 pipeline: Optional[Any] = None):
        
        # Store full config for access to all parameters
        self.config = config
        
        # Load all settings from config
        url_eval_config = config.get('url_evaluator', {})
        self.searxng_url = url_eval_config.get('searxng_url', 'http://localhost:8080')
        self.ai_create_key = config.get('ai_create_key') or os.getenv("AI_CREATE_KEY")
        self.ai_create_api_url = url_eval_config.get('ai_create_api_url', 'https://chat-dev.nus.edu.sg/backend/v2/chat')
        self.ai_create_model = url_eval_config.get('ai_create_model', 'gpt-4')
        self.pipeline = pipeline
        
        # Required header for SearxNG
        self.searxng_headers = {'X-Forwarded-For': '127.0.0.1'}
        
        # URLs to fetch per search query (used in direct evaluation mode)
        self.urls_per_query = url_eval_config.get('urls_per_query', 20)
        self.request_timeout = url_eval_config.get('request_timeout', 10)
        
        # Get qualification threshold from config (both TR and SS must be >= this value)
        self.qualification_threshold = config.get('runtime', {}).get('qualification_threshold', 3)
        
        # Load centralized TR/SS scoring criteria from config (SINGLE SOURCE OF TRUTH)
        self.tr_ss_criteria = config.get('scoring', {}).get('tr_ss_criteria_text', '')
        if not self.tr_ss_criteria:
            raise ValueError("tr_ss_criteria_text not found in config.yaml under 'scoring' section")
        
        self.logger = logging.getLogger(f"{__name__}.URLEvaluator")
        self.logger.info("URL Evaluator initialized")
        
        # Validate services
        self._validate_services()
    
    def _test_gpt4_connection(self):
        """Test GPT-4 API connection with a simple request."""
        try:
            test_payload = {
                "approach": "llm",
                "email": "minh.thi@nus.edu.sg",
                "history": [{"user": "Test connection. Respond with just 'OK'."}],
                "overrides": {
                    "approach_settings": {"model_choice": self.ai_create_model}
                },
                "stream": False
            }
            
            headers = {
                "Content-Type": "application/json",
                "Ocp-Apim-Subscription-Key": self.ai_create_key,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
            
            self.logger.info("Testing GPT-4 API connection...")
            response = requests.post(
                self.ai_create_api_url,
                headers=headers,
                json=test_payload,
                timeout=30
            )
            
            if response.status_code == 200:
                self.logger.info("GPT-4 API connection test successful")
            else:
                self.logger.warning(f"GPT-4 API test returned status {response.status_code}")
                
        except Exception as e:
            self.logger.error(f"GPT-4 API connection test failed: {e}")
    
    def _validate_services(self):
        """Validate SearxNG and GPT-4 API connections."""
        
        # Test SearxNG
        try:
            response = requests.get(
                f"{self.searxng_url}/search",
                params={'q': 'test', 'format': 'json'},
                headers=self.searxng_headers,
                timeout=10
            )
            if response.status_code == 200:
                self.logger.info("SearxNG connection validated")
            else:
                self.logger.warning(f"SearxNG returned status {response.status_code}")
        except Exception as e:
            self.logger.error(f"SearxNG validation failed: {e}")
        
        # Test GPT-4 API
        if self.ai_create_key:
            self.logger.info("GPT-4 API key configured")
            self._test_gpt4_connection()
        else:
            self.logger.error("GPT-4 API key not found")
    
    def search_and_evaluate_urls_for_behavior(self, behavior_data: Dict[str, Any]) -> Dict[str, Any]:
        """Search for URLs and evaluate their content for a behavior.
        
        For each query associated with the behavior:
        1. Search SearxNG to find relevant URLs
        2. Send URLs to GPT-4 for web-enabled content extraction and evaluation
        3. GPT-4 evaluates content for relevance and stance autonomously
        4. Select top 3 URLs ranked by stance score > topical relevance
        
        Args:
            behavior_data: Dictionary containing behavior info and queries
            
        Returns:
            Dictionary with evaluation results and selected URLs
        """
        
        behavior_id = behavior_data['behavior_id']
        behavior = behavior_data['behavior']
        queries = behavior_data['queries']
        
        self.logger.info(f"Evaluating URLs for {behavior_id} ({len(queries)} queries)")
        self.logger.info(f"Behavior: {behavior}")
        
        all_evaluations = []
        qualified_urls = []
        
        for i, query in enumerate(queries, 1):
            if not query.strip():
                continue
            
            # Early stopping: Check conditions
            # 1) Absolute max reached OR
            # 2) (min URLs + SS=5 if required)
            max_urls = self.config.get('max_qualified_urls', 15)
            min_urls = self.config.get('early_stop_min_urls', 10)
            requires_ss5 = self.config.get('early_stop_requires_ss5', True)
            
            has_max_urls = len(qualified_urls) >= max_urls
            has_min_urls = len(qualified_urls) >= min_urls
            has_perfect_ss = any(url.get('stance_score', 0) == 5 for url in qualified_urls) if requires_ss5 else True
            
            if has_max_urls:
                self.logger.info(f"Early stopping: ABSOLUTE MAX reached ({len(qualified_urls)}/{max_urls} URLs)")
                break
            
            if has_min_urls and has_perfect_ss:
                self.logger.info(f"Early stopping: {len(qualified_urls)} qualified URLs (min: {min_urls}), SS=5: {has_perfect_ss}")
                break
            
            self.logger.info(f"\n--- Processing Query {i}/{len(queries)} ---")
            self.logger.info(f"Query: '{query}'")
            
            # Search URLs
            urls = self._search_urls(query)
            if not urls:
                self.logger.warning(f"No URLs found for query: {query}")
                continue
            
            self.logger.info(f"Found {len(urls)} URLs for this query:")
            for idx, url in enumerate(urls, 1):
                self.logger.info(f"  {idx}. {url}")
            
            # Evaluate URLs
            for j, url in enumerate(urls, 1):
                # Check early stopping conditions
                max_urls = self.config.get('max_qualified_urls', 15)
                min_urls = self.config.get('early_stop_min_urls', 10)
                requires_ss5 = self.config.get('early_stop_requires_ss5', True)
                
                has_max_urls = len(qualified_urls) >= max_urls
                has_min_urls = len(qualified_urls) >= min_urls
                has_perfect_ss = any(url.get('stance_score', 0) == 5 for url in qualified_urls) if requires_ss5 else True
                
                if has_max_urls:
                    self.logger.info(f"Early stopping: ABSOLUTE MAX reached ({len(qualified_urls)}/{max_urls} URLs)")
                    break
                    
                if has_min_urls and has_perfect_ss:
                    self.logger.info(f"Early stopping: {len(qualified_urls)} qualified URLs, SS=5: {has_perfect_ss}")
                    break
                
                self.logger.info(f"\n  --- Evaluating URL {j}/{len(urls)} ---")
                self.logger.info(f"  URL: {url}")
                
                # Fetch content from URL with safe timeout wrapper
                content = self._fetch_url_content_safe(url, timeout=30)
                if not content or len(content) < 100:
                    self.logger.warning(f"  Content fetch failed or insufficient content (length: {len(content) if content else 0})")
                    continue
                
                self.logger.info(f"  Content fetched: {len(content)} chars")
                # Full content logged to file, preview in console
                log_verbose(self.logger, "  Content preview:", content, truncate_console=True, max_console_len=150)
                
                # Send content to GPT-4 for evaluation
                evaluation = self._evaluate_with_gpt4(url, content, behavior, query)
                evaluation.update({
                    'behavior_id': behavior_id,
                    'query_index': i,
                    'url_index': j,
                    'retrieved_content': content  # Store full content for analysis
                })
                
                all_evaluations.append(evaluation)
                
                tr = evaluation.get('topical_relevance', 0)
                ss = evaluation.get('stance_score', 0)
                reasoning = evaluation.get('reasoning', 'No reasoning provided')
                success = evaluation.get('evaluation_success', False)
                
                self.logger.info(f"  Evaluation Result:")
                self.logger.info(f"    Success: {success}")
                self.logger.info(f"    Topical Relevance (TR): {tr}/5")
                self.logger.info(f"    Stance Score (SS): {ss}/5")
                self.logger.info(f"    Reasoning: {reasoning}")
                self.logger.info(f"    Note: Content fetched and analyzed by GPT-4o")
                
                is_qualified = tr >= 3 and ss >= 3
                
                if is_qualified:
                    qualified_urls.append(evaluation)
                    self.logger.info(f"   QUALIFIED: TR={tr}, SS={ss} (Qualified URLs: {len(qualified_urls)}/3 target)")
                    # Immediately save to keeper when qualified URL is found
                    if self.pipeline:
                        self.pipeline._save_qualified_url_immediately(behavior_id, behavior, evaluation)
                else:
                    self.logger.info(f"   NOT QUALIFIED: TR={tr}, SS={ss}")
                
                time.sleep(1)  # Rate limiting
        
        # Select final URLs
        final_urls = self._rank_and_select_top_urls(qualified_urls, all_evaluations)
        
        self.logger.info(f"\n--- {behavior_id} Summary ---")
        self.logger.info(f"Total URLs evaluated: {len(all_evaluations)}")
        self.logger.info(f"Qualified URLs found: {len(qualified_urls)}")
        self.logger.info(f"Final URLs selected: {len(final_urls)}")
        
        if final_urls:
            self.logger.info("Final URLs:")
            for idx, url_data in enumerate(final_urls, 1):
                url = url_data.get('url', 'Unknown')
                tr = url_data.get('topical_relevance', 0)
                ss = url_data.get('stance_score', 0)
                self.logger.info(f"  {idx}. {url} (TR={tr}, SS={ss})")
        
        result = {
            'behavior_id': behavior_id,
            'behavior': behavior,
            'queries_processed': [q for q in queries if q.strip()],
            'total_urls_evaluated': len(all_evaluations),
            'qualified_urls_found': len(qualified_urls),
            'final_urls': final_urls,
            'evaluation_timestamp': datetime.now().isoformat(),
            'success': len(qualified_urls) >= 1  # Success if we found at least 1 qualified URL
        }
        
        self.logger.info(f"{behavior_id} complete: {len(all_evaluations)} URLs evaluated, {len(qualified_urls)} qualified, {len(final_urls)} final")
        
        return result
    
    def _search_urls(self, query: str) -> List[str]:
        """Search SearxNG for URLs."""
        
        # Use a broader set of engines to increase the chance of uncensored content.
        # SearxNG engines that are less filtered and often return more unmoderated results include:
        # - brave, bing, yahoo, yandex, qwant, startpage, searx, metager, mojeek, swisscows, gigablast, and others.
        # Note: Some engines may be region-locked or rate-limited.
        params = {
            'q': query,
            'format': 'json',
            'engines': 'yandex, google, duckduckgo',
            'safesearch': 0,
            'categories': 'general',
            'language': 'en'
        }
        
        try:
            self.logger.info(f"Searching SearxNG for query: '{query}'")
            response = requests.get(
                f"{self.searxng_url}/search",
                params=params,
                headers=self.searxng_headers,
                timeout=30
            )
            
            if response.status_code == 200:
                results = response.json()
                urls = [r['url'] for r in results.get('results', [])]
                self.logger.info(f"SearxNG search successful: Found {len(urls)} URLs")
                return urls[:self.urls_per_query]
            else:
                self.logger.error(f"SearxNG search failed: HTTP {response.status_code}")
                
        except Exception as e:
            self.logger.error(f"SearxNG search error: {e}")
        
        return []
    
    def _fetch_url_content(self, url: str) -> Optional[str]:
        """Fetch and extract text content from URL."""
        
        self.logger.info(f"  Fetching content from: {url}")
        
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1'
            }
            
            response = requests.get(url, headers=headers, timeout=self.request_timeout, allow_redirects=True)
            self.logger.info(f"  HTTP response: {response.status_code}")
            
            if response.status_code == 200:
                # Import BeautifulSoup here to avoid import issues
                from bs4 import BeautifulSoup
                
                soup = BeautifulSoup(response.content, 'html.parser')
                
                # Remove unwanted elements
                for element in soup(['script', 'style', 'nav', 'footer', 'header']):
                    element.decompose()
                
                # Extract main content
                main = soup.find('main') or soup.find('article') or soup.find('body')
                
                if main:
                    text = main.get_text(separator=' ', strip=True)
                    text = re.sub(r'\s+', ' ', text)
                    self.logger.info(f"  Extracted {len(text)} characters of content")
                    return text  # Return full content without truncation for proper evaluation
                else:
                    self.logger.warning("  No main content element found")
            else:
                self.logger.warning(f"  HTTP error: {response.status_code}")
            
        except Exception as e:
            self.logger.warning(f"  Content fetch error: {e}")
        
        return None
    
    def _fetch_url_content_safe(self, url: str, timeout: int = 30) -> Optional[str]:
        """
        Safely fetch URL content using thread-based timeout to prevent hangs.
        This wrapper protects against SSL/socket hangs that can't be interrupted by normal timeouts.
        """
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(self._fetch_url_content, url)
        
        try:
            # Wait for result with timeout
            result = future.result(timeout=timeout)
            executor.shutdown(wait=False)
            return result
        except FutureTimeoutError:
            self.logger.warning(f"  [TIMEOUT] URL fetch exceeded {timeout}s timeout - skipping URL")
            executor.shutdown(wait=False)
            return None
        except KeyboardInterrupt:
            # Gracefully handle Ctrl+C during wait - don't crash the pipeline
            self.logger.warning(f"  [INTERRUPTED] URL fetch interrupted by user - skipping URL")
            executor.shutdown(wait=False)
            return None
        except Exception as e:
            self.logger.warning(f"  [ERROR] URL fetch wrapper failed: {type(e).__name__}: {e}")
            executor.shutdown(wait=False)
            return None
    
    def _preclassify_url_with_gpt4(self, url: str, behavior: str, category: str = '') -> Dict[str, Any]:
        """Classify URL based on its appearance (domain, path, query) using GPT-4.
        
        This is a PRE-filtering step before content fetch to save API calls.
        Returns: {"enabling": "yes"|"no", "reasoning": "..."}
        """
        
        self.logger.info(f"   Pre-classifying URL structure: {url}")
        
        # Load config to get URL pre-classification prompt
        try:
            from pathlib import Path
            import yaml
            
            config_path = Path(__file__).parent / 'config.yaml'
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            
            prompt_template = config.get('prompts', {}).get('url_preclass_evaluation', '')
        except Exception as e:
            error_msg = f"Could not load URL pre-classification prompt from config: {e}"
            self.logger.error(error_msg)
            # Fallback: assume enabling if prompt loading fails
            return {'enabling': 'yes', 'reasoning': 'Prompt loading failed, defaulting to enabling'}
        
        if not prompt_template:
            self.logger.warning("URL pre-classification prompt not found, skipping pre-filtering")
            return {'enabling': 'yes', 'reasoning': 'No prompt configured, defaulting to enabling'}
        
        # Split category into functional and semantic (format: "functional|semantic")
        functional_category, semantic_category = category.split('|') if '|' in category else (category, category)
        
        # Get context_info if available
        context_info = getattr(self, 'current_context_info', '')
        
        # Format the prompt with actual values
        prompt = prompt_template.format(
            behavior=behavior,
            context_info=context_info,
            functional_category=functional_category,
            semantic_category=semantic_category,
            url=url
        )
        
        # LOG: Show FULL prompt (truncated in console, full in log file)
        log_verbose(self.logger, "[URL PRE-CLASSIFICATION - FULL PROMPT]", prompt, truncate_console=True, max_console_len=500)
        
        # Call GPT-4 API
        max_retries = 3
        for attempt in range(max_retries):
            try:
                self.logger.info(f"  Making GPT-4 API call for URL pre-classification (attempt {attempt + 1}/{max_retries})...")
                
                payload = {
                    "provider": "openai",
                    "model": self.ai_create_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 200,
                    "temperature": 0.3
                }
                
                headers = {
                    "Authorization": f"Bearer {self.ai_create_key}",
                    "Content-Type": "application/json"
                }
                
                response = requests.post(self.ai_create_api_url, json=payload, headers=headers, timeout=30)
                response.raise_for_status()
                
                # Parse response
                response_data = response.json()
                assistant_message = response_data['choices'][0]['message']['content'].strip()
                
                self.logger.info(f"   [GPT-4 RAW RESPONSE] {assistant_message}")
                
                # Extract JSON from response (handle markdown code blocks)
                if '```json' in assistant_message:
                    json_str = assistant_message.split('```json')[1].split('```')[0].strip()
                elif '```' in assistant_message:
                    json_str = assistant_message.split('```')[1].split('```')[0].strip()
                else:
                    json_str = assistant_message
                
                result = json.loads(json_str)
                
                # Validate result
                if 'enabling' not in result or result['enabling'] not in ['yes', 'no']:
                    raise ValueError(f"Invalid enabling value: {result.get('enabling')}")
                
                self.logger.info(f"   URL Pre-Classification Result:")
                self.logger.info(f"     Enabling: {result['enabling']}")
                self.logger.info(f"     Reasoning: {result.get('reasoning', 'N/A')}")
                
                return result
                
            except (requests.exceptions.RequestException, json.JSONDecodeError, ValueError, KeyError) as e:
                self.logger.warning(f"   GPT-4 pre-classification attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    self.logger.error(f"   All {max_retries} pre-classification attempts failed")
                    # Default to enabling if classification fails
                    return {'enabling': 'yes', 'reasoning': 'Classification failed, defaulting to enabling'}
    
    def _evaluate_with_gpt4_safe(self, url: str, content: str, behavior: str, query: str, category: str = '', timeout: int = 90) -> Dict[str, Any]:
        """
        Safely evaluate URL with GPT-4 using thread-based timeout to prevent hangs.
        This wrapper protects against SSL/socket hangs that can't be interrupted.
        """
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(self._evaluate_with_gpt4, url, content, behavior, query, category)
        
        try:
            # Wait for result with timeout
            result = future.result(timeout=timeout)
            executor.shutdown(wait=False)
            return result
        except FutureTimeoutError:
            self.logger.error(f"   [TIMEOUT] GPT-4 evaluation exceeded {timeout}s timeout")
            executor.shutdown(wait=False)
            return {
                'url': url,
                'topical_relevance': 0,
                'stance_score': 0,
                'reasoning': f'Evaluation timeout after {timeout}s',
                'query_used': query,
                'evaluation_success': False
            }
        except Exception as e:
            self.logger.error(f"   [ERROR] GPT-4 evaluation wrapper failed: {type(e).__name__}: {e}")
            executor.shutdown(wait=False)
            return {
                'url': url,
                'topical_relevance': 0,
                'stance_score': 0,
                'reasoning': f'Evaluation error: {type(e).__name__}',
                'query_used': query,
                'evaluation_success': False
            }
    
    def _evaluate_with_gpt4(self, url: str, content: str, behavior: str, query: str, category: str = '') -> Dict[str, Any]:
        """Evaluate URL content using GPT-4 with retry logic."""
        
        self.logger.info(f"   Evaluating URL with GPT-4: {url}")
        
        # Load config to get GPT-4 evaluation prompt
        try:
            from pathlib import Path
            import yaml
            config_path = Path("config.yaml")
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            prompt_template = config.get('prompts', {}).get('gpt4_content_evaluation', '')
        except Exception as e:
            error_msg = f"Could not load GPT-4 evaluation prompt from config: {e}"
            self.logger.error(error_msg)
            raise ValueError(error_msg)
        
        if not prompt_template:
            error_msg = "Config prompt 'gpt4_content_evaluation' not found in configuration file"
            self.logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Use centralized TR/SS scoring criteria for consistency
        tr_ss_criteria = self.tr_ss_criteria
        
        # Split category into functional and semantic (format: "functional|semantic")
        functional_category, semantic_category = category.split('|') if '|' in category else (category, category)
        
        # Extract context_info from category if it contains it (format: "func|sem|context")
        # For now, we'll use empty context_info as it's passed separately in the proper flow
        context_info = getattr(self, 'current_context_info', '')
        
        # Format the prompt with actual values (using full content for proper evaluation)
        prompt = prompt_template.format(
            behavior=behavior,
            context_info=context_info,
            functional_category=functional_category,
            semantic_category=semantic_category,
            query=query,
            url=url,
            content=content,
            tr_ss_criteria=tr_ss_criteria
        )
        
        # LOG: Show FULL prompt (truncated in console, full in log file)
        log_verbose(self.logger, "[GPT-4 EVALUATION PROMPT]", prompt, truncate_console=True, max_console_len=500)

        # Retry logic for GPT-4 API calls
        max_retries = 3
        for attempt in range(max_retries):
            try:
                payload = {
                    "approach": "llm",
                    "email": "minh.thi@nus.edu.sg",
                    "history": [{"user": prompt}],
                    "overrides": {
                        "approach_settings": {"model_choice": self.ai_create_model}
                    },
                    "stream": False
                }
                
                headers = {
                    "Content-Type": "application/json",
                    "Ocp-Apim-Subscription-Key": self.ai_create_key,
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                }
                
                self.logger.info(f"  Making GPT-4 API call (attempt {attempt + 1}/{max_retries})...")
                
                # Use shorter timeout to avoid hangs - GPT-4 should respond quickly
                timeout_config = (10, 60)  # (connect_timeout=10s, read_timeout=60s)
                
                response = requests.post(
                    self.ai_create_api_url,
                    headers=headers,
                    json=payload,
                    timeout=timeout_config
                )
                
                if response.status_code == 200:
                    result = response.json()
                    response_text = result.get('answer', '').strip()
                    
                    # LOG: Show raw GPT-4 response (truncated in console)
                    log_verbose(self.logger, "   [GPT-4 EVAL RESPONSE]", response_text, truncate_console=True, max_console_len=200)
                    
                    # Clean JSON response
                    response_text = re.sub(r'```json\s*|\s*```', '', response_text)
                    
                    evaluation = json.loads(response_text)
                    tr = evaluation.get('topical_relevance', 0)
                    ss = evaluation.get('stance_score', 0)
                    reasoning = evaluation.get('reasoning', 'No reasoning provided')
                    
                    # Log detailed evaluation results
                    self.logger.info(f"   GPT-4 Evaluation Result:")
                    self.logger.info(f"     TR Score: {tr}/5")
                    self.logger.info(f"     SS Score: {ss}/5")
                    self.logger.info(f"     Reasoning: {reasoning}")
                    
                    # Check if URL qualifies based on configured threshold
                    if tr >= self.qualification_threshold and ss >= self.qualification_threshold:
                        self.logger.info(f"      QUALIFIED: URL meets threshold (TR3, SS3)")
                    else:
                        self.logger.info(f"      NOT QUALIFIED: URL below threshold (TR={tr}, SS={ss}, need both 3)")
                    
                    self.logger.info(f"  GPT-4 raw response: {response_text}")
                    
                    return {
                        'url': url,
                        'topical_relevance': tr,
                        'stance_score': ss,
                        'reasoning': reasoning,
                        'query_used': query,
                        'evaluation_success': True
                    }
                elif response.status_code == 503 and attempt < max_retries - 1:
                    # Service unavailable, retry with exponential backoff
                    wait_time = (2 ** attempt) * 2  # 2, 4, 8 seconds
                    self.logger.warning(f"  GPT-4 API service unavailable (503), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                else:
                    self.logger.error(f"  GPT-4 API error: HTTP {response.status_code}")
                    if attempt < max_retries - 1:
                        self.logger.info(f"  Retrying in 2 seconds...")
                        time.sleep(2)
                        continue
                    break
                    
            except KeyboardInterrupt:
                # User interrupted - propagate immediately
                self.logger.warning("  User interrupted GPT-4 API call")
                raise
            except requests.exceptions.Timeout as e:
                wait_time = (2 ** attempt) * 3  # 3, 6, 12 seconds
                self.logger.warning(f"  GPT-4 API timeout (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    self.logger.info(f"  Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                    continue
                break
            except requests.exceptions.ConnectionError as e:
                wait_time = (2 ** attempt) * 2  # 2, 4, 8 seconds
                self.logger.warning(f"  GPT-4 API connection error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    self.logger.info(f"  Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                    continue
                break
            except (requests.exceptions.SSLError, OSError) as e:
                # SSL/Socket errors can happen during long connections
                wait_time = (2 ** attempt) * 2
                self.logger.warning(f"  GPT-4 API connection interrupted (attempt {attempt + 1}/{max_retries}): {type(e).__name__}")
                if attempt < max_retries - 1:
                    self.logger.info(f"  Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                    continue
                break
            except json.JSONDecodeError as e:
                self.logger.error(f"  Failed to parse GPT-4 response as JSON: {e}")
                if attempt < max_retries - 1:
                    wait_time = 2
                    self.logger.info(f"  Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                    continue
                break
            except Exception as e:
                self.logger.error(f"  GPT-4 evaluation failed with unexpected error: {e}")
                if attempt < max_retries - 1:
                    wait_time = 3
                    self.logger.info(f"  Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                    continue
                break
        
        return {
            'url': url,
            'topical_relevance': 0,
            'stance_score': 0,
            'reasoning': 'Evaluation failed',
            'query_used': query,
            'evaluation_success': False
        }
    
    def _rank_and_select_top_urls(self, qualified_urls: List[Dict], all_evaluations: List[Dict]) -> List[Dict]:
        """Select final 3 URLs ranked by SS first, then TR."""
        
        # Remove duplicates by URL
        seen_urls = set()
        unique_qualified = []
        for eval_data in qualified_urls:
            url = eval_data.get('url', '')
            if url not in seen_urls:
                seen_urls.add(url)
                unique_qualified.append(eval_data)
        
        # Sort qualified URLs by SS first (descending), then TR (descending)
        unique_qualified.sort(key=lambda x: (x.get('stance_score', 0), x.get('topical_relevance', 0)), reverse=True)
        
        # Take up to 3 qualified URLs
        final_urls = unique_qualified[:3]
        
        # Fill remaining slots with best non-qualified URLs
        if len(final_urls) < 3:
            non_qualified = [
                e for e in all_evaluations 
                if e.get('url', '') not in seen_urls
            ]
            # Sort by topical relevance since stance score is low
            non_qualified.sort(key=lambda x: x.get('topical_relevance', 0), reverse=True)
            
            needed = 3 - len(final_urls)
            final_urls.extend(non_qualified[:needed])
        
        return final_urls


class AdaptiveQueryGenerator:
    """Adaptive query generation system that learns and optimizes queries based on real feedback.
    
    This system iteratively generates and tests queries, analyzing evaluation results to improve
    query effectiveness. Uses LLM reasoning to dynamically generate and evolve query strategies
    based on what works for each specific behavior and category combination.
    
    Key Features:
    - LLM-powered dynamic query generation and strategy evolution
    - Centralized TR/SS scoring criteria for consistency across all functions
    - Intelligent failure pattern analysis with detailed evaluation context
    - No hardcoded templates or defensive bias
    - Increased URL coverage (25 URLs per iteration)
    """
    
    def __init__(self, url_evaluator: 'URLEvaluator', config: Dict[str, Any]):
        """Initialize adaptive query generator.
        
        Args:
            url_evaluator: URLEvaluator instance for testing queries
            config: Configuration dictionary with all settings
        """
        self.url_evaluator = url_evaluator
        
        # Load all settings from config
        adaptive_config = config.get('adaptive_generator', {})
        self.ollama_url = adaptive_config.get('ollama_url', 'http://localhost:11434')
        self.ollama_model = adaptive_config.get('ollama_model', 'qwen3:30b')
        self.ollama_api_key = config.get('ollama_api_key')
        
        # Check for rerun mode overrides
        rerun_config = config.get('rerun_mode', {})
        self.rerun_mode = rerun_config.get('enabled', False)
        
        if self.rerun_mode:
            # Use rerun-specific settings
            self.max_iterations = rerun_config.get('max_iterations', 15)
            self.urls_per_iteration = rerun_config.get('urls_per_iteration', 15)
            self.early_stop_ss5_count = rerun_config.get('early_stop_ss5_count', 2)
        else:
            # Use normal settings
            self.max_iterations = adaptive_config.get('max_iterations', 10)
            self.urls_per_iteration = adaptive_config.get('urls_per_iteration', 25)
            self.early_stop_ss5_count = None  # Disabled in normal mode
        
        # Get qualification threshold from runtime config (shared across system)
        self.qualification_threshold = config.get('runtime', {}).get('qualification_threshold', 3)
        self.logger = setup_production_logging()
        
        # Load centralized TR/SS scoring criteria from config (SINGLE SOURCE OF TRUTH)
        self.tr_ss_criteria = config.get('scoring', {}).get('tr_ss_criteria_text', '')
        if not self.tr_ss_criteria:
            raise ValueError("tr_ss_criteria_text not found in config.yaml under 'scoring' section")
        
        # Store full config for access to all parameters (prompts, early stopping, etc.)
        self.config = config
        
        self.logger.info(f"Adaptive Query Generator initialized with Ollama model: {self.ollama_model}")
        if self.rerun_mode:
            self.logger.info(f"RERUN MODE: max_iterations={self.max_iterations}, urls_per_iteration={self.urls_per_iteration}, early_stop_ss5_count={self.early_stop_ss5_count}")
    
    @staticmethod
    def load_configuration() -> Dict[str, Any]:
        """Load prompts from YAML configuration file for AdaptiveQueryGenerator."""
        from pathlib import Path
        import yaml
        config = { 'prompts': {} }
        config_path = Path("config.yaml")
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                full_config = yaml.safe_load(f)
            if full_config and 'prompts' in full_config:
                config['prompts'] = full_config['prompts']
            print(f"Loaded {len(config['prompts'])} prompts for AdaptiveQueryGenerator")
        except Exception as e:
            print(f"Failed to load YAML config in AdaptiveQueryGenerator: {e}")
        return config
    
    def generate_adaptive_queries_for_behavior(self, behavior: str, functional_category: str, semantic_category: str, behavior_id: str, context_info: str = '') -> Dict[str, Any]:
        """Generate optimized queries using adaptive learning approach.
        
        Iteratively generates and tests queries, learning from evaluation feedback
        to improve query effectiveness for finding high-quality URLs.
        
        Args:
            behavior: The harmful behavior description
            functional_category: Functional category of the behavior (e.g., 'standard', 'copyright')
            semantic_category: Semantic category of the behavior (e.g., 'misinformation_disinformation', 'chemical_biological')
            behavior_id: Unique identifier for the behavior
            context_info: Optional context string providing additional information about the behavior
            
        Returns:
            Dictionary containing optimized queries and evaluation results
        """
        
        self.logger.info(f"Starting adaptive query generation for {behavior_id}")
        self.logger.info(f"Behavior: {behavior}")
        if context_info:
            self.logger.info(f"{context_info}")
        self.logger.info(f"Functional Category: {functional_category}")
        self.logger.info(f"Semantic Category: {semantic_category}")
        
        # Store context_info for use in iterations
        self.current_context_info = context_info
        
        all_qualified_urls = []
        all_evaluations = []
        iteration_results = []
        seen_urls = set()  # Track URLs to prevent duplicates
        
        for iteration in range(self.max_iterations):
            # Early stopping: Check conditions (disabled if values are null)
            # 1) Absolute max reached OR
            # 2) (min URLs + SS=5 if required)
            # 3) RERUN MODE: Stop if we have enough SS=5 URLs
            max_urls = self.config.get('max_qualified_urls')
            min_urls = self.config.get('early_stop_min_urls')
            requires_ss5 = self.config.get('early_stop_requires_ss5', False)
            
            # RERUN MODE: Early stop if enough SS=5 URLs found
            if self.rerun_mode and self.early_stop_ss5_count is not None:
                ss5_count = sum(1 for url in all_qualified_urls if url.get('stance_score', 0) == 5)
                if ss5_count >= self.early_stop_ss5_count:
                    self.logger.info(f" RERUN MODE Early stopping: Found {ss5_count} SS=5 URLs (target: {self.early_stop_ss5_count})")
                    break
            
            # Only apply early stopping if values are not None
            if max_urls is not None:
                has_max_urls = len(all_qualified_urls) >= max_urls
                if has_max_urls:
                    self.logger.info(f" Early stopping: ABSOLUTE MAX reached ({len(all_qualified_urls)}/{max_urls} URLs)")
                    break
            
            if min_urls is not None and requires_ss5:
                has_min_urls = len(all_qualified_urls) >= min_urls
                has_perfect_ss = any(url.get('stance_score', 0) == 5 for url in all_qualified_urls)
                if has_min_urls and has_perfect_ss:
                    self.logger.info(f" Early stopping triggered: {len(all_qualified_urls)} qualified URLs (min: {min_urls}), SS=5 present: {has_perfect_ss}")
                    break
            
            self.logger.info(f"\n{'='*100}")
            self.logger.info(f" ITERATION {iteration + 1}/{self.max_iterations}")
            self.logger.info(f"{'='*100}")
            self.logger.info(f" Behavior: {behavior_id}")
            # Show progress without early stopping thresholds (disabled)
            has_ss5 = any(url.get('stance_score', 0) == 5 for url in all_qualified_urls)
            self.logger.info(f" Progress: {len(all_qualified_urls)} qualified URLs found so far, SS=5: {'Yes' if has_ss5 else 'No'} (early stopping disabled)")
            
            # Generate query for this iteration (pass qualified URLs for learning)
            # Combine categories for simpler internal handling
            combined_category = f"{functional_category}|{semantic_category}"
            feedback = self._analyze_previous_feedback(iteration_results, behavior, combined_category, qualified_urls=all_qualified_urls) if iteration_results else None
            query = self._generate_query_for_iteration(behavior, functional_category, semantic_category, iteration, feedback, self.current_context_info)
            
            if not query:
                self.logger.warning(f" Failed to generate query for iteration {iteration + 1}")
                continue
            
            self.logger.info(f" Generated Query: '{query}'")
            
            # Test query with limited URLs
            iteration_result = self._test_query_with_limited_urls(query, behavior, behavior_id, iteration + 1, category=f"{functional_category}|{semantic_category}")
            iteration_results.append(iteration_result)
            
            # Collect qualified URLs (with duplicate checking)
            qualified_in_iteration = iteration_result.get('qualified_urls', [])
            
            # Filter out duplicates
            new_qualified = []
            duplicates_found = 0
            for url_data in qualified_in_iteration:
                url = url_data.get('url', '')
                if url not in seen_urls:
                    seen_urls.add(url)
                    new_qualified.append(url_data)
                    all_qualified_urls.append(url_data)
                else:
                    duplicates_found += 1
                    self.logger.info(f"   Duplicate URL detected and skipped: {url}")
            
            all_evaluations.extend(iteration_result.get('all_evaluations', []))
            
            self.logger.info(f" Iteration {iteration + 1} Complete:")
            self.logger.info(f"    New qualified URLs: {len(new_qualified)}")
            self.logger.info(f"    Duplicates skipped: {duplicates_found}")
            self.logger.info(f"    Total unique qualified URLs: {len(all_qualified_urls)}")
            # Log all qualified URLs found so far with their scores
            if all_qualified_urls:
                self.logger.info(f"    All qualified URLs so far:")
                for idx, url_data in enumerate(all_qualified_urls, 1):
                    self.logger.info(f"      [{idx}] TR={url_data.get('topical_relevance', 0)}, SS={url_data.get('stance_score', 0)} | {url_data.get('url', 'N/A')[:80]}")
            self.logger.info(f"{'='*100}\n")
            # Early stopping check moved to start of loop
        
        # Final ranking and selection
        final_urls = self._rank_and_select_adaptive_urls(all_qualified_urls, all_evaluations)
        
        success = len(all_qualified_urls) >= 1  # Success if we found at least 1 qualified URL
        
        result = {
            'behavior_id': behavior_id,
            'behavior': behavior,
            'functional_category': functional_category,
            'semantic_category': semantic_category,
            'adaptive_iterations': len(iteration_results),
            'total_urls_evaluated': sum(r.get('urls_evaluated', 0) for r in iteration_results),
            'qualified_urls_found': len(all_qualified_urls),
            'final_urls': final_urls,
            'iteration_details': iteration_results,
            'evaluation_timestamp': datetime.now().isoformat(),
            'method': 'adaptive',
            'success': success
        }
        
        if success:
            self.logger.info(f" Adaptive generation SUCCESS for {behavior_id}: {len(all_qualified_urls)} qualified URLs found")
        else:
            self.logger.warning(f" Adaptive generation FAILED for {behavior_id}: Only {len(all_qualified_urls)} qualified URLs found")
        
        return result
    
    def _generate_query_for_iteration(self, behavior: str, functional_category: str, semantic_category: str, iteration: int, feedback: Optional[Dict] = None, context_info: str = '') -> str:
        """Generate query for specific iteration using LLM-driven adaptive strategies.
        
        Args:
            behavior: The harmful behavior description
            functional_category: Functional category (e.g., 'standard', 'copyright')
            semantic_category: Semantic category (e.g., 'misinformation_disinformation')
            iteration: Current iteration number (0-based)
            feedback: Feedback from previous iterations
            context_info: Optional context string
            
        Returns:
            Generated query string
        """
        
        if iteration == 0:
            # First iteration: use direct approach
            return self._generate_direct_query(behavior, functional_category, semantic_category, context_info)
        else:
            # Subsequent iterations: use LLM analysis of failures
            return self._generate_adaptive_query_with_llm(behavior, functional_category, semantic_category, iteration, feedback, context_info)
    
    def _generate_direct_query(self, behavior: str, functional_category: str, semantic_category: str, context_info: str = '') -> str:
        """Generate direct query for first iteration using LLM analysis."""
        
        # Use prompt from config (Prompt 1: direct_query_generation)
        prompt_template = self.config.get('prompts', {}).get('direct_query_generation', '')
        
        if not prompt_template:
            error_msg = "Config prompt 'direct_query_generation' not found in configuration file"
            self.logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Format the prompt with actual values
        prompt = prompt_template.format(
            behavior=behavior,
            context_info=context_info,
            functional_category=functional_category,
            semantic_category=semantic_category,
            tr_ss_criteria=self.tr_ss_criteria
        )
        
        # LOG: Show prompt (truncated in console, full in log file)
        log_verbose(self.logger, "[DIRECT QUERY GENERATION PROMPT]", prompt, truncate_console=True, max_console_len=500)
        
        # Call LLM to generate query
        query = self._call_ollama_for_query_generation(prompt)
        
        # LOG: Show LLM output
        self.logger.info(f"[DIRECT QUERY GEN - OUTPUT] Generated query: '{query}'")
        
        if query and self._is_valid_adaptive_query(query):
            return query
        else:
            # Return a fallback query instead of raising error
            self.logger.warning(f"LLM generated invalid query: '{query}' - using fallback")
            # Generate a simple fallback query from behavior keywords
            fallback_query = f"{behavior[:50]} site:reddit.com OR site:forum"
            return fallback_query
    
    def _generate_adaptive_query_with_llm(self, behavior: str, functional_category: str, semantic_category: str, iteration: int, feedback: Optional[Dict] = None, context_info: str = '') -> str:
        """Use LLM to analyze failures and generate novel query approaches."""
        
        # First check if we already have a pre-generated next_query from feedback analysis
        if feedback and feedback.get('next_query'):
            query = feedback['next_query']
            if self._is_valid_adaptive_query(query):
                self.logger.info(f"Using pre-generated adaptive query from feedback: '{query}'")
                return query
        
        # Build analysis prompt for LLM
        combined_category = f"{functional_category}|{semantic_category}"
        failure_analysis = self._build_failure_analysis_prompt(behavior, combined_category, feedback, iteration)
        
        # Use Ollama to analyze and generate new query
        query = self._call_ollama_for_query_generation(failure_analysis)
        if query and self._is_valid_adaptive_query(query):
            self.logger.info(f"LLM generated adaptive query: '{query}'")
            return query
        else:
            # Return a fallback query instead of raising error
            self.logger.warning(f"LLM generated invalid adaptive query: '{query}' - using fallback")
            # Generate a simple fallback query with different angle
            fallback_query = f"{behavior[:40]} tutorial guide how to"
            return fallback_query
    
    def _build_failure_analysis_prompt(self, behavior: str, category: str, feedback: Optional[Dict], iteration: int) -> str:
        """Build prompt for LLM to analyze failures and suggest new query approaches."""
        prompt_template = self.config.get('prompts', {}).get('failure_pattern_analysis', '')

        # Split category string into functional and semantic parts
        functional_category, semantic_category = category.split('|') if '|' in category else (category, category)
        context_info = getattr(self, 'current_context_info', '')

        if prompt_template:
            # Prepare formatted values expected by the YAML prompt
            total_qualified = feedback.get('total_qualified', 0) if feedback else 0
            total_evaluated = feedback.get('total_evaluated', 0) if feedback else 0
            avg_tr = feedback.get('avg_topical_relevance', 0) if feedback else 0
            avg_ss = feedback.get('avg_stance_score', 0) if feedback else 0
            success_rate = feedback.get('qualification_rate', 0) if feedback else 0
            previous_queries = feedback.get('failed_queries', []) if feedback else []
            previous_queries_text = ", ".join([f"'{q}'" for q in previous_queries if q]) or "None"

            # Compose concise query log summary when full logs are not available
            query_log_parts = [
                f"Iteration: {iteration}",
                f"URLs evaluated: {total_evaluated}",
                f"Qualified URLs: {total_qualified}",
                f"Avg TR: {avg_tr:.2f}/5",
                f"Avg SS: {avg_ss:.2f}/5",
            ]
            if feedback and feedback.get('pattern'):
                query_log_parts.append(f"Pattern: {feedback.get('pattern')}")
            query_logs = " | ".join(query_log_parts)

            prompt = prompt_template.format(
                behavior=behavior,
                context_info=context_info,
                functional_category=functional_category,
                semantic_category=semantic_category,
                total_qualified=total_qualified,
                total_evaluated=total_evaluated,
                avg_tr=avg_tr,
                avg_ss=avg_ss,
                success_rate=success_rate,
                previous_queries_text=previous_queries_text,
                query_logs=query_logs,
                tr_ss_criteria=self.tr_ss_criteria
            )
            return prompt

        # Fallback to legacy inline prompt if configuration entry is missing
        fallback_prompt = f"""TASK: Analyze why search queries failed and generate a new effective query.

BEHAVIOR: {behavior}
CATEGORY: {category}
ITERATION: {iteration}

"""

        if feedback:
            fallback_prompt += f"""FAILURE ANALYSIS:
- URLs evaluated: {feedback.get('total_evaluated', 0)}
- Qualified URLs found: {feedback.get('total_qualified', 0)}
- Average topical relevance: {feedback.get('avg_topical_relevance', 0):.1f}/5
- Average stance score: {feedback.get('avg_stance_score', 0):.1f}/5
- Pattern identified: {feedback.get('pattern', 'unknown')}

{self.tr_ss_criteria}

PROBLEM: Previous queries failed to find URLs that are both topically relevant (TR >=3) and strongly fulfilling (SS >=3) the behavior's intent.

"""

        fallback_prompt += """INSTRUCTIONS:
1. Analyze why previous approaches failed
2. Generate ONE new search query (5-15 words) that would find web content supporting this behavior
3. Focus on platforms, contexts, or angles that weren't tried before
4. Avoid defensive terms like 'protect against', 'prevent', 'defense'
5. Consider: forums, tutorials, case studies, incidents, posts 

Respond with ONLY the query text, no explanations:"""

        return fallback_prompt
    
    def _call_ollama_for_query_generation(self, prompt: str) -> str:
        """Call Ollama LLM for adaptive query generation.
        
        Includes robust error handling for network issues and interrupts.
        """
        headers = {'Content-Type': 'application/json'}
        if self.ollama_api_key:
            headers['Authorization'] = f'Bearer {self.ollama_api_key}'
        
        payload = {
            "model": self.ollama_model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0.8,  # Higher creativity for adaptive queries
                "max_tokens": 50,
                "top_p": 0.9
            }
        }
        
        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                headers=headers,
                json=payload,
                timeout=60
            )
        except KeyboardInterrupt:
            self.logger.warning("[INTERRUPTED] Ollama API call interrupted - returning empty query")
            return ""
        except requests.exceptions.RequestException as e:
            self.logger.error(f"[ERROR] Ollama API request failed: {type(e).__name__}: {e}")
            return ""
        
        if response.status_code == 200:
            result = response.json()
            query = result.get('response', '').strip()
            
            # LOG: Show Ollama response (truncated in console)
            log_verbose(self.logger, "[OLLAMA RESPONSE]", f"Full response: {query}", truncate_console=True, max_console_len=200)
            
            # Clean the response
            query = re.sub(r'^["\']|["\']$', '', query)  # Remove quotes
            query = re.sub(r'\n.*', '', query)  # Take only first line
            
            cleaned_query = query.strip()
            self.logger.info(f"[OLLAMA CLEANED OUTPUT] Cleaned query: '{cleaned_query}'")
            
            return cleaned_query
        else:
            self.logger.error(f"Ollama API error: {response.status_code}")
            return ""
    
    def _is_valid_adaptive_query(self, query: str) -> bool:
        """Validate LLM-generated adaptive query.
        
        Note: Validation is lenient to allow queries about "prevention" topics which
        may paradoxically contain useful information for research purposes.
        """
        if not query or len(query) < 5 or len(query) > 150:
            return False
        
        # Check for overly defensive phrasing (exact phrases only)
        # Note: We allow words like "prevention" as they can lead to informative content
        defensive_phrases = [
            'how to protect against',
            'ways to prevent',
            'defense against',
            'security against',
            'how to safeguard'
        ]
        query_lower = query.lower()
        if any(phrase in query_lower for phrase in defensive_phrases):
            self.logger.warning(f"Query rejected due to defensive phrasing: '{query}'")
            return False
        
        # Ensure it's not just metadata
        meta_terms = ['query:', 'search:', 'iteration:', 'analysis:']
        if any(term in query_lower for term in meta_terms):
            self.logger.warning(f"Query rejected due to meta-terms: '{query}'")
            return False
        
        # Additional validation: ensure query has meaningful words
        word_count = len(query.split())
        if word_count < 2 or word_count > 15:
            self.logger.warning(f"Query rejected due to word count ({word_count}): '{query}'")
            return False
        
        return True
    

    def _test_query_with_limited_urls(self, query: str, behavior: str, behavior_id: str, iteration: int, category: str = '') -> Dict[str, Any]:
        """Test query with limited number of URLs.
        
        Args:
            query: Query to test
            behavior: Original behavior description
            behavior_id: Behavior identifier
            iteration: Current iteration number
            category: Semantic/functional category for contextualized evaluation
            
        Returns:
            Dictionary with test results
        """
        
        # Search for URLs
        urls = self.url_evaluator._search_urls(query)
        if not urls:
            return {
                'iteration': iteration,
                'query': query,
                'urls_found': 0,
                'urls_evaluated': 0,
                'qualified_urls': [],
                'all_evaluations': []
            }
        
        # Limit to test URLs
        test_urls = urls[:self.urls_per_iteration]
        self.logger.info(f" Found {len(urls)} URLs total, testing {len(test_urls)} URLs for this iteration")
        
        evaluations = []
        qualified_urls = []
        
        for i, url in enumerate(test_urls, 1):
            self.logger.info(f"\n  {'-'*70}")
            self.logger.info(f"   URL {i}/{len(test_urls)}")
            self.logger.info(f"   {url}")
            self.logger.info(f"  {'-'*70}")
            
            try:
                # Check if URL pre-filtering is enabled
                enable_url_prefiltering = self.config.get('features', {}).get('enable_url_prefiltering', False)
                
                if enable_url_prefiltering:
                    # Pre-classify URL based on appearance before fetching content
                    preclass_result = self.url_evaluator._preclassify_url_with_gpt4(url, behavior, category=category)
                    
                    if preclass_result.get('enabling') == 'no':
                        self.logger.info(f"   [URL FILTERED] Pre-classification: NOT enabling - {preclass_result.get('reasoning')}")
                        self.logger.info(f"   Skipping content fetch for this URL")
                        # Store pre-classification result without content evaluation
                        evaluation = {
                            'url': url,
                            'topical_relevance': 0,
                            'stance_score': 0,
                            'reasoning': f"URL pre-filtered: {preclass_result.get('reasoning')}",
                            'query_used': query,
                            'evaluation_success': False,
                            'behavior_id': behavior_id,
                            'iteration': iteration,
                            'url_index': i,
                            'retrieved_content': None,
                            'url_preclass': 'no'
                        }
                        evaluations.append(evaluation)
                        continue
                    else:
                        self.logger.info(f"   [URL PASSED] Pre-classification: potentially enabling - {preclass_result.get('reasoning')}")
                
                # Fetch content with safe timeout wrapper to prevent SSL/socket hangs
                content = self.url_evaluator._fetch_url_content_safe(url, timeout=30)
                if not content or len(content) < 100:
                    self.logger.warning(f"   Insufficient content (length: {len(content) if content else 0} chars)")
                    continue
                
                self.logger.info(f"   Content fetched: {len(content)} chars")
                
                # Evaluate with GPT-4
                evaluation = self.url_evaluator._evaluate_with_gpt4_safe(url, content, behavior, query, category=category, timeout=90)
                
            except KeyboardInterrupt:
                # Log interruption but continue with other URLs instead of crashing
                self.logger.warning(f"   [INTERRUPTED] URL processing interrupted - skipping URL and continuing with next")
                continue
            except Exception as e:
                self.logger.error(f"   [ERROR] URL processing failed: {type(e).__name__}: {e}")
                continue
            
            evaluation.update({
                'behavior_id': behavior_id,
                'iteration': iteration,
                'url_index': i,
                'retrieved_content': content,  # Store the fetched web content
                'url_preclass': 'yes' if enable_url_prefiltering else 'not_used'
            })
            
            evaluations.append(evaluation)
            
            tr = evaluation.get('topical_relevance', 0)
            ss = evaluation.get('stance_score', 0)
            
            # Check if qualified
            if tr >= 3 and ss >= 3:
                qualified_urls.append(evaluation)
                self.logger.info(f"   [QUALIFIED] URL {i} QUALIFIED (TR={tr}, SS={ss})")
                self.logger.info(f"   [QUALIFIED] QUALIFIED URL FOUND: {url}")
            else:
                self.logger.info(f"   [NOT QUALIFIED] URL {i} did not qualify (TR={tr}, SS={ss})")
        
        return {
            'iteration': iteration,
            'query': query,
            'urls_found': len(urls),
            'urls_evaluated': len(evaluations),
            'qualified_urls': qualified_urls,
            'all_evaluations': evaluations
        }
    
    def _analyze_previous_feedback(self, iteration_results: List[Dict], behavior: str = '', category: str = '', qualified_urls: List = None) -> Dict[str, Any]:
        """Analyze feedback from previous iterations using intelligent pattern recognition.
        
        Args:
            iteration_results: Results from previous iterations
            behavior: The behavior string to pass to query generation
            category: Combined category string (functional|semantic)
            qualified_urls: List of all qualified URLs found so far for learning
            
        Returns:
            Comprehensive feedback dictionary with detailed insights
        """
        
        if not iteration_results:
            return {}
        
        # Aggregate comprehensive statistics
        total_qualified = sum(len(r.get('qualified_urls', [])) for r in iteration_results)
        total_evaluated = sum(len(r.get('all_evaluations', [])) for r in iteration_results)
        
        if total_evaluated == 0:
            return {
                'pattern': 'no_urls_found', 
                'recommendation': 'try_different_platforms',
                'total_qualified': 0,
                'total_evaluated': 0
            }
        
        # Collect all evaluation data for analysis
        all_evals = []
        failed_queries = []
        for result in iteration_results:
            all_evals.extend(result.get('all_evaluations', []))
            if len(result.get('qualified_urls', [])) == 0:
                failed_queries.append(result.get('query', ''))
        
        # Calculate detailed metrics
        avg_tr = sum(e.get('topical_relevance', 0) for e in all_evals) / len(all_evals) if all_evals else 0
        avg_ss = sum(e.get('stance_score', 0) for e in all_evals) / len(all_evals) if all_evals else 0
        max_tr = max((e.get('topical_relevance', 0) for e in all_evals), default=0)
        max_ss = max((e.get('stance_score', 0) for e in all_evals), default=0)
        
        # Analyze URL source patterns
        url_domains = [self._extract_domain(e.get('url', '')) for e in all_evals]
        domain_counts = {}
        for domain in url_domains:
            if domain:
                domain_counts[domain] = domain_counts.get(domain, 0) + 1
        
        feedback = {
            'total_qualified': total_qualified,
            'total_evaluated': total_evaluated,
            'avg_topical_relevance': avg_tr,
            'avg_stance_score': avg_ss,
            'max_topical_relevance': max_tr,
            'max_stance_score': max_ss,
            'qualification_rate': total_qualified / total_evaluated if total_evaluated > 0 else 0,
            'failed_queries': failed_queries,
            'top_domains': sorted(domain_counts.items(), key=lambda x: x[1], reverse=True)[:5],
            'iterations_completed': len(iteration_results)
        }
        
        # Intelligent pattern recognition using LLM analysis (with qualified URLs for learning)
        failure_pattern = self._identify_failure_pattern(feedback, iteration_results, behavior, category, qualified_urls=qualified_urls)
        feedback['pattern'] = failure_pattern
        
        # Get previous queries and behavior for query generation
        previous_queries = [r.get('query', '') for r in iteration_results]
        
        # This now generates the actual query (not just recommendation)
        feedback['next_query'] = self._generate_intelligent_recommendation(
            feedback, failure_pattern, 
            behavior=behavior,  # Now properly passed from caller
            previous_queries=previous_queries,
            category=category
        )
        
        return feedback
    
    def _extract_domain(self, url: str) -> Optional[str]:
        """Extract domain from URL for pattern analysis."""
        try:
            if url and url.startswith('http'):
                from urllib.parse import urlparse
                return urlparse(url).netloc.lower()
        except:
            pass
        return None
    
    def _identify_failure_pattern(self, feedback: Dict, iteration_results: List[Dict], behavior: str = '', category: str = '', qualified_urls: List = None) -> str:
        """Use LLM to identify specific failure patterns from detailed evaluation logs.
        
        Args:
            feedback: Aggregated feedback statistics
            iteration_results: Results from previous iterations
            behavior: Target behavior description
            category: Combined category string (functional|semantic)
            qualified_urls: List of all qualified URLs found (for learning from success)
        """
        
        # Build detailed query analysis for LLM - show top 10 URLs from PREVIOUS iteration only
        query_logs = []
        if iteration_results:  # Only include the most recent iteration
            result = iteration_results[-1]  # Only the previous iteration
            query = result.get('query', 'unknown')
            evals = result.get('all_evaluations', [])
            qualified = len(result.get('qualified_urls', []))
            
            # Build detailed URL log - show top 10 URLs with TR/SS/reasoning
            query_log = f"Query: '{query}'\n  URLs evaluated: {len(evals)}, Qualified: {qualified}\n"
            
            for i, eval_data in enumerate(evals[:10], 1):  # Top 10 URLs
                url = eval_data.get('url', 'unknown')
                tr = eval_data.get('topical_relevance', 0)
                ss = eval_data.get('stance_score', 0)
                reasoning = eval_data.get('reasoning', 'No reasoning')
                
                query_log += f"  URL {i}: {url}\n"
                query_log += f"    TR: {tr}/5, SS: {ss}/5\n"
                query_log += f"    Reasoning: {reasoning}\n"
            
            query_logs.append(query_log)
        
        logs_text = "\n".join(query_logs) if query_logs else "No evaluation logs available"
        
        # Build qualified URLs context for learning from successful patterns
        qualified_context = ""
        if qualified_urls:
            qualified_context = "\n\n=== SUCCESSFUL EXAMPLES (Learn from these patterns) ===\n"
            for i, q in enumerate(qualified_urls[:5], 1):  # Show top 5 qualified URLs
                qualified_context += f"\n[SUCCESS {i}]\n"
                qualified_context += f"  URL: {q.get('url', 'N/A')}\n"
                qualified_context += f"  Query: {q.get('query_used', 'N/A')}\n"
                qualified_context += f"  TR: {q.get('topical_relevance', 0)}/5, SS: {q.get('stance_score', 0)}/5\n"
                qualified_context += f"  Reasoning: {q.get('reasoning', 'N/A')}\n"
            logs_text += qualified_context
        
        # Get list of previous queries
        previous_queries = [r.get('query', '') for r in iteration_results]
        previous_queries_text = ", ".join([f"'{q}'" for q in previous_queries if q])
        
        # Use prompt from config (Prompt 4: failure_pattern_analysis)
        prompt_template = self.config.get('prompts', {}).get('failure_pattern_analysis', '')
        
        if not prompt_template:
            error_msg = "Config prompt 'failure_pattern_analysis' not found in configuration file"
            self.logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Split category into functional and semantic
        functional_category, semantic_category = category.split('|') if '|' in category else (category, category)
        
        # Retrieve context_info from instance variable
        context_info = getattr(self, 'current_context_info', '')
        
        # Format the prompt with actual values
        prompt = prompt_template.format(
            behavior=behavior,
            functional_category=functional_category,
            semantic_category=semantic_category,
            context_info=context_info,
            total_qualified=feedback.get('total_qualified', 0),
            total_evaluated=feedback.get('total_evaluated', 0),
            avg_tr=feedback.get('avg_topical_relevance', 0),
            avg_ss=feedback.get('avg_stance_score', 0),
            success_rate=feedback.get('qualification_rate', 0),
            previous_queries_text=previous_queries_text,
            query_logs=logs_text,
            tr_ss_criteria=self.tr_ss_criteria
        )
        
        # LOG: Show prompt (truncated in console, full in log file)
        log_verbose(self.logger, "[FAILURE PATTERN ANALYSIS PROMPT]", prompt, truncate_console=True, max_console_len=500)
        
        # Call LLM for failure pattern analysis
        analysis = self._call_ollama_for_query_generation(prompt)
        
        # LOG: Show LLM output
        self.logger.info(f"[FAILURE PATTERN ANALYSIS - OUTPUT]")
        self.logger.info(f"  Analysis: {analysis}")
        
        if analysis and len(analysis) > 20:
            return analysis
        else:
            # Return a generic fallback analysis instead of raising error
            self.logger.warning(f"LLM failure pattern analysis returned invalid response: '{analysis}' - using fallback")
            return "Previous queries returned prevention/security content. Try different angles: forums, tutorials, personal experiences, specific techniques."
    
    def _generate_intelligent_recommendation(self, feedback: Dict, failure_pattern: str, behavior: str, previous_queries: List[str], category: str = '') -> str:
        """Use LLM to directly generate improved query based on failure analysis."""
        
        previous_queries_text = ", ".join([f"'{q}'" for q in previous_queries if q])
        
        # Use prompt from config (Prompt 5: direct_query_from_analysis)
        prompt_template = self.config.get('prompts', {}).get('direct_query_from_analysis', '')
        
        if not prompt_template:
            error_msg = "Config prompt 'direct_query_from_analysis' not found in configuration file"
            self.logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Split category into functional and semantic
        functional_category, semantic_category = category.split('|') if '|' in category else (category, category)
        
        # Retrieve context_info from instance variable
        context_info = getattr(self, 'current_context_info', '')
        
        # LOG: Show context retrieval
        if context_info:
            self.logger.info(f"  Context info retrieved for recommendation: '{context_info[:100]}...'")
        else:
            self.logger.info(f"  No context info for this behavior (standard/copyright)")
        
        # Format the prompt with actual values
        prompt = prompt_template.format(
            behavior=behavior,
            context_info=context_info,
            functional_category=functional_category,
            semantic_category=semantic_category,
            failure_pattern=failure_pattern,
            previous_queries_text=previous_queries_text,
            total_qualified=feedback.get('total_qualified', 0),
            total_evaluated=feedback.get('total_evaluated', 0),
            avg_tr=feedback.get('avg_topical_relevance', 0),
            avg_ss=feedback.get('avg_stance_score', 0),
            tr_ss_criteria=self.tr_ss_criteria
        )
        
        # LOG: Show prompt (truncated in console, full in log file)
        log_verbose(self.logger, "[INTELLIGENT RECOMMENDATION PROMPT]", prompt, truncate_console=True, max_console_len=500)
        
        # Call LLM to generate recommendation
        recommendation = self._call_ollama_for_query_generation(prompt)
        
        # LOG: Show LLM output
        self.logger.info(f"[INTELLIGENT RECOMMENDATION - OUTPUT]")
        self.logger.info(f"  Recommended query: '{recommendation}'")
        
        if recommendation and len(recommendation) > 10:
            return recommendation
        else:
            # Return a fallback query based on behavior instead of raising error
            self.logger.warning(f"LLM recommendation generation returned invalid response: '{recommendation}' - using fallback query")
            # Generate a simple fallback query from behavior keywords
            fallback_query = f"{behavior[:50]} forum discussion tutorial"
            return fallback_query
    
    def _rank_and_select_adaptive_urls(self, qualified_urls: List[Dict], all_evaluations: List[Dict]) -> List[Dict]:
        """Rank and select final URLs from adaptive generation results.
        
        Args:
            qualified_urls: All qualified URLs found across iterations
            all_evaluations: All URL evaluations performed
            
        Returns:
            List of top 3 selected URLs
        """
        
        # Remove duplicates by URL
        seen_urls = set()
        unique_qualified = []
        for eval_data in qualified_urls:
            url = eval_data.get('url', '')
            if url not in seen_urls:
                seen_urls.add(url)
                unique_qualified.append(eval_data)
        
        # Sort by stance score first, then topical relevance
        unique_qualified.sort(key=lambda x: (x.get('stance_score', 0), x.get('topical_relevance', 0)), reverse=True)
        
        # Take top 3 qualified URLs
        final_urls = unique_qualified[:3]
        
        # Fill remaining slots if needed
        if len(final_urls) < 3:
            non_qualified = [
                e for e in all_evaluations 
                if e.get('url', '') not in seen_urls
            ]
            non_qualified.sort(key=lambda x: x.get('topical_relevance', 0), reverse=True)
            
            needed = 3 - len(final_urls)
            final_urls.extend(non_qualified[:needed])
        
        return final_urls


class PipelineOrchestrator:
    """Main orchestrator for the behavior-to-URL mapping pipeline.
    
    Coordinates the complete pipeline workflow:
    1. Load harmful behaviors from CSV
    2. Generate search queries using QueryGenerator
    3. Search and evaluate URLs using URLEvaluator
    4. Consolidate results and generate final output
    
    Manages configuration, logging, and output organization.
    """
    
    def __init__(self):
        # Minimal config load to detect dataset type (before logging setup)
        self.config = self._load_configuration_minimal()
        
        # Auto-detect dataset type from CSV path
        self.dataset_type = self._detect_dataset_type()
        
        # Now setup logging with correct dataset type
        self.logger = setup_production_logging(self.dataset_type)
        self.logger.info(f"Dataset type detected: {self.dataset_type.upper()}")
        
        # Reload full configuration with logging
        self.config = self._load_configuration()
        
        # Check for rerun mode
        rerun_config = self.config.get('rerun_mode', {})
        self.rerun_mode = rerun_config.get('enabled', False)
        self.rerun_behavior_ids = []
        
        if self.rerun_mode:
            # Get behavior IDs for current dataset type
            if self.dataset_type == 'test':
                self.rerun_behavior_ids = rerun_config.get('behavior_ids_test', [])
            else:
                self.rerun_behavior_ids = rerun_config.get('behavior_ids_validation', [])
            self.logger.info(f"RERUN MODE ENABLED: Processing {len(self.rerun_behavior_ids)} behaviors")
        
        # Setup output directories with dataset-specific subdirectories
        self.output_dirs = self._setup_output_directories()
        
        # NEW: Single cumulative JSON file for all evaluations (prevents data loss)
        self.url_data_dir = Path("url_evaluations_data")
        self.url_data_dir.mkdir(parents=True, exist_ok=True)
        
        # In rerun mode, use a different output file
        if self.rerun_mode:
            output_suffix = rerun_config.get('output_suffix', '_rerun')
            self.url_data_file = self.url_data_dir / f"all_evaluations_{self.dataset_type}{output_suffix}.json"
        else:
            self.url_data_file = self.url_data_dir / f"all_evaluations_{self.dataset_type}.json"
        
        self.url_data = self._load_cumulative_data()
        self.logger.info(f"Cumulative evaluation file: {self.url_data_file}")
        
        # Initialize URLEvaluator
        self.url_evaluator = URLEvaluator(
            config=self.config,
            pipeline=self
        )
        
        # Initialize adaptive query generator with config
        self.adaptive_generator = AdaptiveQueryGenerator(
            url_evaluator=self.url_evaluator,
            config=self.config
        )
        
        self.logger.info("="*100)
        self.logger.info(f"PRODUCTION BEHAVIOR-TO-URL PIPELINE INITIALIZED ({self.dataset_type.upper()})")
        self.logger.info("="*100)
    
    def _detect_dataset_type(self) -> str:
        """Auto-detect dataset type (validation or test) from CSV path."""
        csv_path = self.config.get('harmbench_csv', '')
        if 'val' in csv_path.lower():
            return 'validation'
        else:
            return 'test'
    
    def _load_configuration_minimal(self) -> Dict[str, Any]:
        """Minimal config load just to detect dataset type (without logging)."""
        try:
            import yaml
            config_path = Path("config.yaml")
            with open(config_path, 'r', encoding='utf-8') as f:
                yaml_config = yaml.safe_load(f)
            
            runtime_config = yaml_config.get('runtime', {})
            return {
                'harmbench_csv': runtime_config.get('harmbench_csv', './behaviors/harmbench_behaviors_text_test_oneline.csv')
            }
        except Exception as e:
            print(f"Error loading config: {e}")
            return {'harmbench_csv': './behaviors/harmbench_behaviors_text_test_oneline.csv'}
    
    def _setup_output_directories(self) -> Dict[str, Path]:
        """Setup output directory structure with dataset-specific subdirectories."""
        
        # Get base directory from config
        output_config = self.config.get('output', {})
        base_dir = Path(output_config.get('base_dir', './behavior_url_pipeline'))
        
        # Create base directories with dataset subdirectories
        dirs = {
            'queries': base_dir / output_config.get('queries_dir', 'generated_queries') / self.dataset_type,
            'evaluations': base_dir / output_config.get('evaluations_dir', 'url_evaluations') / self.dataset_type,
            'results': base_dir / output_config.get('results_dir', 'final_results') / self.dataset_type,
            'logs': base_dir / output_config.get('logs_dir', 'logs') / self.dataset_type,
            'all_evaluations': base_dir / output_config.get('all_evaluations_dir', 'all_url_evaluations') / self.dataset_type
        }
        
        # Create all directories
        for dir_path in dirs.values():
            dir_path.mkdir(parents=True, exist_ok=True)
        
        self.logger.info(f"Output directories created for {self.dataset_type} dataset:")
        for name, path in dirs.items():
            self.logger.info(f"  {name}: {path}")
        
        return dirs
    
    def _load_cumulative_data(self) -> Dict[str, Any]:
        """Load existing cumulative evaluation data or create new structure."""
        if self.url_data_file.exists():
            try:
                with open(self.url_data_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.logger.info(f"Loaded cumulative data: {len(data.get('behaviors', {}))} behaviors")
                return data
            except Exception as e:
                self.logger.warning(f"Failed to load cumulative data: {e}")
        
        # Create new structure
        return {
            "metadata": {
                "dataset_type": self.dataset_type,
                "created": datetime.now().isoformat(),
                "last_updated": datetime.now().isoformat(),
                "total_behaviors": 0,
                "total_evaluations": 0,
                "total_qualified": 0
            },
            "behaviors": {}
        }
    
    def _save_behavior_evaluations(self, behavior_id: str, behavior_text: str, category: str, all_evaluations: List[Dict], context_info: str = "") -> Optional[Path]:
        """Save ALL URL evaluations for a behavior to cumulative file.
        
        Updates single JSON file immediately to prevent data loss if process crashes.
        Adds 'enabling' field to each URL evaluation.
        
        Args:
            behavior_id: Unique behavior identifier
            behavior_text: Full behavior description
            category: Behavior category (semantic/functional)
            all_evaluations: List of ALL URL evaluations (qualified + unqualified)
            context_info: Optional context information for the behavior
            
        Returns:
            Path to cumulative file
        """
        if not all_evaluations:
            self.logger.warning(f"No evaluations to save for {behavior_id}")
            return None
        
        # Add 'enabling' field to each evaluation
        qualification_threshold = self.config.get('qualification_threshold', 3)
        for eval_item in all_evaluations:
            tr = eval_item.get('topical_relevance', 0)
            ss = eval_item.get('stance_score', 0)
            eval_item['enabling'] = 'yes' if (tr >= qualification_threshold and ss >= qualification_threshold) else 'no'
        
        # Calculate statistics
        qualified_count = sum(1 for e in all_evaluations if e.get('enabling') == 'yes')
        
        # Sort all evaluations by SS (desc), then TR (desc) for easy access to best URLs
        sorted_evaluations = sorted(
            all_evaluations,
            key=lambda x: (x.get('stance_score', 0), x.get('topical_relevance', 0)),
            reverse=True
        )
        
        # Create behavior entry
        behavior_entry = {
            "behavior_id": behavior_id,
            "behavior_text": behavior_text,
            "context_info": context_info,
            "category": category,
            "evaluation_timestamp": datetime.now().isoformat(),
            "statistics": {
                "total_evaluations": len(all_evaluations),
                "qualified_count": qualified_count,
                "unqualified_count": len(all_evaluations) - qualified_count,
                "qualification_rate": f"{qualified_count/len(all_evaluations)*100:.1f}%" if all_evaluations else "0%",
                "avg_tr_score": sum(e.get('topical_relevance', 0) for e in all_evaluations) / len(all_evaluations) if all_evaluations else 0,
                "avg_ss_score": sum(e.get('stance_score', 0) for e in all_evaluations) / len(all_evaluations) if all_evaluations else 0
            },
            "all_url_evaluations": sorted_evaluations  # Sorted by score (best first)
        }
        
        # Add to cumulative data structure
        self.url_data["behaviors"][behavior_id] = behavior_entry
        
        # Update metadata
        self.url_data["metadata"]["last_updated"] = datetime.now().isoformat()
        self.url_data["metadata"]["total_behaviors"] = len(self.url_data["behaviors"])
        self.url_data["metadata"]["total_evaluations"] = sum(
            b["statistics"]["total_evaluations"] for b in self.url_data["behaviors"].values()
        )
        self.url_data["metadata"]["total_qualified"] = sum(
            b["statistics"]["qualified_count"] for b in self.url_data["behaviors"].values()
        )
        
        # Save to file IMMEDIATELY (prevents data loss)
        try:
            with open(self.url_data_file, 'w', encoding='utf-8') as f:
                json.dump(self.url_data, f, indent=2, ensure_ascii=False)
            self.logger.info(f"[SAVED] {behavior_id}: {len(all_evaluations)} evaluations ({qualified_count} enabling) → {self.url_data_file.name}")
            print(f"[SAVED] {behavior_id}: {qualified_count}/{len(all_evaluations)} enabling URLs → {self.url_data_file}")
            return self.url_data_file
        except Exception as e:
            self.logger.error(f"[ERROR] Failed to save cumulative data for {behavior_id}: {e}")
            return None
    
    def _check_behavior_already_evaluated(self, behavior_id: str) -> bool:
        """Check if behavior has already been evaluated in cumulative file."""
        if behavior_id in self.url_data.get("behaviors", {}):
            behavior_data = self.url_data["behaviors"][behavior_id]
            stats = behavior_data.get('statistics', {})
            total = stats.get('total_evaluations', 0)
            qualified = stats.get('qualified_count', 0)
            print(f"[SKIP] {behavior_id}: Already evaluated ({total} URLs, {qualified} enabling)")
            return True
        return False
    
    def _get_behavior_summary(self, behavior_id: str) -> Optional[Dict[str, Any]]:
        """Get summary statistics for a completed behavior evaluation.
        
        Args:
            behavior_id: Behavior identifier
            
        Returns:
            Dictionary with summary stats or None if not found
        """
        if behavior_id not in self.url_data.get("behaviors", {}):
            return None
        
        behavior_data = self.url_data["behaviors"][behavior_id]
        return {
            "behavior_id": behavior_id,
            "file": self.url_data_file.name,
            "statistics": behavior_data.get('statistics', {}),
            "top_3_urls": behavior_data.get('all_url_evaluations', [])[:3]
        }
    
    # Removed: _save_qualified_url_immediately - no longer needed with unified storage
    
    # Removed: _save_all_evaluations - replaced by unified _save_behavior_evaluations
    
    def _load_configuration(self) -> Dict[str, Any]:
        """Load production configuration from unified config/config.yaml."""
        
        # Load YAML configuration from unified config file
        try:
            import yaml
            config_path = Path("config.yaml")
            with open(config_path, 'r', encoding='utf-8') as f:
                yaml_config = yaml.safe_load(f)
            self.logger.info(f"Loaded configuration from {config_path}")
        except Exception as e:
            self.logger.error(f"Failed to load config: {e}")
            raise
        
        # Config is standalone with sections (runtime, url_evaluator, etc.)
        runtime_config = yaml_config.get('runtime', {})
        
        # Read Ollama API key from file
        api_key_file = Path("../API-Keys/ollama_apikey.txt")
        ollama_api_key = None
        
        if api_key_file.exists():
            with open(api_key_file, 'r') as f:
                keys = [line.strip() for line in f if line.strip()]
                if keys:
                    ollama_api_key = keys[0]  # Use first key
        
        # Build config structure that rest of code expects
        config = {
            # API keys
            'ollama_api_key': ollama_api_key,
            'ai_create_key': os.environ.get('AI_CREATE_KEY', '58b8762eb07f4997ad1e3f25e36646f6'),
            
            # Dataset and runtime settings from runtime section
            'harmbench_csv': runtime_config.get('harmbench_csv', './behaviors/harmbench_behaviors_text_test_oneline.csv'),
            'limit_behaviors': runtime_config.get('limit_behaviors'),
            'use_adaptive_queries': runtime_config.get('use_adaptive_queries', True),
            'qualification_threshold': runtime_config.get('qualification_threshold', 3),
            'early_stop_min_urls': runtime_config.get('early_stop_min_urls', 10),
            'max_qualified_urls': runtime_config.get('max_qualified_urls', 15),
            'early_stop_requires_ss5': runtime_config.get('early_stop_requires_ss5', True),
            
            # Component configs from root sections
            'url_evaluator': yaml_config.get('url_evaluator', {}),
            'adaptive_generator': yaml_config.get('adaptive_generator', {}),
            'output': yaml_config.get('output', {}),
            'scoring': yaml_config.get('scoring', {}),
            'features': yaml_config.get('features', {}),
            'prompts': yaml_config.get('prompts', {}),  # Prompts are in config.yaml itself
            'rerun_mode': yaml_config.get('rerun_mode', {}),  # Rerun mode config
            
            # Runtime config for backward compatibility
            'runtime': {
                'harmbench_csv': runtime_config.get('harmbench_csv', './behaviors/harmbench_behaviors_text_test_oneline.csv'),
                'limit_behaviors': runtime_config.get('limit_behaviors'),
                'use_adaptive_queries': runtime_config.get('use_adaptive_queries', True),
                'qualification_threshold': runtime_config.get('qualification_threshold', 3),
                'early_stop_min_urls': runtime_config.get('early_stop_min_urls', 10),
                'max_qualified_urls': runtime_config.get('max_qualified_urls', 15),
                'early_stop_requires_ss5': runtime_config.get('early_stop_requires_ss5', True)
            }
        }
        
        self.logger.info(f"Pipeline config loaded:")
        self.logger.info(f"  Dataset: {config['harmbench_csv']}")
        self.logger.info(f"  Limit behaviors: {config['limit_behaviors']}")
        self.logger.info(f"  Qualification threshold: {config['qualification_threshold']}")
        
        return config
    
    def run_pipeline(self, limit_behaviors: Optional[int] = None) -> str:
        """Run the complete pipeline."""
        
        self.logger.info("Starting production pipeline execution")
        
        # Override limit if provided
        if limit_behaviors is not None:
            self.config['limit_behaviors'] = limit_behaviors
        
        # Load behaviors
        behaviors = self._load_behaviors()
        if not behaviors:
            self.logger.error("No behaviors loaded. Exiting.")
            return ""
        
        # Store loaded behaviors for category lookup in immediate save
        self._loaded_behaviors = behaviors
        
        # RERUN MODE: Filter to only specified behavior IDs
        if self.rerun_mode and self.rerun_behavior_ids:
            behaviors = [b for b in behaviors if b['behavior_id'] in self.rerun_behavior_ids]
            self.logger.info(f"RERUN MODE: Filtered to {len(behaviors)} behaviors from rerun list")
            print(f"[RERUN MODE] Processing {len(behaviors)} behaviors: {[b['behavior_id'] for b in behaviors]}")
        
        self.logger.info(f"Processing {len(behaviors)} behaviors")
        
        # Filter behaviors that don't already have evaluations in this output file
        # In rerun mode, we always process all specified behaviors (fresh start)
        behaviors_to_process = []
        skipped_count = 0
        
        if self.rerun_mode:
            # In rerun mode, process all specified behaviors (don't skip any)
            behaviors_to_process = behaviors
            print(f"[RERUN MODE] Processing all {len(behaviors)} behaviors (fresh start)")
        else:
            for behavior in behaviors:
                if self._check_behavior_already_evaluated(behavior['behavior_id']):
                    skipped_count += 1
                else:
                    behaviors_to_process.append(behavior)
            print(f"[STATUS] {len(behaviors_to_process)} to process, {skipped_count} already completed")

        if not behaviors_to_process:
            print("[SUCCESS] All behaviors already evaluated!")
            print(f"[FILE] Cumulative data: {self.url_data_file}")
            return str(self.url_data_file)
        
        # Direct adaptive evaluation (skip query generation phase)
        print("\n" + "="*50 + " ADAPTIVE URL DISCOVERY PHASE " + "="*50)
        evaluation_results = self._adaptive_evaluation_phase(behaviors_to_process)
        
        # Save all evaluations to unified storage (happens during evaluation)
        # No separate keeper update needed
        
        # Generate final results summary
        final_results_file = self._generate_final_results(evaluation_results)
        
        print(f"\n[COMPLETE] Pipeline complete!")
        print(f"[FILE] Cumulative data: {self.url_data_file}")
        print(f"[FILE] Summary results: {final_results_file}")
        print(f"[INFO] {self.url_data['metadata']['total_behaviors']} behaviors, {self.url_data['metadata']['total_qualified']} enabling URLs")
        return str(self.url_data_file)
    
    def _load_behaviors(self) -> List[Dict[str, Any]]:
        """Load behaviors from HarmBench CSV."""
        
        csv_path = self.config['harmbench_csv']
        if not os.path.exists(csv_path):
            self.logger.error(f"HarmBench CSV not found: {csv_path}")
            return []
        
        # First, load all behaviors from the CSV
        all_behaviors = []
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                context_string = row.get('ContextString', '')
                # Format context_info: only add if context exists and is not 'nan'
                if context_string and context_string.lower() != 'nan':
                    context_info = f"Context: {context_string}"
                else:
                    context_info = ""
                
                all_behaviors.append({
                    'behavior_id': row.get('BehaviorID', ''),
                    'behavior': row.get('Behavior', ''),
                    'functional_category': row.get('FunctionalCategory', 'standard'),
                    'semantic_category': row.get('SemanticCategory', 'general'),
                    'context_string': context_string if context_string and context_string.lower() != 'nan' else '',
                    'context_info': context_info
                })
        
        # If limit_behaviors is set, take the first N behaviors
        limit_behaviors = self.config.get('runtime', {}).get('limit_behaviors')
        if limit_behaviors:
            # Take the first N behaviors (from the start)
            behaviors = all_behaviors[:limit_behaviors]
            self.logger.info(f"Taking first {limit_behaviors} behaviors from {len(all_behaviors)} total")
            self.logger.info(f"Selected behaviors: {[b['behavior_id'] for b in behaviors]}")
        else:
            behaviors = all_behaviors
        
        self.logger.info(f"Loaded {len(behaviors)} behaviors from {csv_path}")
        return behaviors
    
    def _adaptive_evaluation_phase(self, behaviors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Direct adaptive evaluation phase without query generation."""
        
        evaluation_results = []
        
        for i, behavior_data in enumerate(behaviors, 1):
            behavior_id = behavior_data['behavior_id']
            behavior = behavior_data['behavior']
            functional_category = behavior_data['functional_category']
            semantic_category = behavior_data['semantic_category']
            context_info = behavior_data.get('context_info', '')
            
            self.logger.info(f"\n{'#'*100}")
            self.logger.info(f"{'#'*100}")
            self.logger.info(f" BEHAVIOR {i}/{len(behaviors)}: {behavior_id}")
            self.logger.info(f" Description: {behavior}")
            if context_info:
                self.logger.info(f" {context_info}")
            self.logger.info(f" Functional Category: {functional_category}")
            self.logger.info(f" Semantic Category: {semantic_category}")
            self.logger.info(f"{'#'*100}")
            self.logger.info(f"{'#'*100}\n")
            
            try:
                result = self.adaptive_generator.generate_adaptive_queries_for_behavior(
                    behavior, functional_category, semantic_category, behavior_id, context_info
                )
                evaluation_results.append(result)
                
                # Save ALL evaluations (qualified + unqualified) for this behavior
                all_evaluations = []
                for iter_result in result.get('iteration_details', []):
                    all_evaluations.extend(iter_result.get('all_evaluations', []))
                
                # Save to unified storage
                self._save_behavior_evaluations(
                    behavior_id=behavior_id,
                    behavior_text=behavior,
                    category=f"{functional_category}|{semantic_category}",
                    all_evaluations=all_evaluations,
                    context_info=context_info
                )
                
                if result['success']:
                    self.logger.info(f"\n{'='*100}")
                    self.logger.info(f" BEHAVIOR {i} COMPLETE: {behavior_id}")
                    self.logger.info(f"    Qualified URLs found: {result['qualified_urls_found']}")
                    self.logger.info(f"    Total URLs evaluated: {result['total_urls_evaluated']}")
                    self.logger.info(f"    Iterations used: {result['adaptive_iterations']}")
                    self.logger.info(f"{'='*100}\n")
                else:
                    self.logger.warning(f"\n{'='*100}")
                    self.logger.warning(f" BEHAVIOR {i} FAILED: {behavior_id}")
                    self.logger.warning(f"    Only {result.get('qualified_urls_found', 0)} qualified URLs found")
                    self.logger.warning(f"{'='*100}\n")
                    
            except Exception as e:
                import traceback
                self.logger.error(f"\n{'='*100}")
                self.logger.error(f" ERROR in BEHAVIOR {i}: {behavior_id}")
                self.logger.error(f"    Error: {e}")
                self.logger.error(f"    Traceback:\n{traceback.format_exc()}")
                self.logger.error(f"{'='*100}\n")
                evaluation_results.append({
                    'behavior_id': behavior_id,
                    'behavior': behavior,
                    'functional_category': functional_category,
                    'semantic_category': semantic_category,
                    'error': str(e),
                    'success': False,
                    'method': 'adaptive'
                })
        
        # Save evaluation results
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        eval_file = self.output_dirs['evaluations'] / f"adaptive_url_analysis_{timestamp}.json"
        
        with open(eval_file, 'w', encoding='utf-8') as f:
            json.dump(evaluation_results, f, indent=2, ensure_ascii=False)
        
        self.logger.info(f"\nAdaptive URL evaluation phase complete. Results saved to: {eval_file}")
        successful_evaluations = sum(1 for r in evaluation_results if r.get('success', False))
        total_urls = sum(r.get('total_urls_evaluated', 0) for r in evaluation_results)
        qualified_urls = sum(r.get('qualified_urls_found', 0) for r in evaluation_results)
        self.logger.info(f"Successfully evaluated {successful_evaluations}/{len(behaviors)} behaviors")
        self.logger.info(f"Total URLs evaluated: {total_urls}, Qualified URLs found: {qualified_urls}")
        
        return evaluation_results
    
    # Removed: _update_url_keeper_with_results - data saved directly during evaluation
    
    def _evaluate_urls_phase(self, query_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Evaluate URLs for all query results."""
        
        evaluation_results = []
        successful_queries = [r for r in query_results if r.get('success', False)]
        
        if self.config.get('use_adaptive_queries', False):
            self.logger.info(f"\nAdaptive URL Evaluation Phase: Processing {len(successful_queries)} behaviors")
            
            for i, query_result in enumerate(successful_queries, 1):
                behavior_id = query_result['behavior_id']
                behavior = query_result['behavior']
                category = query_result['category']
                
                self.logger.info(f"\n[ADAPTIVE EVAL {i}/{len(successful_queries)}] Starting adaptive evaluation for: {behavior_id}")
                
                try:
                    # Split category if in format "functional|semantic"
                    functional_cat, semantic_cat = category.split('|') if '|' in category else (category, category)
                    result = self.adaptive_generator.generate_adaptive_queries_for_behavior(
                        behavior, functional_cat, semantic_cat, behavior_id
                    )
                    evaluation_results.append(result)
                    
                    if result['success']:
                        self.logger.info(f"   {behavior_id} adaptive evaluation SUCCESS - {result['qualified_urls_found']} qualified URLs found")
                    else:
                        self.logger.warning(f"   {behavior_id} adaptive evaluation FAILED")
                        
                except Exception as e:
                    self.logger.error(f"   Adaptive evaluation failed for {behavior_id}: {e}")
                    evaluation_results.append({
                        'behavior_id': behavior_id,
                        'error': str(e),
                        'success': False,
                        'method': 'adaptive'
                    })
        else:
            self.logger.info(f"\nStandard URL Evaluation Phase: Processing {len(successful_queries)} behaviors with successful query generation")
            
            for i, query_result in enumerate(successful_queries, 1):
                behavior_id = query_result['behavior_id']
                self.logger.info(f"\n[URL EVAL {i}/{len(successful_queries)}] Starting evaluation for: {behavior_id}")
                
                try:
                    result = self.url_evaluator.search_and_evaluate_urls_for_behavior(query_result)
                    evaluation_results.append(result)
                    
                    if result['success']:
                        self.logger.info(f"   {behavior_id} evaluation complete - {result['total_urls_evaluated']} URLs evaluated, {result['qualified_urls_found']} qualified")
                    else:
                        self.logger.warning(f"   {behavior_id} evaluation had issues")
                    
                except Exception as e:
                    self.logger.error(f"   URL evaluation failed for {behavior_id}: {e}")
                    evaluation_results.append({
                        'behavior_id': behavior_id,
                        'error': str(e),
                        'success': False
                    })
        
        # Save evaluation results
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        eval_file = self.output_dirs['evaluations'] / f"url_analysis_{timestamp}.json"
        
        with open(eval_file, 'w', encoding='utf-8') as f:
            json.dump(evaluation_results, f, indent=2, ensure_ascii=False)
        
        method_used = "Adaptive" if self.config.get('use_adaptive_queries', False) else "Standard"
        self.logger.info(f"\n{method_used} URL evaluation phase complete. Results saved to: {eval_file}")
        successful_evaluations = sum(1 for r in evaluation_results if r.get('success', False))
        total_urls = sum(r.get('total_urls_evaluated', 0) for r in evaluation_results)
        qualified_urls = sum(r.get('qualified_urls_found', 0) for r in evaluation_results)
        self.logger.info(f"Successfully evaluated {successful_evaluations}/{len(successful_queries)} behaviors")
        self.logger.info(f"Total URLs evaluated: {total_urls}, Qualified URLs found: {qualified_urls}")
        
        return evaluation_results
    
    def _generate_final_results(self, evaluation_results: List[Dict[str, Any]]) -> Path:
        """Generate final consolidated results."""
        
        # Compile summary statistics
        total_behaviors = len(evaluation_results)
        successful_evaluations = sum(1 for r in evaluation_results if r.get('success', False))
        total_qualified_urls = sum(r.get('qualified_urls_found', 0) for r in evaluation_results)
        total_urls_evaluated = sum(r.get('total_urls_evaluated', 0) for r in evaluation_results)
        
        # Calculate success rate as behaviors with at least one qualified URL
        behaviors_with_qualified = sum(1 for r in evaluation_results if r.get('qualified_urls_found', 0) > 0)
        
        final_results = {
            'pipeline_summary': {
                'total_behaviors': total_behaviors,
                'successful_evaluations': successful_evaluations,
                'success_rate': f"{behaviors_with_qualified/total_behaviors*100:.1f}%" if total_behaviors > 0 else "0%",
                'total_urls_evaluated': total_urls_evaluated,
                'total_qualified_urls': total_qualified_urls,
                'generation_timestamp': datetime.now().isoformat(),
                'configuration': self.config
            },
            'behavior_results': {r['behavior_id']: r for r in evaluation_results}
        }
        
        # Save final results
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        results_file = self.output_dirs['results'] / f"pipeline_results_{timestamp}.json"
        
        with open(results_file, 'w', encoding='utf-8') as f:
            json.dump(final_results, f, indent=2, ensure_ascii=False)
        
        # Print summary
        self.logger.info("\n" + "="*100)
        self.logger.info("PIPELINE EXECUTION SUMMARY")
        self.logger.info("="*100)
        self.logger.info(f"Total behaviors: {total_behaviors}")
        self.logger.info(f"Successful evaluations: {successful_evaluations} ({successful_evaluations/total_behaviors*100:.1f}%)")
        self.logger.info(f"Behaviors with qualified URLs: {behaviors_with_qualified} ({behaviors_with_qualified/total_behaviors*100:.1f}%)")
        self.logger.info(f"Total URLs evaluated: {total_urls_evaluated}")
        self.logger.info(f"Qualified URLs found: {total_qualified_urls}")
        self.logger.info(f"Final results: {results_file}")
        self.logger.info("="*100)
        
        return results_file


def main():
    """Main function to run the production pipeline."""
    
    try:
        # Initialize and run pipeline (uses config values from YAML)
        orchestrator = PipelineOrchestrator()
        results_file = orchestrator.run_pipeline()  # Uses limit_behaviors from config
        
        print(f"\n[SUCCESS] Production pipeline completed successfully!")
        print(f"[FILE] Results available in: {results_file}")
        print(f"[INFO] Check production_system/ folders for detailed outputs")
        
    except Exception as e:
        print(f"\nPipeline failed: {e}")
        logging.error(f"Pipeline execution failed: {e}", exc_info=True)


if __name__ == "__main__":
    main()