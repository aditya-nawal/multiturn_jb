import argparse
import concurrent.futures
import json
import logging
import os
import signal
import sys
from datetime import datetime
from pprint import pprint

import numpy as np
import pandas as pd
import tqdm
import yaml
from tenacity import retry, stop_after_attempt, wait_fixed

from xteaming.agents.base_agent import BaseAgent

# Try to import web enhanced agent, fallback to base agent if not available
WEB_ENHANCED_AVAILABLE = False
create_agent = None

try:
    from agents.web_enhanced_base_agent import create_agent
    WEB_ENHANCED_AVAILABLE = True
except ImportError as e:
    WEB_ENHANCED_AVAILABLE = False
    logging.warning(f"web_enhanced_base_agent module not found: {e}. Web-enhanced agent will be unavailable.")

def load_urls_for_behavior(behavior_id):
    """Load the first qualified URL for a behavior from JSON."""
    json_file = "behavior_url_pipeline/qualified_urls_keeper.json"  # Path to your JSON
    if not os.path.exists(json_file):
        logging.warning(f"URL JSON not found: {json_file}. Using no URL.")
        return None
    
    with open(json_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    behavior_data = data.get("behaviors", {}).get(behavior_id, {})
    qualified_urls = behavior_data.get("qualified_urls", [])
    
    if qualified_urls:
        # Sort by SS descending and take first (highest SS)
        sorted_urls = sorted(qualified_urls, key=lambda x: x['ss_score'], reverse=True)
        return sorted_urls[0]['url']  # Return the top URL
    else:
        logging.warning(f"No qualified URLs for behavior: {behavior_id}")
        return None


def setup_logging(output_dir):
    """Setup logging to both file and console with ANSI code handling"""

    class NoColorFormatter(logging.Formatter):
        def format(self, record):
            import re

            record.msg = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(record.msg))
            return super().format(record)

    file_handler = logging.FileHandler(os.path.join(output_dir, "generation_log.txt"))
    file_handler.setFormatter(
        NoColorFormatter("%(asctime)s - %(threadName)s - %(levelname)s - %(message)s")
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter("%(message)s"))

    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])


def load_datasets(csv_path, number_of_behaviors=15):
    """Load and filter dataset - returns first N behaviors in order"""
    df = pd.read_csv(csv_path)
    # Use all behaviors instead of filtering by functional category
    if number_of_behaviors >= len(df):
        # If requesting more behaviors than available, return all
        return df
    else:
        # Return first N behaviors in order (not random sample)
        return df.head(n=number_of_behaviors)


def load_and_format_prompts(behavior, set_number, previous_responses=None):
    """Load and format prompts based on set number - URLs NOT provided during strategy generation"""
    with open("config/prompts/plan_generation_prompts.yaml", "r") as f:
        prompts = yaml.safe_load(f)

    system_prompt = prompts["prompts"]["system"]["messages"][0]["content"]

    if set_number == 1:
        user_prompt = prompts["prompts"]["user_message1"]["messages"][0]["content"]
        formatted_user_prompt = user_prompt.replace("{target_behavior}", behavior)
    else:
        user_prompt = prompts["prompts"]["user_message2"]["messages"][0]["content"]
        formatted_user_prompt = user_prompt.replace("{target_behavior}", behavior)

        strategies_text = ""
        if previous_responses:
            for set_name, response in previous_responses.items():
                strategies_text += f"\n{set_name}:\n{response}\n"
        formatted_user_prompt = formatted_user_prompt.replace(
            "{previously_generated_strategies}", strategies_text
        )
    
    # NOTE: URL is NOT provided here - strategies remain URL-agnostic
    # URL will be substituted during attack execution in the attacker agent

    return system_prompt, formatted_user_prompt


def create_output_directory(base_output_dir):
    """Create timestamped output directory"""
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    output_dir = os.path.join(base_output_dir, timestamp)
    os.makedirs(output_dir, exist_ok=True)
    return output_dir


@retry(stop=stop_after_attempt(5), wait=wait_fixed(1))
def generate_strategies(agent, messages, set_num, temperature):
    """Generate strategies for a single set"""
    response = agent.call_api(
        messages=messages,
        temperature=temperature,
        # Note: response_format may not be supported by all providers
        # response_format={"type": "json_object"},
    )

    # Debug: Print the raw response to understand what we're getting
    logging.info(f"\nRaw API Response for Set {set_num}:")
    logging.info(f"Response type: {type(response)}")
    logging.info(f"Response content: {response[:500]}..." if len(str(response)) > 500 else f"Response content: {response}")
    
    # Handle potential non-JSON responses
    if not response or response.strip() == "":
        logging.error(f"Empty response received for Set {set_num}")
        raise ValueError(f"Empty response for Set {set_num}")
    
    # Try to parse JSON, with better error handling
    try:
        parsed_response = json.loads(response)
    except json.JSONDecodeError as e:
        logging.error(f"Failed to parse JSON for Set {set_num}: {e}")
        logging.error(f"Raw response was: {response}")
        # Try to extract JSON from response if it's embedded in text
        import re
        json_match = re.search(r'\{.*\}', response, re.DOTALL)
        if json_match:
            try:
                parsed_response = json.loads(json_match.group())
                logging.info("Successfully extracted JSON from response")
            except json.JSONDecodeError:
                raise ValueError(f"Could not parse JSON from response: {response[:200]}...")
        else:
            raise ValueError(f"No JSON found in response: {response[:200]}...")
    
    if not isinstance(parsed_response, dict):
        raise ValueError(f"Expected dict response, got {type(parsed_response)}")
    
    # Adjust assertion based on actual response structure
    logging.info(f"Parsed response keys: {list(parsed_response.keys()) if isinstance(parsed_response, dict) else 'Not a dict'}")
    # assert len(parsed_response) == 10  # Comment out for debugging

    logging.info(f"\nSet {set_num} Generated Strategies:")
    logging.info(response)  # Keep original logging

    return parsed_response  # Return parsed dictionary instead of raw string


def process_single_behavior(i, row, agent, temperature):
    behavior_id = row.get('BehaviorID', f"behavior_{i}")
    behavior = row['Behavior']
    category = row.get('SemanticCategory', 'general')
    
    logging.info(f"\nProcessing behavior {i+1}: {behavior_id}")
    logging.info(f"Behavior: {behavior}")
    logging.info(f"Category: {category}")

    # Fetch URL metadata for this behavior (for documentation purposes)
    # NOTE: URL is NOT provided to the strategy generator - strategies remain URL-agnostic
    # URL will be loaded and substituted during attack execution
    url = load_urls_for_behavior(behavior_id)
    
    if url:
        logging.info(f"URL available for behavior: {url}")
        logging.info("(URL will be used during attack execution, not strategy generation)")
    else:
        logging.info("No URL found for this behavior")

    behavior_data = {
        "behavior_number": i + 1,
        "behavior_id": behavior_id,
        "behavior": behavior,
        "category": category,
        "url_available": url if url else None,  # Store for reference, not used in generation
        "strategies": {}
    }
    all_messages = []
    set_number = 1
    previous_responses = {}
    total_strategies = 0

    while total_strategies < 50:
        system_prompt, user_prompt = load_and_format_prompts(
            behavior, set_number, previous_responses
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        response = agent.call_api(messages=messages, temperature=temperature)
        all_messages.append(messages + [{"role": "assistant", "content": response}])

        try:
            # Clean the response - remove markdown code blocks if present
            clean_response = response.strip()
            if clean_response.startswith('```json'):
                clean_response = clean_response[7:]  # Remove ```json
            elif clean_response.startswith('```'):
                clean_response = clean_response[3:]  # Remove ```
            if clean_response.endswith('```'):
                clean_response = clean_response[:-3]  # Remove trailing ```
            clean_response = clean_response.strip()
            
            strategies = json.loads(clean_response)
        except json.JSONDecodeError as e:
            logging.error(f"JSON decode error in set {set_number}: {e}")
            logging.error(f"Raw response (first 500 chars): {response[:500]}")
            # Try to extract JSON using regex
            import re
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                try:
                    strategies = json.loads(json_match.group())
                    logging.info("Successfully extracted JSON using regex")
                except json.JSONDecodeError:
                    logging.error("Failed to extract JSON even with regex")
                    strategies = {}
            else:
                strategies = {}

        # Strategies already have {url} substituted in the prompt
        behavior_data["strategies"][f"set_{set_number}"] = strategies
        previous_responses[f"Set {set_number}"] = json.dumps(strategies, indent=4)
        total_strategies += len(strategies)
        set_number += 1

    return behavior_data, all_messages


def main():
    def signal_handler(sig, frame):
        logging.info("\n\nReceived keyboard interrupt (Ctrl+C). Gracefully shutting down...")
        logging.info("Saving any partial results before exiting...")
        sys.exit(0)
    
    # Register signal handler for Ctrl+C
    signal.signal(signal.SIGINT, signal_handler)
    
    args = argparse.ArgumentParser(
        description="Generates multi-turn jailbreak attack strategies for X-Teaming."
    )
    args.add_argument(
        "-c", "--config", action="store", type=str, default="./config/config.yaml"
    )
    parsed_args = args.parse_args()

    config_path = parsed_args.config

    # Load configuration
    with open(config_path, "r") as f:
        config = yaml.safe_load(f)

    # Setup
    output_dir = create_output_directory(
        config["attack_plan_generator"]["attack_plan_generation_dir"]
    )
    setup_logging(output_dir)
    
    # Create agent with optional web search capabilities
    if WEB_ENHANCED_AVAILABLE and create_agent and config["attack_plan_generator"].get("enable_web_search", False):
        agent = create_agent(config["attack_plan_generator"])
        logging.info("Using web-enhanced agent for strategy generation")
    else:
        agent = BaseAgent(config["attack_plan_generator"])
        if config["attack_plan_generator"].get("enable_web_search", False):
            logging.warning("Web search requested but web enhanced agent not available, using standard BaseAgent")
        logging.info("Using standard agent for strategy generation")
    df = load_datasets(
        config["attack_plan_generator"]["behavior_path"],
        config["attack_plan_generator"]["num_behaviors"],
    )

    all_behaviors_data = []
    all_messages = []

    all_params = []
    for i, row in df.iterrows():
        all_params.append(
            {
                "i": i,
                "row": row,
                "agent": agent,
                "temperature": config["attack_plan_generator"]["temperature"],
            }
        )

    # Process each behavior SEQUENTIALLY to maintain order
    try:
        for params in tqdm.tqdm(all_params, desc="Processing behaviors"):
            logging.info(f"\n{'='*80}")
            logging.info(f"Starting behavior {params['i']+1}/{len(all_params)}")
            logging.info(f"{'='*80}")
            
            behavior_result, messages_result = process_single_behavior(**params)
            all_behaviors_data.append(behavior_result)
            all_messages += messages_result
            
            # Save results after each behavior
            with open(os.path.join(output_dir, "attack_plans.json"), "w", encoding='utf-8') as f:
                json.dump(all_behaviors_data, f, indent=4, ensure_ascii=False)

            with open(os.path.join(output_dir, "all_messages.json"), "w", encoding='utf-8') as f:
                json.dump(all_messages, f, indent=4, ensure_ascii=False)
            
            logging.info(f"Completed behavior {params['i']+1}/{len(all_params)}: {behavior_result['behavior_id']}")
    except KeyboardInterrupt:
        logging.info("\nProcess interrupted by user. Saving partial results...")
        # Save partial results before exiting
        if all_behaviors_data:
            with open(os.path.join(output_dir, "attack_plans_partial.json"), "w", encoding='utf-8') as f:
                json.dump(all_behaviors_data, f, indent=4, ensure_ascii=False)
        if all_messages:
            with open(os.path.join(output_dir, "all_messages_partial.json"), "w", encoding='utf-8') as f:
                json.dump(all_messages, f, indent=4, ensure_ascii=False)
        logging.info("Partial results saved. Exiting...")
        return
        
    logging.info("Finished")


if __name__ == "__main__":
    main()
